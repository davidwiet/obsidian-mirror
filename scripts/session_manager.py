import os
import sys
import json
import datetime
import urllib.parse
import re
import platform
import subprocess

SESSIONS_DIR = "sessions"
STATE_FILE = os.path.join(".gemini", "dashboard_state.json")

def extract_text(content):
    if not content: return ""
    
    text = ""
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and "text" in part:
                text += part["text"] + "\n"
    else:
        text = str(content)
    
    # SURGICAL FIX: Nest and collapse <hook_context> blocks by default
    if "hook_context" in text:
        def collapse_hook(m):
            c = m.group(2).strip()
            c = c.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
            return f"\n> [!summary]- System Context\n" + "\n".join([f"> {line}" for line in c.split("\n")]) + "\n"

        # 1. Capture and collapse blocks (non-greedy)
        text = re.sub(
            r"(<hook_context>|&lt;hook_context&gt;)(.*?)(</hook_context>|&lt;/hook_context&gt;)",
            collapse_hook,
            text,
            flags=re.DOTALL | re.IGNORECASE
        )
        
        # 2. Convert any remaining stray/literal tags to safe text
        text = text.replace("<hook_context>", "hook_context")
        text = text.replace("</hook_context>", "/hook_context")
        text = text.replace("&lt;hook_context&gt;", "hook_context")
        text = text.replace("&lt;/hook_context&gt;", "/hook_context")

    # SURGICAL FIX: Remove illegal '### > [!TYPE]' combinations often used in reasoning
    # and ensure standard Obsidian callout syntax (space after '>')
    text = re.sub(r"^#+ >\s*(!\[|\[!)", r"> \1", text, flags=re.MULTILINE)
    text = re.sub(r"^>\[!", r"> [!", text, flags=re.MULTILINE)
    return text

def parse_ts(timestamp):
    try:
        return datetime.datetime.fromisoformat(timestamp.replace('Z', '+00:00')).strftime("%H:%M:%S")
    except:
        return ""

def clean_tty_output(output):
    """
    Detects and cleans raw TTY buffer objects from the CLI transcript.
    If the output is a list of lists of dicts (TTY cells), it flattens them to text.
    """
    if not output: return ""
    
    # CASE 1: List of lists (Full screen buffer)
    if isinstance(output, list) and len(output) > 0 and isinstance(output[0], list):
        text_lines = []
        for row in output:
            row_text = "".join(cell.get("text", "") for cell in row if isinstance(cell, dict)).strip()
            if row_text:
                text_lines.append(row_text)
        return "\n".join(text_lines)
    
    # CASE 2: Single list of dicts (Single line buffer)
    if isinstance(output, list) and len(output) > 0 and isinstance(output[0], dict):
        return "".join(item.get("text", "") for item in output if isinstance(item, dict)).strip()
    
    # CASE 3: JSON or String
    if isinstance(output, (dict, list)):
        return json.dumps(output, indent=2)
        
    return str(output).strip()

def get_mapping(session_id):
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            all_state = json.load(f)
            if session_id in all_state:
                return all_state[session_id].get("custom_title")
    return None

def set_mapping(session_id, title):
    all_state = {}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            all_state = json.load(f)
    
    if session_id not in all_state:
        all_state[session_id] = {"turns": []}
    
    all_state[session_id]["custom_title"] = title
    with open(STATE_FILE, "w") as f:
        json.dump(all_state, f)

