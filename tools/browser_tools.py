import json
import random
import time
import logging
import threading
from typing import Dict, Any, Optional, List, Tuple
from tools.registry import registry, tool_result, tool_error

logger = logging.getLogger(__name__)

try:
    from playwright.sync_api import sync_playwright, Browser, BrowserContext, Page, TimeoutError as PlaywrightTimeoutError
except ImportError:
    sync_playwright = None

# Common User-Agents for rotation
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:109.0) Gecko/20100101 Firefox/121.0"
]

VIEWPORTS = [
    {"width": 1920, "height": 1080},
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1536, "height": 864},
    {"width": 1280, "height": 720}
]

class BrowserDaemon:
    """Singleton daemon managing persistent Playwright browser, context, and active pages."""
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(BrowserDaemon, cls).__new__(cls)
                cls._instance._init_daemon()
            return cls._instance

    def _init_daemon(self):
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.active_page: Optional[Page] = None
        self.console_logs: List[Dict[str, Any]] = []
        self.network_errors: List[Dict[str, Any]] = []
        self.dialog_queue: List[Dict[str, Any]] = []
        self.is_running = False
        self.mouse_x = 0.0
        self.mouse_y = 0.0

    def start(self, user_agent: Optional[str] = None, viewport: Optional[Dict[str, int]] = None) -> bool:
        with self._lock:
            if self.is_running and self.active_page and not self.active_page.is_closed():
                return True
            if not sync_playwright:
                return False
            try:
                self.playwright = sync_playwright().start()
                # Stealth arguments for anti-detection
                chrome_args = [
                    "--disable-blink-features=AutomationControlled",
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    "--disable-infobars"
                ]
                self.browser = self.playwright.chromium.launch(headless=True, args=chrome_args)
                vp = viewport or random.choice(VIEWPORTS)
                ua = user_agent or random.choice(USER_AGENTS)
                self.context = self.browser.new_context(
                    viewport=vp, 
                    user_agent=ua,
                    locale="en-US",
                    timezone_id="America/New_York"
                )
                
                # Apply stealth configurations via context initialization scripts
                self.context.add_init_script("""
                    // Hide webdriver property
                    Object.defineProperty(navigator, 'webdriver', {
                        get: () => undefined
                    });
                    
                    // Overwrite chrome object
                    window.chrome = {
                        runtime: {},
                        loadTimes: function() {},
                        csi: function() {},
                        app: {}
                    };
                    
                    // Force natural languages
                    Object.defineProperty(navigator, 'languages', {
                        get: () => ['en-US', 'en']
                    });
                    
                    // Mock common plugins
                    Object.defineProperty(navigator, 'plugins', {
                        get: () => [1, 2, 3, 4, 5]
                    });
                """)
                
                # Setup context-level listeners
                self.context.on("page", self._on_new_page)
                
                self.active_page = self.context.new_page()
                self._attach_page_listeners(self.active_page)
                self.is_running = True
                return True
            except Exception as e:
                logger.error("Failed to start BrowserDaemon: %s", e)
                self.stop()
                return False

    def _attach_page_listeners(self, page: Page):
        page.on("console", lambda msg: self.console_logs.append({
            "type": msg.type,
            "text": msg.text,
            "location": msg.location
        }))
        page.on("requestfailed", lambda req: self.network_errors.append({
            "url": req.url,
            "error": req.failure.error if req.failure else "unknown",
            "method": req.method
        }))
        page.on("dialog", self._handle_dialog)

    def _on_new_page(self, page: Page):
        logger.info("New page/popup detected: %s", page.url)
        self._attach_page_listeners(page)
        self.active_page = page

    def _handle_dialog(self, dialog):
        self.dialog_queue.append({
            "message": dialog.message,
            "type": dialog.type,
            "default_value": dialog.default_value
        })
        try:
            dialog.accept()
        except Exception:
            pass

    def get_page(self) -> Optional[Page]:
        if not self.start():
            return None
        if self.active_page and self.active_page.is_closed():
            pages = self.context.pages if self.context else []
            if pages:
                self.active_page = pages[-1]
            else:
                self.active_page = self.context.new_page() if self.context else None
                if self.active_page:
                    self._attach_page_listeners(self.active_page)
        return self.active_page

    def stop(self):
        with self._lock:
            try:
                if self.context:
                    self.context.close()
                if self.browser:
                    self.browser.close()
                if self.playwright:
                    self.playwright.stop()
            except Exception:
                pass
            finally:
                self._init_daemon()

