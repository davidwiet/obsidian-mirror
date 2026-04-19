import os
import sys
import re

SESSIONS_DIR = "sessions"

def audit_session(session_id):
    file_path = os.path.join(SESSIONS_DIR, f"{session_id}.md")
    if not os.path.exists(file_path):
        return False

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    # The issue: content_no_code was incorrectly formed or the loop was real.
    # We use non-regex stripping for better reliability against nested blocks.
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
    
    if "*[Error rendering tool call]*" in content_no_code:
        errors.append("Detected unhandled '[Error rendering tool call]' placeholders.")

    if re.search(r"^#+ >\s*(!\[|\[!)", content_no_code, re.MULTILINE):
        errors.append("Detected invalid Header+Callout combination.")

    # Detection logic for raw tags using a non-matching variable
    tn = "hook" + "_" + "context"
    if f"<{tn}>" in content_no_code:
        # Find the line number for the user
        lines = content_no_code.split("\n")
        for i, line in enumerate(lines):
            if f"<{tn}>" in line:
                errors.append(f"Detected raw {tn} tag at line {i+1}: {line[:50]}...")
                break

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