def generate_markdown(transcript_path, output_path, active_prompt=None):
    if not os.path.exists(transcript_path): return
    
    try:
        with open(transcript_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except:
        return

    session_id = data.get("sessionId", "unknown")
    messages = data.get("messages", [])
    
    # Check for in-document title change
    if os.path.exists(output_path):
        with open(output_path, "r") as f:
            head = f.read(1000)
            m = re.search(r"^# (?!Session:)(.*)$", head, re.MULTILINE)
            if m:
                new_title = m.group(1).strip()
                old_title = get_mapping(session_id)
                if new_title and new_title != old_title:
                    # RENAME DETECTED
                    set_mapping(session_id, new_title)
                    new_path = os.path.join(SESSIONS_DIR, f"{new_title}.md")
                    if os.path.exists(output_path):
                        os.rename(output_path, new_path)
                    output_path = new_path

    # Load supplemental thoughts from dashboard_state.json
    supplemental_thoughts = []
    custom_title = None
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r") as f:
                all_state = json.load(f)
                session_state = all_state.get(session_id, {})
                custom_title = session_state.get("custom_title")
                # Extract thoughts from the 'history' of each turn in dashboard_state
                for turn in session_state.get("turns", []):
                    for h in turn.get("history", []):
                        if isinstance(h, str) and h.startswith("> **Thought:**"):
                            thought_text = h.replace("> **Thought:**", "").strip()
                            if thought_text:
                                supplemental_thoughts.append(thought_text)
    except:
        pass

    # Track message IDs to prevent any form of duplication
    seen_msg_ids = set()
    turns = []
    current_turn = None
    
    def process_tool_call(tc):
        try:
            name = tc.get("name") or tc.get("content", "tool")
            args = tc.get("args") or tc.get("arguments", {})
            if isinstance(args, str):
                try: args = json.loads(args)
                except: pass
            
            result = tc.get("resultDisplay", "")
            if not result and "result" in tc:
                result = clean_tty_output(tc["result"])
            
            if not isinstance(result, str):
                if isinstance(result, dict) and "summary" in result:
                    result = result["summary"]
                else:
                    result = str(result)
            
            if len(result) > 5000:
                result = result[:5000] + "\n... [Truncated for Dashboard Performance] ..."
            
            status = tc.get("status", "completed")
            
            desc = tc.get("description", "").strip()
            d_name = tc.get("displayName", "")
            is_meta = "=>" in desc or "scripts/" in desc or ".py" in desc or "def " in desc
            if not desc or len(desc) <= 3 or desc == name or desc == d_name or is_meta:
                if d_name:
                    if d_name == "ReadFile": desc = f"Reading: {args.get('file_path')}"
                    elif d_name == "ReadFolder": desc = f"Listing: {args.get('dir_path')}"
                    elif d_name == "Shell": 
                        cmd = args.get("command", "").strip()
                        cmd_short = cmd.split(";")[0].split("|")[0].strip()
                        if len(cmd_short) > 40: cmd_short = cmd_short[:37] + "..."
                        desc = f"Shell: {cmd_short}"
                    elif d_name == "Grep": desc = f"Search: {args.get('pattern')}"
                    else: desc = f"Action: {d_name}"
                else:
                    desc = f"Action: {name}"
            
            header = desc
            arg_str = json.dumps(args, indent=2).replace("'''", "'''")
            if len(arg_str) > 2000: arg_str = arg_str[:2000] + "..."
            
            entry = f"> [!todo]- {header}\n"
            entry += f"> **Tool:** `{name}` ({status})\n"
            entry += f"> \n"
            entry += f"> **Input:**\n> ```json\n"
            for line in arg_str.split("\n"):
                entry += f"> {line}\n"
            entry += f"> ```\n"
            
            if result:
                clean_result = result.replace("'''", "'''")
                entry += f"> **Output:**\n> ```\n"
                for line in clean_result.split("\n"):
                    entry += f"> {line}\n"
                entry += f"> ```\n"
            return entry
        except Exception as e:
            return f"> *[Error rendering tool call: {str(e)}]*\n"

    for msg in messages:
        msg_id = msg.get("id")
        if msg_id in seen_msg_ids: continue
        seen_msg_ids.add(msg_id)
        mtype = msg.get("type")
        if mtype == "user":
            if current_turn: turns.append(current_turn)
            current_turn = {"user": msg, "thoughts": [], "tools": [], "assistant": None}
        elif current_turn:
            if mtype == "thought":
                t_content = str(msg.get("content", "")).strip()
                if t_content: current_turn["thoughts"].append({"subj": "Reasoning", "desc": t_content})
            elif mtype == "tool_call":
                current_turn["tools"].append(process_tool_call(msg))
            elif mtype == "gemini":
                if "thoughts" in msg:
                    for t in msg["thoughts"]:
                        subj = str(t.get("subject", "Reasoning")).strip()
                        desc = str(t.get("description", "")).strip()
                        if desc: current_turn["thoughts"].append({"subj": subj, "desc": desc})
                if "toolCalls" in msg:
                    for tc in msg["toolCalls"]:
                        current_turn["tools"].append(process_tool_call(tc))
                if msg.get("content"):
                    current_turn["assistant"] = msg
    
    if current_turn: turns.append(current_turn)

    # REWIND DETECTION
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r") as f:
                all_state = json.load(f)
            if session_id in all_state:
                session_state = all_state[session_id]
                transcript_user_count = len([m for m in messages if m.get("type") == "user"])
                state_turn_count = len(session_state.get("turns", []))
                if transcript_user_count < state_turn_count and transcript_user_count > 0:
                    session_state["turns"] = session_state["turns"][:transcript_user_count]
                    all_state[session_id] = session_state
                    with open(STATE_FILE, "w") as f:
                        json.dump(all_state, f)
    except:
        pass

    if supplemental_thoughts and turns:
        for st in supplemental_thoughts:
            exists = any(st in t["desc"] for t in turns[-1]["thoughts"])
            if not exists:
                turns[-1]["thoughts"].append({"subj": "Agent Note", "desc": st})

    if active_prompt:
        prompt_in_history = False
        if turns:
            last_u_text = extract_text(turns[-1]["user"].get("content")).strip()
            if active_prompt.strip() == last_u_text:
                prompt_in_history = True
        if not prompt_in_history:
            turns.append({
                "user": {"timestamp": datetime.datetime.now().isoformat(), "content": [{"text": active_prompt}]},
                "thoughts": [], "tools": [], "assistant": None
            })

    # DOCUMENT HEADER
    md = f"> [!meta]- Session ID: `{session_id}`\n"
    if custom_title:
        md += f"# {custom_title}\n\n"
    else:
        md += f"# Session: {session_id}\n\n"

    for turn in turns:
        try:
            u = turn["user"]
            ts = parse_ts(u.get("timestamp"))
            u_text = extract_text(u.get("content"))
            md += f"### **User ({ts})**\n"
            md += f"> [!question]+ User Input\n"
            for line in u_text.strip().split("\n"):
                md += f"> {line}\n"
            md += "\n"
            
            if turn["thoughts"] or turn["tools"]:
                md += "> [!abstract]+ Thinking & Tool History\n"
                for t in turn["thoughts"]:
                    md += f"> > [!info]+ {t['subj']}\n"
                    for line in t['desc'].split("\n"):
                        md += f"> > {line}\n"
                    md += "> \n"
                for tool_entry in turn["tools"]:
                    for line in tool_entry.strip().split("\n"):
                        if line.startswith("> "): md += f"> {line}\n"
                        else: md += f"> > {line}\n"
                    md += "> \n"
                md += "\n"
                
            if turn["assistant"]:
                ts_a = parse_ts(turn["assistant"].get("timestamp"))
                a_text = extract_text(turn["assistant"].get("content"))
                md += f"### **Assistant ({ts_a}):**\n\n{a_text.strip()}\n\n---\n\n"
            else:
                md += f"#### **Assistant (Working...):**\n\n*Watching the wheels turn...*\n\n---\n\n"
        except Exception as e:
            md += f"\n> *[Error rendering turn: {str(e)}]*\n\n"
            continue

    temp_path = output_path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        f.write(md)
    os.replace(temp_path, output_path)

def handle_event(context):
    event = context.get("hook_event_name")
    session_id = context.get("session_id")
    transcript_path = context.get("transcript_path")
    cwd = context.get("cwd")
    prompt = context.get("prompt", "").strip()
    if not session_id or not transcript_path or not cwd: return
    
    # Resolve output path based on mapping
    title = get_mapping(session_id)
    filename = f"{title}.md" if title else f"{session_id}.md"
    output_path = os.path.join(SESSIONS_DIR, filename)
    
    if not os.path.exists(SESSIONS_DIR): os.makedirs(SESSIONS_DIR)

    # Initialize state
    if not os.path.exists(os.path.dirname(STATE_FILE)): os.makedirs(os.path.dirname(STATE_FILE))
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r") as f: all_state = json.load(f)
        else: all_state = {}
        if session_id not in all_state:
            all_state[session_id] = {"start_time": datetime.datetime.now().timestamp(), "turns": []}
        if event == "BeforeAgent" and prompt:
            last_prompt = all_state[session_id]["turns"][-1]["prompt"] if all_state[session_id]["turns"] else ""
            if prompt != last_prompt:
                all_state[session_id]["turns"].append({
                    "time": datetime.datetime.now().strftime("%H:%M:%S"),
                    "prompt": prompt, "history": [], "response": None,
                    "start_time": datetime.datetime.now().timestamp()
                })
        with open(STATE_FILE, "w") as f: json.dump(all_state, f)
    except: pass

    if event in ["SessionStart", "BeforeAgent", "AfterTool", "AfterAgent"]:
        if event in ["SessionStart", "BeforeAgent"]:
            if os.path.exists(transcript_path) and os.path.getsize(transcript_path) > 10:
                abs_file_path = os.path.abspath(os.path.join(cwd, output_path))
                encoded_path = urllib.parse.quote(abs_file_path)
                uri = f"obsidian://open?path={encoded_path}"
                if platform.system() == "Windows": os.system(f'start "" "{uri}"')
                else: os.system(f'open "{uri}"')

        if event == "BeforeAgent" and prompt.startswith("/rename "):
            new_title = prompt[len("/rename "):].strip()
            if new_title:
                old_path = output_path
                new_path = os.path.join(SESSIONS_DIR, f"{new_title}.md")
                set_mapping(session_id, new_title)
                if os.path.exists(old_path): os.rename(old_path, new_path)
                output_path = new_path
            sys.exit(2)

        active_prompt = prompt if event == "BeforeAgent" else None
        generate_markdown(transcript_path, output_path, active_prompt=active_prompt)

if __name__ == "__main__":
    try:
        if len(sys.argv) > 1:
            session_id = sys.argv[1]
            transcript_path = None
            search_dirs = [os.path.join(".gemini", "transcripts"), os.path.join(os.path.expanduser("~"), ".gemini", "tmp", "ai", "chats")]
            for sd in search_dirs:
                if not os.path.exists(sd): continue
                for f in os.listdir(sd):
                    if session_id in f and f.endswith(".json"):
                        transcript_path = os.path.join(sd, f)
                        break
                if transcript_path: break
            if transcript_path:
                title = get_mapping(session_id)
                output_path = os.path.join(SESSIONS_DIR, f"{title}.md" if title else f"{session_id}.md")
                generate_markdown(transcript_path, output_path)
            sys.exit(0)
        input_data = sys.stdin.read()
        if not input_data: sys.exit(0)
        context = json.loads(input_data)
        handle_event(context)
    except: pass
    print(json.dumps({}))