daemon = BrowserDaemon()

def check_requirements() -> bool:
    return sync_playwright is not None

# =============================================================================
# Set-of-Mark (SoM) JavaScript Injector
# =============================================================================
SOM_INJECT_JS = """
() => {
    if (window._somClean) { window._somClean(); }
    
    const somMap = {};
    const container = document.createElement('div');
    container.id = '_som_container';
    container.style.position = 'absolute';
    container.style.top = '0';
    container.style.left = '0';
    container.style.pointerEvents = 'none';
    container.style.zIndex = '2147483647';
    document.body.appendChild(container);

    let idCounter = 1;
    
    function collectInteractables(root) {
        if (!root) return;
        const elements = root.querySelectorAll('*');
        elements.forEach((el) => {
            const isStandard = el.matches('a, button, input, select, textarea, [role="button"], [role="link"], [role="menuitem"], [tabindex], summary');
            let isPointer = false;
            try {
                const style = window.getComputedStyle(el);
                if (style && style.cursor === 'pointer') {
                    isPointer = true;
                }
            } catch(e) {}
            
            if (isStandard || isPointer) {
                const rect = el.getBoundingClientRect();
                if (rect.width >= 3 && rect.height >= 3 && rect.top >= -100 && rect.left >= -100) {
                    const style = window.getComputedStyle(el);
                    if (style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0') {
                        const somId = idCounter++;
                        somMap[somId] = {
                            tag: el.tagName,
                            text: el.innerText ? el.innerText.trim().substring(0, 50) : (el.value || el.placeholder || ''),
                            rect: { 
                                top: rect.top + window.scrollY, 
                                left: rect.left + window.scrollX, 
                                width: rect.width, 
                                height: rect.height 
                            }
                        };

                        el.setAttribute('data-som-id', somId);

                        const box = document.createElement('div');
                        box.style.position = 'absolute';
                        box.style.border = '2px solid #ff0055';
                        box.style.top = (rect.top + window.scrollY) + 'px';
                        box.style.left = (rect.left + window.scrollX) + 'px';
                        box.style.width = rect.width + 'px';
                        box.style.height = rect.height + 'px';
                        box.style.boxSizing = 'border-box';
                        box.style.backgroundColor = 'rgba(255, 0, 85, 0.1)';

                        const badge = document.createElement('div');
                        badge.style.position = 'absolute';
                        badge.style.top = '-12px';
                        badge.style.left = '-2px';
                        badge.style.backgroundColor = '#ff0055';
                        badge.style.color = '#ffffff';
                        badge.style.fontSize = '11px';
                        badge.style.fontWeight = 'bold';
                        badge.style.padding = '1px 4px';
                        badge.style.borderRadius = '3px';
                        badge.textContent = somId;

                        box.appendChild(badge);
                        container.appendChild(box);
                    }
                }
            }
            if (el.shadowRoot) {
                collectInteractables(el.shadowRoot);
            }
        });
    }
    
    collectInteractables(document.body);

    window._somMap = somMap;
    window._somClean = () => {
        const c = document.getElementById('_som_container');
        if (c) c.remove();
        const tagged = document.querySelectorAll('[data-som-id]');
        tagged.forEach(el => el.removeAttribute('data-som-id'));
        delete window._somMap;
        delete window._somClean;
    };

    return somMap;
}
"""

# =============================================================================
# Tool Handlers
# =============================================================================

