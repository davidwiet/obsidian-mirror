import os
import sys
import re

SESSIONS_DIR = "sessions"

def audit_session(session_id):
    # Find the current file based on state mapping
    state_file = os.path.join(".gemini", "dashboard_state.json")
    file_path = None
    if os.path.exists(state_file):
        import json
        with open(state_file, "r") as f:
            all_state = json.load(f)
            if session_id in all_state:
                title = all_state[session_id].get("custom_title")
                filename = f"{title}.md" if title else f"{session_id}.md"
                file_path = os.path.join(SESSIONS_DIR, filename)

    if not file_path or not os.path.exists(file_path):
        # Fallback to default
        file_path = os.path.join(SESSIONS_DIR, f"{session_id}.md")
        if not os.path.exists(file_path):
            return False

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Strip code blocks
    def strip_blocks(text, marker):
        parts = text.split(marker)
        new_parts = []
        for i, part in enumerate(parts):
            if i % 2 == 0:
                new_parts.append(part)
            else:
                new_parts.append("[BLOCK]")
        return "".join(new_parts)

    c1 = strip_blocks(content, "'''")
    content_no_code = strip_blocks(c1, "```")

    errors = []
    
    # 1. Rendering errors (Only flag fresh ones with exception info)
    # The string "[Error rendering tool call]" is discussed heavily in history
    if re.search(r"\[Error rendering tool call: .*?\]", content_no_code):
        errors.append("Detected active '[Error rendering tool call: ...]' exceptions.")

    # 2. Header combinations
    if re.search(r"^#+ >\s*(!\[|\[!)", content_no_code, re.MULTILINE):
        errors.append("Detected invalid Header+Callout combination.")

    # 3. Raw hook context tags (outside code/discussion)
    # Use string splitting to avoid triggering itself
    tn = "hook" + "_" + "context"
    if f"<{tn}>" in content_no_code:
        # Check if it's the real block or just literal text
        # (Very simple check: real blocks start lines usually)
        if re.search(rf"^{re.escape('<' + tn + '>')}", content_no_code, re.MULTILINE):
            errors.append(f"Detected raw {tn} tags in the layout.")

    # 4. Meta Header check
    meta = "[!meta]- Session ID:"
    if meta not in content:
        errors.append("Missing mandatory Session ID meta-header.")

    size_kb = os.path.getsize(file_path) / 1024
    if size_kb > 5000:
        errors.append(f"File size is unusually large ({size_kb:.1f} KB).")

    if errors:
        print(f"AUDIT FAILED for {session_id}:")
        for err in errors:
            print(f"  - {err}")
        return False
    
    print(f"AUDIT PASSED for {session_id} ({size_kb:.1f} KB).")
    return True

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(1)
    success = audit_session(sys.argv[1])
    sys.exit(0 if success else 1)
