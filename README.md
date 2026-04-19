# Obsidian Mirror for Gemini CLI

[![Platform: macOS | Windows | Linux](https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-lightgrey.svg)](#)
[![Version: 1.3.0](https://img.shields.io/badge/version-1.3.0-blue.svg)](#)

> [!abstract] Overview
> **Obsidian Mirror** is an autonomous, high-fidelity extension for the Gemini CLI that transforms terminal-based engineering sessions into richly structured Markdown dashboards within an Obsidian vault.

## 🚀 Features

### 1. Semantic Mirroring (v4.1)
Every turn is rendered into a chronological Markdown document, utilizing **Obsidian Callouts** for logical hierarchy.
- **[!question] User Input:** High-contrast blocks for user prompts.
- **[!abstract] Reasoning:** Collapsible history of agent thoughts and tool executions.
- **[!info] Structural Headers:** Intelligent inference of tool actions (e.g., `Reading: STM.md`).

### 2. Autonomous Ecosystem
- **Rewind Detection:** Automatically prunes the dashboard state when a session is rewound, preventing "Ghost History."
- **Layout Self-Audit:** An integrated diagnostic engine (`self_audit.py`) verifies syntax and layout integrity after every turn.
- **Zero-Latency Mirroring:** Prompt mirroring ensures the dashboard updates the moment you press Enter.

### 3. Cross-Platform Stability
Supports **macOS**, **Windows (PC)**, and **Linux**. Handles platform-specific URI schemes and filesystem link limitations autonomously.

## 🛠 Installation

1. **Clone the extension:**
   ```bash
   git clone https://github.com/davidwiet/obsidian-mirror.git
   ```

2. **Link to Gemini CLI:**
   ```bash
   gemini extensions link ./obsidian-mirror
   ```

3. **Configure Obsidian:**
   Ensure the **Obsidian Terminal** plugin is installed for the full integrated experience.

## 📁 Directory Structure
```text
obsidian-mirror/
├── gemini-extension.json    # Extension Manifest
├── SKILL.md                 # Agent Behavioral Mandates
├── README.md                # This Guide
├── assets/                  # Graphics & Diagrams
└── scripts/
    ├── session_manager.py   # The Core Engine
    ├── self_audit.py        # Integrity Diagnostic
    └── post_thought.py      # Tactical Injection
```

## 📜 Core Mandates (v3.5)
The extension enforces a "Zero-Burden" architecture where the model is prompted via `SKILL.md` to:
- Use **Mermaid.js** for architectural diagrams.
- Use **LaTeX** for formal notation.
- Maintain **Semantic Callouts** for all metadata.

---
*Created by David Wietchner | Optimized for the Stochastic Dialectician Architecture.*