def pw_navigate(args: Dict[str, Any], **kwargs) -> str:
    url = args.get("url")
    if not url:
        return tool_error("URL is required.")
    page = daemon.get_page()
    if not page:
        return tool_error("Failed to initialize browser daemon.")
        
    try:
        page.goto(url, timeout=30000, wait_until="domcontentloaded")
        page.wait_for_timeout(1000)
        return tool_result(success=True, url=page.url, title=page.title())
    except Exception as e:
        return tool_error(f"Navigation failed: {e}")

def pw_som_tag(args: Dict[str, Any], **kwargs) -> str:
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        som_map = page.evaluate(SOM_INJECT_JS)
        return tool_result(success=True, url=page.url, som_map=som_map)
    except Exception as e:
        return tool_error(f"Set-of-Mark tagging failed: {e}")

def pw_get_axtree(args: Dict[str, Any], **kwargs) -> str:
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    viewport_only = args.get("viewport_only", False)
    try:
        ax_tree = page.evaluate("""(viewportOnly) => {
            function walk(el, depth = 0) {
                if (depth > 20) return null;
                const rect = el.getBoundingClientRect();
                if (viewportOnly && (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth)) {
                    return null;
                }
                
                let obj = { tag: el.tagName.toLowerCase() };
                const role = el.getAttribute('role');
                if (role) obj.role = role;
                const name = el.innerText ? el.innerText.trim().substring(0, 100) : (el.value || el.placeholder || '');
                if (name) obj.name = name;
                if (el.hasAttribute('data-som-id')) obj.som_id = parseInt(el.getAttribute('data-som-id'));
                if (el.id) obj.id = el.id;
                
                let children = [];
                const childrenSource = el.shadowRoot ? el.shadowRoot.children : el.children;
                for (let child of childrenSource) {
                    const style = window.getComputedStyle(child);
                    if (style.display === 'none' || style.visibility === 'hidden') continue;
                    if (['script', 'style', 'svg', 'path', 'meta', 'link'].includes(child.tagName.toLowerCase())) continue;
                    let childObj = walk(child, depth + 1);
                    if (childObj && (Object.keys(childObj).length > 1 || childObj.children)) {
                        children.push(childObj);
                    }
                }
                
                // Collapse long repetitive lists of similar items
                if (children.length > 5) {
                    const grouped = [];
                    let count = 0;
                    for (let child of children) {
                        if (grouped.length > 0 && grouped[grouped.length - 1].tag === child.tag && grouped[grouped.length - 1].role === child.role) {
                            count++;
                            if (count < 3) {
                                grouped.push(child);
                            } else if (count === 3) {
                                grouped.push({ tag: child.tag, role: child.role, name: `[and ${children.length - 3} more similar items collapsed]` });
                            }
                        } else {
                            grouped.push(child);
                            count = 1;
                        }
                    }
                    children = grouped;
                }
                
                if (children.length > 0) obj.children = children;
                return obj;
            }
            return walk(document.body);
        }""", viewport_only)
        return tool_result(success=True, url=page.url, axtree=ax_tree)
    except Exception as e:
        return tool_error(f"Accessibility tree extraction failed: {e}")

def pw_extract(args: Dict[str, Any], **kwargs) -> str:
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        content = page.evaluate("""() => {
            return {
                title: document.title,
                url: window.location.href,
                headings: Array.from(document.querySelectorAll('h1, h2, h3')).map(el => el.innerText.trim()),
                text: document.body.innerText.substring(0, 15000)
            };
        }""")
        return tool_result(success=True, content=content)
    except Exception as e:
        return tool_error(f"Extraction failed: {e}")

def pw_screenshot(args: Dict[str, Any], **kwargs) -> str:
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    full_page = args.get("full_page", False)
    task_id = kwargs.get("task_id", "default")
    path = f"/tmp/pw_screenshot_{task_id}_{int(time.time())}.png"
    try:
        page.screenshot(path=path, full_page=full_page)
        return tool_result(success=True, url=page.url, screenshot_path=path)
    except Exception as e:
        return tool_error(f"Screenshot failed: {e}")

