# Anatomy Director Skill

A standalone, MIT-licensed **Agent Skill** that gives AI coding and research agents programmatic control over a local, offline **3D Human Anatomy & Muscle-Motion Studio** powered by [FreedomIntelligence/BodyVista](https://github.com/FreedomIntelligence/BodyVista).

Instead of describing muscles, nerves, and joint mechanics in text alone, agents search exact anatomical structures across **2,900 3D models**, compose declarative `SceneSpec` JSON dissections, **sync live browser tabs in real time**, and **render clean 1280×800 PNG snapshots** locally.

---

## Architecture

This repository distributes **zero upstream BodyVista code, 3D meshes, textures, or release binaries**. Everything stays lightweight (~210 KB across 15 files) via a clean patch + overlay design:

```text
anatomy-director-skill/
├── SKILL.md                      # Standard Agent Skill workflow & triggers
├── SETUP.md                      # Automated + manual/self-healing setup guide
├── references/
│   └── scene-spec.md             # Complete declarative SceneSpec JSON contract
├── patches/
│   └── bodyvista-hooks.patch     # ~15-line minimal unified diff into BodyVista
├── overlay/
│   ├── src/director/             # Browser SceneSpec runtime, WebSocket/SSE bridge & clean UI CSS
│   ├── data/fitness_aliases.json # Bilingual (zh/en) fitness & rehab structure/lift aliases
│   └── scripts/
│       ├── director_server.py    # Unified local HTTP + RFC 6455 WebSocket + SSE server
│       └── anatomy_tool.py       # SQLite FTS5 search, Director CLI, & Playwright renderer
└── scripts/
    └── setup.py                  # Cross-platform idempotent installer (auto .venv + staged motion)
```

### How It Works

1. **Minimal Upstream Patch (`patches/bodyvista-hooks.patch`)**: Wires only 3 hook points into `FreedomIntelligence/BodyVista` pinned to verified commit `166c94b5f80bf371cba0295467427ed8c14edddf` (`src/main.js`, `src/muscle-workspace.js`, `.gitignore`). If a future BodyVista release shifts lines, `SETUP.md` includes a self-healing guide so any agent can re-wire the 3 hooks manually.
2. **Staged Offline Installation**:
   - **Default Static Mode (`python scripts/setup.py`)**: Clones pinned BodyVista, applies patch, syncs `overlay/`, creates `<target>/.venv` with `playwright`, builds `dist/` via Vite, and builds the SQLite FTS5 index for all **2,900 anatomical structures** (~30–60 s, no 600 MB download).
   - **Optional Motion Mode (`--with-motion`)**: Additionally runs upstream `tools/install-motion-lab.py --download` & `--check` to install the **100 verified MuJoCo muscle-motion cases** (~600 MB) for quantitative force/torque queries and dynamic replay.
3. **Graceful Degradation**: Uses local Chrome or Microsoft Edge via `<target>/.venv` Playwright (avoiding a 300 MB browser download). If Playwright or a browser is absent, `search-structure`, `search-motion`, `serve`, `direct`, and reproducible `?director=...` links continue working cleanly while `render` returns a structured JSON hint.

---

## Quick Start

### 1. Install Into Local Workspace (Default Static Mode)

```bash
python scripts/setup.py
```

This sets up `~/.bodyvista-agent` (or `$BODYVISTA_HOME`, or `--target <dir>`). To include the optional 100-case muscle-motion pack (~600 MB):

```bash
python scripts/setup.py --with-motion
```

### 2. Start the Local Director Server

```bash
python ~/.bodyvista-agent/scripts/anatomy_tool.py serve --port 4173 --background
```

Open `http://127.0.0.1:4173/` in your browser to keep a live interactive 3D viewport synced with your agent.

### 3. Search, Direct & Render

```bash
# Resolve exact structure IDs (Chinese, English, Japanese, and fitness aliases)
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "梨状肌" --side left --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "gluteus medius" --side left --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "sciatic nerve" --side left --json

# Push a live dissection to open browser tabs
python ~/.bodyvista-agent/scripts/anatomy_tool.py direct \
  --spec '{"mode":"anatomy","focus_ids":["z_e01a17dc1047a0ba","z_252b39f05350ea70"],"role_colors":{"primary":{"ids":["z_e01a17dc1047a0ba"],"label":"Left Piriformis"},"nerve":{"ids":["z_252b39f05350ea70"],"label":"Left Sciatic Nerve"}},"hide_ids":["z_db4c9d48439b4b69"],"hide_systems":["skin"],"context_mode":"skeleton_translucent","camera":"posterior_left","caption":{"title":"Deep Left Hip: Piriformis & Sciatic Nerve"}}'

# Render a clean 1280x800 PNG snapshot
python ~/.bodyvista-agent/scripts/anatomy_tool.py render \
  --spec '{"mode":"anatomy","focus_ids":["z_e01a17dc1047a0ba","z_252b39f05350ea70"],"role_colors":{"primary":{"ids":["z_e01a17dc1047a0ba"],"label":"Left Piriformis"},"nerve":{"ids":["z_252b39f05350ea70"],"label":"Left Sciatic Nerve"}},"hide_ids":["z_db4c9d48439b4b69"],"hide_systems":["skin"],"context_mode":"skeleton_translucent","camera":"posterior_left","caption":{"title":"Deep Left Hip: Piriformis & Sciatic Nerve"}}' \
  --out tmp/piriformis_sciatic.png
```

With `--with-motion` installed, also query quantitative MuJoCo muscle forces and joint torques:

```bash
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-motion --query "dumbbell curl" --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py motion-forces --case dumbbell_curl_2kg --top 10 --json
```

---

## Platform & Agent Compatibility

- **Operating Systems**: Windows, macOS, and Linux (Python 3.9+, Node.js 20+, Git).
- **Agent Harnesses**: Pure standard Agent Skill (`SKILL.md` + `SETUP.md` + `references/scene-spec.md` + CLI) — no MCP server required. Compatible with Claude Code, Codex, Cursor, Antigravity, Orca, OpenClaw, and any agent supporting skill directories.

---

## License & Third-Party Attribution

- **This repository**: [MIT License](LICENSE).
- **Upstream BodyVista**: [FreedomIntelligence/BodyVista](https://github.com/FreedomIntelligence/BodyVista) (MIT License), fetched directly by the user during setup.
- **3D Anatomical Datasets**: Z-Anatomy (CC BY-SA 4.0, Lluís Vinent & contributors), BodyParts3D / DBCLS, Dental Scope, OpenStax Anatomy and Physiology 2e, and MS-Human-700 motion assets — see [LICENSE](LICENSE) and upstream `catalog.json` for per-structure provenance.
- **Educational & research use only** — not intended for clinical diagnosis or medical treatment decisions.
