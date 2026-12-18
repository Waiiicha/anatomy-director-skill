**English** | [简体中文](README.zh-CN.md)

# Anatomy Director Skill

A standalone, MIT-licensed **Agent Skill** that gives AI coding and research agents programmatic control over a local, offline **3D Human Anatomy & Muscle-Motion Studio** powered by [FreedomIntelligence/BodyVista](https://github.com/FreedomIntelligence/BodyVista).

Instead of describing muscles, nerves, and joint mechanics in text alone, agents search exact anatomical structures across **2,900 3D models**, compose declarative `SceneSpec` JSON dissections, **sync live browser tabs in real time**, and **render clean 1280×800 PNG snapshots** locally.

---

## Installation

Setup has **two distinct layers**:

1. **Skill files** (this repository: [SKILL.md](SKILL.md), [SETUP.md](SETUP.md), [references/scene-spec.md](references/scene-spec.md), `patches/`, `overlay/`, `scripts/setup.py`) — placed in your AI agent's skills directory so the agent knows how to search structures, compose `SceneSpec` JSON, and drive the viewport.
2. **Local BodyVista engine** (initialized once via `python scripts/setup.py` into `~/.bodyvista-agent` or `$BODYVISTA_HOME`) — clones pinned upstream `FreedomIntelligence/BodyVista`, applies the minimal 3-hook patch, syncs `overlay/`, creates `<target>/.venv` with Playwright, builds the frontend bundle, and builds the local SQLite FTS5 index.

### Installation Tiers

| Tier | Command | Footprint & Time | Included Capabilities |
|---|---|---|---|
| **Default Static Mode** | `python scripts/setup.py` | ~30–60 s (no 600 MB download) | All **2,900 static 3D anatomical structures** across 12 body systems, `zh`/`en`/`ja` + fitness alias search, live browser WebSocket/SSE sync, and headless 1280×800 PNG rendering |
| **Optional Motion Mode** | `python scripts/setup.py --with-motion` | +~600 MB optional download | Everything above **plus** the **100 verified MuJoCo muscle-motion & force calculation cases** (`search-motion`, `motion-forces`, and dynamic `mode: "motion"` replay). Idempotent — can be added later at any time. |

**Prerequisites**: Git, Node.js 20+ (22.12+ recommended), Python 3.9+, and local Chrome or Edge *(optional, used for headless PNG rendering without downloading Chromium)*. See [SETUP.md](SETUP.md) for full options and troubleshooting.

---

### Option 1 (Recommended): Copy-Paste Prompt for Your AI Agent

Paste the prompt below directly into **Claude Code, Codex, Cursor, Antigravity, or Orca**:

```text
Please install the Anatomy Director Skill from https://github.com/Waiiicha/anatomy-director-skill into my agent skills directory.
Then follow SETUP.md in that skill directory to initialize the local BodyVista engine by running `python scripts/setup.py` (use the default static mode for now; note that `--with-motion` can be added later if I need the ~600 MB 100-case muscle-motion & force pack).
After setup finishes, start the local director server on port 4173, and run an end-to-end verification test: render a clean 3D dissection of the left piriformis, left gluteus medius, and left sciatic nerve (hiding occluding superficial gluteus maximus and skin, with translucent skeleton context), and return both the rendered PNG path and the live http://127.0.0.1:4173/ URL.
```

---

### Adding the Optional 100-Case Muscle-Motion Pack Later

> [!TIP]
> Already installed **Default Static Mode** and want to unlock the **100 verified MuJoCo muscle-motion & force calculation cases** (~600 MB) later? You can append the motion pack at any time without re-cloning BodyVista or rebuilding the frontend.

#### Copy-Paste Prompt for Your AI Agent

Paste the prompt below directly into **Claude Code, Codex, Cursor, Antigravity, or Orca**:

```text
Please add the optional 100-case MuJoCo muscle-motion & force calculation pack (~600 MB) to my existing local BodyVista workspace for the Anatomy Director Skill.
Run `python <skill-dir>/scripts/setup.py --with-motion --skip-build` against my existing local BodyVista workspace (preserving the existing static 3D anatomy setup, skipping re-cloning, and skipping the frontend rebuild; pass `--target <dir>` if my workspace is installed to a custom path outside `~/.bodyvista-agent` / `$BODYVISTA_HOME`).
After installation finishes, verify `dumbbell_curl_2kg` muscle forces via `anatomy_tool.py motion-forces --case dumbbell_curl_2kg --top 10 --json`, and render a test `mode: "motion"` 3D snapshot of `dumbbell_curl_2kg` at `phase: 0.5`. Return the top muscle force summary, the rendered PNG path, and the live http://127.0.0.1:4173/ URL.
```

#### One-Line Manual CLI Command

```bash
python <skill-dir>/scripts/setup.py --with-motion --skip-build
```

- **Idempotent & skips rebuild**: Reuses your existing local BodyVista checkout and compiled `dist/` bundle — it skips re-cloning and skips `npm ci` / `npm run build`, downloading and verifying only the 100-case motion pack (~600 MB) and refreshing the local index.
- **Custom workspace path**: If you installed BodyVista to a custom directory (and `BODYVISTA_HOME` is not set in your shell), add `--target <dir>` (for example, `python <skill-dir>/scripts/setup.py --target "$HOME/.bodyvista-agent" --with-motion --skip-build`).

---

### Option 2: Install via `npx skills` CLI

1. Install the skill files into your agent harness:

   ```bash
   npx skills add Waiiicha/anatomy-director-skill
   ```

2. Initialize the local BodyVista engine (replace `<skill-dir>` with the installed path, typically `~/.agents/skills/anatomy-director-skill` or `~/.claude/skills/anatomy-director-skill`):

   ```bash
   # Default static mode (~30-60 s, 2,900 3D structures)
   python <skill-dir>/scripts/setup.py

   # Optional: also install the ~600 MB 100-case muscle-motion & force pack
   python <skill-dir>/scripts/setup.py --with-motion
   ```

3. Start the local director server (optional — agents will also auto-start it on demand):

   ```bash
   python ~/.bodyvista-agent/scripts/anatomy_tool.py serve --port 4173 --background
   ```

---

### Option 3: Manual `git clone` Installation

#### 1. Clone the skill files into your agent's skills directory

| Agent / Harness | Target Skill Directory |
|---|---|
| **Claude Code** | `~/.claude/skills/anatomy-director-skill` |
| **Universal / Antigravity / Cursor / `npx skills`** | `~/.agents/skills/anatomy-director-skill` |
| **Codex** | `~/.codex/skills/anatomy-director-skill` |
| **Orca Bot / Workspace** | `<bot-or-workspace>/skills/anatomy-director-skill` |

Example (adjust the destination directory for your harness):

```bash
git clone https://github.com/Waiiicha/anatomy-director-skill.git ~/.agents/skills/anatomy-director-skill
cd ~/.agents/skills/anatomy-director-skill
```

#### 2. Initialize the local BodyVista engine

```bash
# Default static mode (~30-60 s, installs into ~/.bodyvista-agent or $BODYVISTA_HOME)
python scripts/setup.py

# Optional: include the ~600 MB 100-case muscle-motion & force calculation pack
python scripts/setup.py --with-motion
```

To customize the BodyVista engine location using `--target` / `BODYVISTA_HOME`:

```bash
# macOS / Linux
export BODYVISTA_HOME="$HOME/.bodyvista-agent"
python scripts/setup.py --target "$BODYVISTA_HOME"

# Windows PowerShell
$env:BODYVISTA_HOME = "$HOME\.bodyvista-agent"
python scripts/setup.py --target "$env:BODYVISTA_HOME"
```

#### 3. Start the local director server

```bash
python ~/.bodyvista-agent/scripts/anatomy_tool.py serve --port 4173 --background
```

Open `http://127.0.0.1:4173/` in your browser to keep an interactive 3D viewport synced live with your agent.

#### 4. Verify with natural-language prompts

Try asking your agent:

- *"Show a 3D dissection of the left piriformis, gluteus medius, and sciatic nerve from a posterior-left view, hiding gluteus maximus."*
- *"Visualize the right rotator cuff muscles (supraspinatus, infraspinatus, teres minor, subscapularis) over a translucent scapula and humerus."*
- *(With `--with-motion`)* *"Compare the top active muscles and peak forces in a 2 kg dumbbell curl and render the biomechanics view."*

---

## Direct CLI Usage

Once the local BodyVista engine is initialized, agents (or humans) can invoke `anatomy_tool.py` directly:

```bash
# Resolve exact structure IDs (Chinese, English, Japanese, and fitness aliases)
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "梨状肌" --side left --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "gluteus medius" --side left --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "sciatic nerve" --side left --json

# Push a live dissection to open browser tabs on http://127.0.0.1:4173/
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

## Architecture

This repository distributes **zero upstream BodyVista code, 3D meshes, textures, or release binaries**. Everything stays lightweight (<250 KB) via a clean patch + overlay design:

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

1. **Minimal Upstream Patch ([patches/bodyvista-hooks.patch](patches/bodyvista-hooks.patch))**: Wires only 3 hook points into `FreedomIntelligence/BodyVista` pinned to verified commit `166c94b5f80bf371cba0295467427ed8c14edddf` (`src/main.js`, `src/muscle-workspace.js`, `.gitignore`). If a future BodyVista release shifts lines, [SETUP.md](SETUP.md) includes a self-healing guide so any agent can re-wire the 3 hooks manually.
2. **Staged Offline Installation ([scripts/setup.py](scripts/setup.py))**:
   - **Default Static Mode (`python scripts/setup.py`)**: Clones pinned BodyVista, applies patch, syncs `overlay/`, creates `<target>/.venv` with `playwright`, builds `dist/` via Vite, and builds the SQLite FTS5 index for all **2,900 anatomical structures** (~30–60 s, no 600 MB download).
   - **Optional Motion Mode (`--with-motion`)**: Additionally runs upstream `tools/install-motion-lab.py --download` & `--check` to install the **100 verified MuJoCo muscle-motion cases** (~600 MB) for quantitative force/torque queries and dynamic replay.
3. **Graceful Degradation**: Uses local Chrome or Microsoft Edge via `<target>/.venv` Playwright (avoiding a 300 MB browser download). If Playwright or a browser is absent, `search-structure`, `search-motion`, `serve`, `direct`, and reproducible `?director=...` links continue working cleanly while `render` returns a structured JSON hint.

---

## Platform & Agent Compatibility

- **Operating Systems**: Windows, macOS, and Linux (Python 3.9+, Node.js 20+, Git).
- **Agent Harnesses**: Pure standard Agent Skill ([SKILL.md](SKILL.md) + [SETUP.md](SETUP.md) + [references/scene-spec.md](references/scene-spec.md) + CLI) — no MCP server required. Compatible with Claude Code, Codex, Cursor, Antigravity, Orca, OpenClaw, and any agent supporting skill directories.

---

## License & Third-Party Attribution

- **This repository**: [MIT License](LICENSE).
- **Upstream BodyVista**: [FreedomIntelligence/BodyVista](https://github.com/FreedomIntelligence/BodyVista) (MIT License), fetched directly by the user during setup.
- **3D Anatomical Datasets**: Z-Anatomy (CC BY-SA 4.0, Lluís Vinent & contributors), BodyParts3D / DBCLS, Dental Scope, OpenStax Anatomy and Physiology 2e, and MS-Human-700 motion assets — see [LICENSE](LICENSE) and upstream `catalog.json` for per-structure provenance.
- **Educational & research use only** — not intended for clinical diagnosis or medical treatment decisions.