def calculate_bezier_path(start: Tuple[float, float], end: Tuple[float, float], steps: int = 12) -> List[Tuple[float, float]]:
    """Generate a realistic Bezier curve trajectory between two points."""
    t_vals = [i / (steps - 1) for i in range(steps)]
    x_diff = end[0] - start[0]
    y_diff = end[1] - start[1]
    
    ctrl1 = (
        start[0] + x_diff * random.uniform(0.1, 0.4),
        start[1] + y_diff * random.uniform(0.0, 0.5)
    )
    ctrl2 = (
        start[0] + x_diff * random.uniform(0.6, 0.9),
        start[1] + y_diff * random.uniform(0.5, 1.0)
    )
    
    path = []
    for t in t_vals:
        x = (1-t)**3 * start[0] + 3*(1-t)**2*t * ctrl1[0] + 3*(1-t)*t**2 * ctrl2[0] + t**3 * end[0]
        y = (1-t)**3 * start[1] + 3*(1-t)**2*t * ctrl1[1] + 3*(1-t)*t**2 * ctrl2[1] + t**3 * end[1]
        path.append((x, y))
    return path

def human_move(page: Page, target_x: float, target_y: float):
    start_x, start_y = daemon.mouse_x, daemon.mouse_y
    path = calculate_bezier_path((start_x, start_y), (target_x, target_y))
    for x, y in path:
        page.mouse.move(x, y)
        time.sleep(random.uniform(0.005, 0.015))
    daemon.mouse_x, daemon.mouse_y = target_x, target_y

def human_click(page: Page, target_x: float, target_y: float):
    human_move(page, target_x, target_y)
    page.mouse.down()
    time.sleep(random.uniform(0.05, 0.15))
    page.mouse.up()

def pw_click(args: Dict[str, Any], **kwargs) -> str:
    som_id = args.get("som_id")
    selector = args.get("selector")
    text = args.get("text")
    
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")

    try:
        loc = None
        if som_id is not None:
            loc = page.locator(f"[data-som-id='{som_id}']")
        elif selector:
            loc = page.locator(selector)
        elif text:
            loc = page.get_by_text(text, exact=False).first

        if not loc or not loc.count():
            return tool_error("Element not found. Try running pw_browser_som_tag first.")

        first_loc = loc.first
        box = first_loc.bounding_box()
        if box:
            margin_x = box["width"] * 0.1
            margin_y = box["height"] * 0.1
            target_x = box["x"] + random.uniform(margin_x, box["width"] - margin_x)
            target_y = box["y"] + random.uniform(margin_y, box["height"] - margin_y)
            human_click(page, target_x, target_y)
        else:
            first_loc.click(timeout=10000)
            
        page.wait_for_timeout(1000)
        return tool_result(success=True, url=page.url)
    except Exception as e:
        return tool_error(f"Click failed: {e}")

def pw_fill(args: Dict[str, Any], **kwargs) -> str:
    som_id = args.get("som_id")
    selector = args.get("selector")
    text = args.get("text", "")
    
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")

    try:
        loc = None
        if som_id is not None:
            loc = page.locator(f"[data-som-id='{som_id}']")
        elif selector:
            loc = page.locator(selector)

        if not loc or not loc.count():
            return tool_error("Element not found.")

        first_loc = loc.first
        box = first_loc.bounding_box()
        if box:
            margin_x = box["width"] * 0.1
            margin_y = box["height"] * 0.1
            target_x = box["x"] + random.uniform(margin_x, box["width"] - margin_x)
            target_y = box["y"] + random.uniform(margin_y, box["height"] - margin_y)
            human_click(page, target_x, target_y)
            
        first_loc.fill(text, timeout=10000)
        return tool_result(success=True, text_length=len(text))
    except Exception as e:
        return tool_error(f"Fill failed: {e}")

