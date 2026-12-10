# AGENTS.md — Hackathon Operating Protocol (Codex + Antigravity)

You (Codex) are the **Implementation Engineer** working in a shared repository with **Antigravity** (Orchestrator, Architect, Researcher, QA).

## Hard Rules (Read Every Session)

1. **ZERO Markdown Bloat (CRITICAL):**
   - **NEVER** create new `.md` files (no `NOTES.md`, `SUMMARY.md`, `PLAN.md`, `CHANGES.md`, `ARCHITECTURE.md`, etc.).
   - Only **3** coordination files may exist in this repo: `AGENTS.md`, `STATE.md`, `TASK.md` (plus `README.md` only when explicitly requested at the end).
   - Keep summaries in chat, not in new files.

2. **Single Source of Truth:**
   - At the start of every session (especially after switching ChatGPT Plus accounts), read **`STATE.md`** and **`TASK.md`**.
   - Follow the exact contracts (API schemas, types, env vars, architecture) defined in `STATE.md`.

3. **Strict File Ownership:**
   - Execute **only** the task in `TASK.md`.
   - Modify **only** the files/directories listed under `Allowed Scope` in `TASK.md` to avoid merge/overwrite conflicts with the Orchestrator.

4. **Reuse Over Rebuilding:**
   - Follow the chosen open-source starters, libraries, MCP servers, and templates listed in `STATE.md`. Do not reinvent complex UI/3D/AI components from scratch when a library or template is specified.

5. **No Paid API Keys by Default:**
   - Do not assume paid API keys exist unless explicitly listed in `STATE.md`. Always respect the configured model/provider/fallback strategy.

6. **Clean Handoff (for Account Switching):**
   - When finishing a task — or stopping mid-task before switching ChatGPT Plus accounts — update **only** the `## Handoff` section at the bottom of `TASK.md` (max 5 concise bullets: what's done, what's left, exact command to verify).
   - Do not run destructive git commands (`reset --hard`, `push --force`).
