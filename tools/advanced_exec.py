import json
import subprocess
import sys
import traceback
import tempfile
import os
from io import StringIO
from typing import Dict, Any, Optional, List
from tools.registry import registry, tool_result, tool_error

_PERSISTENT_GLOBALS: Dict[str, Any] = {}

def check_requirements() -> bool:
    return True

def adv_run_command(args: Dict[str, Any], **kwargs) -> str:
    command = args.get("command")
    auto_repair = args.get("auto_repair", True)
    if not command:
        return tool_error("command is required.")
        
    max_attempts = 3 if auto_repair else 1
    repair_log: List[Dict[str, Any]] = []
    current_command = command
    attempt = 0
    
    while attempt < max_attempts:
        attempt += 1
        try:
            result = subprocess.run(
                current_command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode == 0:
                return tool_result(
                    success=True,
                    attempt=attempt,
                    command_executed=current_command,
                    output=result.stdout,
                    repair_log=repair_log
                )
            else:
                error_msg = result.stderr or result.stdout
                repair_log.append({
                    "attempt": attempt,
                    "failed_command": current_command,
                    "error": error_msg.strip()
                })
                
                if auto_repair and attempt < max_attempts:
                    # Basic automated error recovery heuristics
                    if "not found" in error_msg or "is not recognized" in error_msg:
                        current_command = current_command.replace("'", "").replace('"', "")
                    elif "syntax error" in error_msg.lower() or "invalid syntax" in error_msg.lower():
                        current_command = current_command.strip()
                    else:
                        break
                else:
                    break
        except subprocess.TimeoutExpired:
            repair_log.append({
                "attempt": attempt,
                "failed_command": current_command,
                "error": "Command timed out."
            })
            break
        except Exception as e:
            repair_log.append({
                "attempt": attempt,
                "failed_command": current_command,
                "error": str(e)
            })
            break
            
    return json.dumps({
        "error": "Command failed after maximum attempts.",
        "success": False,
        "final_attempt": attempt,
        "repair_log": repair_log
    }, ensure_ascii=False)

def adv_run_script(args: Dict[str, Any], **kwargs) -> str:
    language = args.get("language")
    code = args.get("code")
    if not language or not code:
        return tool_error("language and code are required.")
        
    if language.lower() not in ["python", "bash", "sh"]:
        return tool_error(f"Unsupported language: {language}")
        
    ext = ".py" if language.lower() == "python" else ".sh"
    with tempfile.NamedTemporaryFile(suffix=ext, mode="w", delete=False) as f:
        f.write(code)
        script_path = f.name
        
    try:
        cmd = f"python {script_path}" if language.lower() == "python" else f"bash {script_path}"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
        if result.returncode == 0:
            return tool_result(success=True, output=result.stdout, stderr=result.stderr)
        else:
            return tool_error(f"Script failed: {result.stderr or result.stdout}")
    finally:
        if os.path.exists(script_path):
            os.remove(script_path)

def adv_eval_python(args: Dict[str, Any], **kwargs) -> str:
    expression = args.get("expression")
    if not expression:
        return tool_error("expression is required.")
        
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    redirected_stdout = StringIO()
    redirected_stderr = StringIO()
    sys.stdout = redirected_stdout
    sys.stderr = redirected_stderr
    
    try:
        exec(expression, _PERSISTENT_GLOBALS)
        stdout_val = redirected_stdout.getvalue()
        stderr_val = redirected_stderr.getvalue()
        return tool_result(success=True, output=stdout_val, stderr=stderr_val)
    except Exception as e:
        tb_str = traceback.format_exc()
        return json.dumps({
            "error": str(e),
            "success": False,
            "traceback": tb_str
        }, ensure_ascii=False)
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr

def adv_context_compressor(args: Dict[str, Any], **kwargs) -> str:
    text = args.get("text", "")
    max_chars = args.get("max_chars", 5000)
    if len(text) <= max_chars:
        return tool_result(success=True, compressed=False, text=text)
    
    # Preserve first 20% and last 80%
    head_len = int(max_chars * 0.2)
    tail_len = int(max_chars * 0.8)
    head = text[:head_len]
    tail = text[-tail_len:]
    truncated_count = len(text) - head_len - tail_len
    
    compressed_text = f"{head}\n\n[... TRUNCATED {truncated_count} CHARS (Context Compression) ...]\n\n{tail}"
    return tool_result(success=True, compressed=True, original_len=len(text), text=compressed_text)

registry.register(
    name="adv_run_command",
    toolset="advanced_exec",
    schema={
        "name": "adv_run_command",
        "description": "Execute a system command with automated error recovery/retry.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command to run"},
                "auto_repair": {"type": "boolean", "description": "Attempt auto repair on failure"}
            },
            "required": ["command"]
        }
    },
    handler=adv_run_command,
    check_fn=check_requirements
)

registry.register(
    name="adv_run_script",
    toolset="advanced_exec",
    schema={
        "name": "adv_run_script",
        "description": "Run a script in python or bash.",
        "parameters": {
            "type": "object",
            "properties": {
                "language": {"type": "string", "description": "Language (python, bash)"},
                "code": {"type": "string", "description": "Script code"}
            },
            "required": ["language", "code"]
        }
    },
    handler=adv_run_script,
    check_fn=check_requirements
)

registry.register(
    name="adv_eval_python",
    toolset="advanced_exec",
    schema={
        "name": "adv_eval_python",
        "description": "Evaluate a Python expression or code block in a persistent interpreter.",
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "Python code/expression"}
            },
            "required": ["expression"]
        }
    },
    handler=adv_eval_python,
    check_fn=check_requirements
)

registry.register(
    name="adv_context_compressor",
    toolset="advanced_exec",
    schema={
        "name": "adv_context_compressor",
        "description": "Compress long command outputs or logs by preserving head and tail to save LLM context window.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Long text/output to compress"},
                "max_chars": {"type": "integer", "description": "Maximum characters to keep (default 5000)"}
            },
            "required": ["text"]
        }
    },
    handler=adv_context_compressor,
    check_fn=check_requirements
)
