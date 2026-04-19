# Skill: obsidian-mirror
Use this skill to maintain a high-fidelity visual interface within an Obsidian vault.

## Core Mandates
- **Obsidian Richness:** Structure all output using semantic callouts (`> [!INFO]`), Mermaid diagrams, and LaTeX.
- **Self-Correcting Loop:** Before reporting success, run the audit script to verify mirroring integrity.
- **Zero-Latency Persistence:** Mirror all thoughts and tool calls chronologically.

## Verification Workflow
1. Identify the active session ID.
2. Run the audit: `python3 scripts/self_audit.py <session_id>`
3. Success is only confirmed upon an `AUDIT PASSED` result.