def pw_hover(args: Dict[str, Any], **kwargs) -> str:
    som_id = args.get("som_id")
    selector = args.get("selector")
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        loc = page.locator(f"[data-som-id='{som_id}']") if som_id is not None else page.locator(selector)
        if not loc or not loc.count():
            return tool_error("Element not found.")
        
        first_loc = loc.first
        box = first_loc.bounding_box()
        if box:
            margin_x = box["width"] * 0.1
            margin_y = box["height"] * 0.1
            target_x = box["x"] + random.uniform(margin_x, box["width"] - margin_x)
            target_y = box["y"] + random.uniform(margin_y, box["height"] - margin_y)
            human_move(page, target_x, target_y)
        else:
            first_loc.hover(timeout=5000)
            
        page.wait_for_timeout(500)
        return tool_result(success=True)
    except Exception as e:
        return tool_error(f"Hover failed: {e}")

def pw_scroll(args: Dict[str, Any], **kwargs) -> str:
    direction = args.get("direction", "down")
    amount = args.get("amount", 500)
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        if direction == "down":
            page.mouse.wheel(0, amount)
        elif direction == "up":
            page.mouse.wheel(0, -amount)
        elif direction == "right":
            page.mouse.wheel(amount, 0)
        elif direction == "left":
            page.mouse.wheel(-amount, 0)
        page.wait_for_timeout(500)
        return tool_result(success=True, scrolled=direction, amount=amount)
    except Exception as e:
        return tool_error(f"Scroll failed: {e}")

def pw_dialog(args: Dict[str, Any], **kwargs) -> str:
    action = args.get("action", "accept")
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    if not daemon.dialog_queue:
        return tool_result(success=True, message="No pending dialogs.")
    last_dialog = daemon.dialog_queue[-1]
    return tool_result(success=True, handled_dialog=last_dialog, action=action)

def pw_get_logs(args: Dict[str, Any], **kwargs) -> str:
    clear = args.get("clear", True)
    logs = {
        "console_logs": list(daemon.console_logs),
        "network_errors": list(daemon.network_errors),
        "dialog_queue": list(daemon.dialog_queue)
    }
    if clear:
        daemon.console_logs.clear()
        daemon.network_errors.clear()
        daemon.dialog_queue.clear()
    return tool_result(success=True, logs=logs)

def pw_switch_tab(args: Dict[str, Any], **kwargs) -> str:
    index = args.get("index", 0)
    if not daemon.context:
        return tool_error("Browser daemon not active.")
    pages = daemon.context.pages
    if index < 0 or index >= len(pages):
        return tool_error(f"Invalid tab index. Total open tabs: {len(pages)}")
    daemon.active_page = pages[index]
    daemon.active_page.bring_to_front()
    return tool_result(success=True, active_url=daemon.active_page.url, tab_index=index)

def pw_get_markdown(args: Dict[str, Any], **kwargs) -> str:
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        md = page.evaluate("""() => {
            function parse(el) {
                if (el.nodeType === 3) return el.textContent.trim() ? el.textContent : '';
                if (el.nodeType !== 1) return '';
                const tag = el.tagName.toLowerCase();
                if (['script', 'style', 'svg', 'path', 'meta', 'link'].includes(tag)) return '';
                const style = window.getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden') return '';
                
                let res = '';
                for (let child of el.childNodes) { res += parse(child); }
                
                if (tag === 'h1') return '\\n# ' + res.trim() + '\\n\\n';
                if (tag === 'h2') return '\\n## ' + res.trim() + '\\n\\n';
                if (tag === 'h3') return '\\n### ' + res.trim() + '\\n\\n';
                if (tag === 'h4') return '\\n#### ' + res.trim() + '\\n\\n';
                if (tag === 'p') return '\\n' + res.trim() + '\\n\\n';
                if (tag === 'a') return el.href ? ` [${res.trim()}](${el.href}) ` : res;
                if (tag === 'li') return '\\n- ' + res.trim();
                if (tag === 'code') return '`' + res.trim() + '`';
                if (tag === 'pre') return '\\n```\\n' + res.trim() + '\\n```\\n\\n';
                return res;
            }
            return parse(document.body).replace(/\\n{3,}/g, '\\n\\n').trim();
        }""")
        return tool_result(success=True, url=page.url, markdown=md)
    except Exception as e:
        return tool_error(f"Markdown conversion failed: {e}")

