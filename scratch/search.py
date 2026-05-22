with open(r"c:\Users\ICONS\Desktop\hermes-agent-main\scripts\install.ps1", "r", encoding="utf-8", errors="ignore") as f:
    lines = f.readlines()
    for i, line in enumerate(lines):
        if "RepoUrlHttps" in line or "git clone" in line:
            print(f"--- Line {i+1} ---")
            for j in range(max(0, i-5), min(len(lines), i+10)):
                print(f"{j+1}: {lines[j]}", end="")
