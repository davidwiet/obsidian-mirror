import os
import sys
import json
import datetime
import urllib.parse
import re
import platform
import subprocess

SESSIONS_DIR = "sessions"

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

def generate_markdown(transcript_path, output_path, active_prompt=None):
    if not os.path.exists(transcript_path): return
    
    try:
        with open(transcript_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except:
        return

    session_id = data.get("sessionId", "unknown")
    messages = data.get("messages", [])
    
    # Load supplemental thoughts from dashboard_state.json
    supplemental_thoughts = []
    try:
        state_file = os.path.join(".gemini", "dashboard_state.json")
        if os.path.exists(state_file):
            with open(state_file, "r") as f:
                all_state = json.load(f)
                session_state = all_state.get(session_id, {})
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
                # If resultDisplay is a dict (like search results), use its summary or stringify it
                if isinstance(result, dict) and "summary" in result:
                    result = result["summary"]
                else:
                    result = str(result)
            
            if len(result) > 5000:
                result = result[:5000] + "\n... [Truncated for Dashboard Performance] ..."
            
            status = tc.get("status", "completed")
            
            # INTELLIGENT HEADER RESOLUTION
            desc = tc.get("description", "").strip()
            d_name = tc.get("displayName", "")
            
            # Use structural fallback if manual description is missing, too short, or a literal path/code meta-header
            is_meta = "=>" in desc or "scripts/" in desc or ".py" in desc or "def " in desc
            if not desc or len(desc) <= 3 or desc == name or desc == d_name or is_meta:
                if d_name:
                    # Map tool names to concise, structural descriptions
                    if d_name == "ReadFile": desc = f"Reading: {args.get('file_path')}"
                    elif d_name == "ReadFolder": desc = f"Listing: {args.get('dir_path')}"
                    elif d_name == "Shell": 
                        cmd = args.get("command", "").strip()
                        # Extract first meaningful part of the command
                        cmd_short = cmd.split(";")[0].split("|")[0].strip()
                        if len(cmd_short) > 40: cmd_short = cmd_short[:37] + "..."
                        desc = f"Shell: {cmd_short}"
                    elif d_name == "Grep": desc = f"Search: {args.get('pattern')}"
                    else: desc = f"Action: {d_name}"
                else:
                    desc = f"Action: {name}"
            
            header = desc
            
            # Escape backticks in tool inputs/outputs to prevent breaking the code block
            arg_str = json.dumps(args, indent=2).replace("```", "'''")
            if len(arg_str) > 2000: arg_str = arg_str[:2000] + "..."
            
            # Using bold instead of headers to prevent breaking the parent callout
            # Collapsed by default ('-')
            entry = f"> [!todo]- {header}\n"
            entry += f"> **Tool:** `{name}` ({status})\n"
            entry += f"> \n"
            entry += f"> **Input:**\n> ```json\n"
            for line in arg_str.split("\n"):
                entry += f"> {line}\n"
            entry += f"> ```\n"
            
            if result:
                clean_result = result.replace("```", "'''")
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
                # Extract thoughts from array
                if "thoughts" in msg:
                    for t in msg["thoughts"]:
                        subj = str(t.get("subject", "Reasoning")).strip()
                        desc = str(t.get("description", "")).strip()
                        if desc: current_turn["thoughts"].append({"subj": subj, "desc": desc})
                # Extract embedded tool calls
                if "toolCalls" in msg:
                    for tc in msg["toolCalls"]:
                        current_turn["tools"].append(process_tool_call(tc))
                # Capture final response
                if msg.get("content"):
                    current_turn["assistant"] = msg
    
    if current_turn: turns.append(current_turn)

    # REWIND DETECTION & STATE PRUNING
    try:
        state_file = os.path.join(".gemini", "dashboard_state.json")
        if os.path.exists(state_file):
            with open(state_file, "r") as f:
                all_state = json.load(f)
            
            if session_id in all_state:
                session_state = all_state[session_id]
                # Count actual user prompts in the transcript history
                transcript_user_count = len([m for m in messages if m.get("type") == "user"])
                state_turn_count = len(session_state.get("turns", []))
                
                # If the transcript has fewer user prompts than the state, a rewind has occurred
                if transcript_user_count < state_turn_count and transcript_user_count > 0:
                    # Prune the state to match the transcript count
                    session_state["turns"] = session_state["turns"][:transcript_user_count]
                    all_state[session_id] = session_state
                    with open(state_file, "w") as f:
                        json.dump(all_state, f)
    except:
        pass

    # Inject supplemental thoughts into the relevant turns
    # For now, we just append them to the last turn if they aren't there
    if supplemental_thoughts and turns:
        for st in supplemental_thoughts:
            exists = any(st in t["desc"] for t in turns[-1]["thoughts"])
            if not exists:
                turns[-1]["thoughts"].append({"subj": "Agent Note", "desc": st})

    # Zero Latency prompt injection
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

    md = f"# Session: {session_id}\n\n"
    for turn in turns:
        try:
            u = turn["user"]
            ts = parse_ts(u.get("timestamp"))
            u_text = extract_text(u.get("content"))
            
            # DISTINCT USER INPUT: Nested in a specific callout
            md += f"### **User ({ts})**\n"
            md += f"> [!question]+ User Input\n"
            for line in u_text.strip().split("\n"):
                md += f"> {line}\n"
            md += "\n"
            
            if turn["thoughts"] or turn["tools"]:
                # Parent callout: Expanded by default (+)
                md += "> [!abstract]+ Thinking & Tool History\n"
                for t in turn["thoughts"]:
                    # Nested callout for each thought: Expanded by default (+)
                    md += f"> > [!info]+ {t['subj']}\n"
                    for line in t['desc'].split("\n"):
                        md += f"> > {line}\n"
                    # CRITICAL: Separate sibling thoughts with a parent-level blank line
                    md += "> \n"
                
                for tool_entry in turn["tools"]:
                    # Tool entries already have their internal '>' prefixing
                    for line in tool_entry.strip().split("\n"):
                        # If the line already starts with '> ', we only add ONE more '> ' for nesting
                        if line.startswith("> "):
                            md += f"> {line}\n"
                        else:
                            md += f"> > {line}\n"
                    # Separate tool calls with a parent-level blank line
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

    # Use atomic write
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
    output_path = os.path.join(SESSIONS_DIR, f"{session_id}.md")
    if not os.path.exists(SESSIONS_DIR): os.makedirs(SESSIONS_DIR)

    # Initialize dashboard_state.json for the new session
    state_file = os.path.join(".gemini", "dashboard_state.json")
    if not os.path.exists(os.path.dirname(state_file)): os.makedirs(os.path.dirname(state_file))
    
    try:
        if os.path.exists(state_file):
            with open(state_file, "r") as f:
                all_state = json.load(f)
        else:
            all_state = {}
            
        if session_id not in all_state:
            all_state[session_id] = {
                "start_time": datetime.datetime.now().timestamp(),
                "turns": []
            }
        
        # If we have a prompt (BeforeAgent), add a placeholder turn to dashboard_state
        if event == "BeforeAgent" and prompt:
            # Check if turn already exists to avoid duplicates
            last_prompt = all_state[session_id]["turns"][-1]["prompt"] if all_state[session_id]["turns"] else ""
            if prompt != last_prompt:
                all_state[session_id]["turns"].append({
                    "time": datetime.datetime.now().strftime("%H:%M:%S"),
                    "prompt": prompt,
                    "history": [],
                    "response": None,
                    "start_time": datetime.datetime.now().timestamp()
                })
        
        with open(state_file, "w") as f:
            json.dump(all_state, f)
    except:
        pass

    if event in ["SessionStart", "BeforeAgent", "AfterTool", "AfterAgent"]:
        if event in ["SessionStart", "BeforeAgent"]:
            # AUTO-FOCUS: Trigger on new sessions or first prompt
            if os.path.exists(transcript_path) and os.path.getsize(transcript_path) > 10:
                abs_file_path = os.path.abspath(os.path.join(cwd, output_path))
                encoded_path = urllib.parse.quote(abs_file_path)
                uri = f"obsidian://open?path={encoded_path}"
                
                # Cross-platform open command
                if platform.system() == "Windows":
                    os.system(f'start "" "{uri}"')
                else:
                    os.system(f'open "{uri}"')

        if event == "BeforeAgent" and prompt.startswith("/rename "):
            custom_name = prompt[len("/rename "):].strip()
            link_path = os.path.join(SESSIONS_DIR, f"{custom_name}.md")
            if os.path.exists(link_path): os.remove(link_path)
            
            # Windows requires admin or specific config for symlinks; fall back to hardlink or copy
            try:
                if platform.system() == "Windows":
                    subprocess.run(["cmd", "/c", "mklink", link_path, f"{session_id}.md"], check=True)
                else:
                    os.symlink(f"{session_id}.md", link_path)
            except:
                # Absolute fallback: simple copy if linking fails
                import shutil
                shutil.copy(os.path.join(SESSIONS_DIR, f"{session_id}.md"), link_path)
            sys.exit(2)

        active_prompt = prompt if event == "BeforeAgent" else None
        generate_markdown(transcript_path, output_path, active_prompt=active_prompt)

if __name__ == "__main__":
    try:
        if len(sys.argv) > 1:
            # Manual refresh mode: python3 session_manager.py <session_id>
            session_id = sys.argv[1]
            # Search for the transcript path in common locations
            transcript_path = None
            search_dirs = [
                os.path.join(".gemini", "transcripts"),
                os.path.join(os.path.expanduser("~"), ".gemini", "tmp", "ai", "chats")
            ]
            for sd in search_dirs:
                if not os.path.exists(sd): continue
                for f in os.listdir(sd):
                    if session_id in f and f.endswith(".json"):
                        transcript_path = os.path.join(sd, f)
                        break
                if transcript_path: break
            
            if transcript_path:
                output_path = os.path.join(SESSIONS_DIR, f"{session_id}.md")
                generate_markdown(transcript_path, output_path)
            sys.exit(0)

        input_data = sys.stdin.read()
        if not input_data: sys.exit(0)
        context = json.loads(input_data)
        handle_event(context)
    except:
        pass
    print(json.dumps({}))