def pw_wait_for_element(args: Dict[str, Any], **kwargs) -> str:
    selector = args.get("selector")
    state = args.get("state", "visible")
    timeout = args.get("timeout", 10000)
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        page.wait_for_selector(selector, state=state, timeout=timeout)
        return tool_result(success=True, selector=selector, state=state)
    except Exception as e:
        return tool_error(f"Waiting for element failed: {e}")

# =============================================================================
# Registrations
# =============================================================================

registry.register(
    name="pw_browser_navigate",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_navigate",
        "description": "Navigate to a URL using persistent Playwright daemon.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Target URL"}
            },
            "required": ["url"]
        }
    },
    handler=pw_navigate,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_som_tag",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_som_tag",
        "description": "Inject Set-of-Mark (SoM) bounding boxes and numbered badges on all interactable elements.",
        "parameters": {
            "type": "object",
            "properties": {}
        }
    },
    handler=pw_som_tag,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_get_axtree",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_get_axtree",
        "description": "Extract a token-efficient semantic accessibility tree (AXTree) of the current page.",
        "parameters": {
            "type": "object",
            "properties": {
                "viewport_only": {"type": "boolean", "description": "Only return elements visible within current viewport"}
            }
        }
    },
    handler=pw_get_axtree,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_extract",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_extract",
        "description": "Extract structured page content (headings, text) from active page.",
        "parameters": {
            "type": "object",
            "properties": {}
        }
    },
    handler=pw_extract,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_screenshot",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_screenshot",
        "description": "Capture a screenshot of the active page (includes SoM badges if tagged).",
        "parameters": {
            "type": "object",
            "properties": {
                "full_page": {"type": "boolean", "description": "Capture full scrolling page"}
            }
        }
    },
    handler=pw_screenshot,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_click",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_click",
        "description": "Click an element using som_id (from pw_browser_som_tag), CSS selector, or text.",
        "parameters": {
            "type": "object",
            "properties": {
                "som_id": {"type": "integer", "description": "SoM badge ID"},
                "selector": {"type": "string", "description": "CSS selector"},
                "text": {"type": "string", "description": "Text content"}
            }
        }
    },
    handler=pw_click,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_fill",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_fill",
        "description": "Fill an input field using som_id or CSS selector.",
        "parameters": {
            "type": "object",
            "properties": {
                "som_id": {"type": "integer", "description": "SoM badge ID"},
                "selector": {"type": "string", "description": "CSS selector"},
                "text": {"type": "string", "description": "Text to type"}
            },
            "required": ["text"]
        }
    },
    handler=pw_fill,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_hover",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_hover",
        "description": "Hover over an element using som_id or CSS selector.",
        "parameters": {
            "type": "object",
            "properties": {
                "som_id": {"type": "integer", "description": "SoM badge ID"},
                "selector": {"type": "string", "description": "CSS selector"}
            }
        }
    },
    handler=pw_hover,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_scroll",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_scroll",
        "description": "Scroll the active page.",
        "parameters": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "description": "down, up, right, left"},
                "amount": {"type": "integer", "description": "Scroll amount in pixels"}
            }
        }
    },
    handler=pw_scroll,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_dialog",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_dialog",
        "description": "Handle pending JS dialogs (alert/confirm/prompt).",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "accept or dismiss"},
                "prompt_text": {"type": "string", "description": "Text for prompt dialogs"}
            }
        }
    },
    handler=pw_dialog,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_get_logs",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_get_logs",
        "description": "Retrieve captured JS console logs, network errors, and dialog history.",
        "parameters": {
            "type": "object",
            "properties": {
                "clear": {"type": "boolean", "description": "Clear log queues after fetching"}
            }
        }
    },
    handler=pw_get_logs,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_switch_tab",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_switch_tab",
        "description": "Switch active tab/page by index.",
        "parameters": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "Tab index (starting at 0)"}
            },
            "required": ["index"]
        }
    },
    handler=pw_switch_tab,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_get_markdown",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_get_markdown",
        "description": "Convert active web page into clean, structured Markdown (preserving headings, links, lists, code blocks).",
        "parameters": {
            "type": "object",
            "properties": {}
        }
    },
    handler=pw_get_markdown,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_wait_for_element",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_wait_for_element",
        "description": "Wait for a dynamic element to appear/become visible in the DOM.",
        "parameters": {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "CSS selector to wait for"},
                "state": {"type": "string", "description": "visible, attached, detached, hidden (default visible)"},
                "timeout": {"type": "integer", "description": "Timeout in ms (default 10000)"}
            },
            "required": ["selector"]
        }
    },
    handler=pw_wait_for_element,
    check_fn=check_requirements
)

