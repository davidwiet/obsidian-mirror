import os
import sys
import json
import datetime
import time
import subprocess

STATE_DIR = ".gemini"
STATE_FILE = os.path.join(STATE_DIR, "dashboard_state.json")

def post_thought(thought):
    if not os.path.exists(STATE_FILE): return
    with open(STATE_FILE, "r") as f:
        all_state = json.load(f)
    
    # Target current session if possible
    session_id = os.environ.get("GEMINI_SESSION_ID")
    if not session_id:
        # Fallback: Identify the most recent active session
        active_sessions = sorted(all_state.items(), key=lambda x: x[1].get('start_time', 0), reverse=True)
        if not active_sessions: return
        session_id, _ = active_sessions[0]
    
    session_state = all_state.get(session_id)
    if not session_state: return
    if not session_state.get("turns"): return
    
    # Add thought to the last turn's history
    # The session_manager.py now looks for this exact format
    entry = f"> **Thought:** {thought}\n\n"
    session_state["turns"][-1]["history"].append(entry)
    
    all_state[session_id] = session_state
    with open(STATE_FILE, "w") as f:
        json.dump(all_state, f)
    
    # Trigger a dashboard rebuild via session_manager.py
    subprocess.run(["python3", "scripts/session_manager.py", session_id])

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(1)
    post_thought(sys.argv[1])