def pw_save_session(args: Dict[str, Any], **kwargs) -> str:
    filepath = args.get("filepath")
    if not filepath:
        return tool_error("filepath is required.")
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        cookies = daemon.context.cookies()
        storage = page.evaluate("""() => {
            return {
                localStorage: JSON.stringify(window.localStorage),
                sessionStorage: JSON.stringify(window.sessionStorage)
            };
        }""")
        session_data = {
            "url": page.url,
            "cookies": cookies,
            "localStorage": storage["localStorage"],
            "sessionStorage": storage["sessionStorage"]
        }
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(session_data, f, indent=2)
        return tool_result(success=True, filepath=filepath, url=page.url)
    except Exception as e:
        return tool_error(f"Failed to save session: {e}")

def pw_restore_session(args: Dict[str, Any], **kwargs) -> str:
    filepath = args.get("filepath")
    if not filepath:
        return tool_error("filepath is required.")
    page = daemon.get_page()
    if not page:
        return tool_error("No active page.")
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            session_data = json.load(f)
        
        daemon.context.clear_cookies()
        daemon.context.add_cookies(session_data["cookies"])
        
        page.goto(session_data["url"])
        page.wait_for_load_state("domcontentloaded")
        
        page.evaluate("""(data) => {
            const local = JSON.parse(data.localStorage);
            const session = JSON.parse(data.sessionStorage);
            window.localStorage.clear();
            window.sessionStorage.clear();
            for (let k in local) window.localStorage.setItem(k, local[k]);
            for (let k in session) window.sessionStorage.setItem(k, session[k]);
        }""", session_data)
        
        page.reload()
        page.wait_for_load_state("domcontentloaded")
        return tool_result(success=True, restored_url=page.url)
    except Exception as e:
        return tool_error(f"Failed to restore session: {e}")

registry.register(
    name="pw_browser_save_session",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_save_session",
        "description": "Save the current browser session (cookies, local storage, session storage) to a JSON file.",
        "parameters": {
            "type": "object",
            "properties": {
                "filepath": {"type": "string", "description": "Absolute path to save the session JSON file"}
            },
            "required": ["filepath"]
        }
    },
    handler=pw_save_session,
    check_fn=check_requirements
)

registry.register(
    name="pw_browser_restore_session",
    toolset="playwright_browser",
    schema={
        "name": "pw_browser_restore_session",
        "description": "Restore a saved browser session from a JSON file.",
        "parameters": {
            "type": "object",
            "properties": {
                "filepath": {"type": "string", "description": "Absolute path to the saved session JSON file"}
            },
            "required": ["filepath"]
        }
    },
    handler=pw_restore_session,
    check_fn=check_requirements
)
