# Setup Guide (Humans & AI Agents)

This guide sets up a local, offline-ready **BodyVista + Anatomy Director** workspace without redistributing any upstream BodyVista code or 3D meshes inside this skill repository.

---

## 1. Prerequisites

| Tool | Required Version | Purpose |
|---|---|---|
| **Git** | Any modern version | Clone pinned upstream `FreedomIntelligence/BodyVista` and apply `patches/bodyvista-hooks.patch` |
| **Node.js & npm** | Node 20+ (22.12+ recommended) | Build BodyVista frontend bundle (`npm ci && npm run build`) |
| **Python 3** | Python 3.9+ | Run `setup.py`, `director_server.py`, `anatomy_tool.py`, and SQLite FTS5 index |
| **Chrome or Edge** *(optional)* | Any modern version | Used by Playwright in `.venv` for headless HD PNG rendering without downloading a 300 MB Chromium binary |

---

## 2. Automated Setup (Recommended)

### Default Mode — Static 3D Anatomy (~30–60 s, no 600 MB download)

Installs all **2,900 static 3D anatomical structures**, multilingual search index (`zh`/`en`/`ja` + fitness aliases), Live Director WebSocket/SSE bridge, and automatic `.venv` with `playwright`:

```bash
python scripts/setup.py
```

By default this installs into `$BODYVISTA_HOME` if set, otherwise `~/.bodyvista-agent`.

To choose a custom target directory:

```bash
# macOS / Linux
python scripts/setup.py --target "$HOME/.bodyvista-agent"
export BODYVISTA_HOME="$HOME/.bodyvista-agent"

# Windows PowerShell
python scripts/setup.py --target "$HOME\.bodyvista-agent"
$env:BODYVISTA_HOME = "$HOME\.bodyvista-agent"
```

### Optional Motion Mode — Add 100 Verified Muscle-Motion Cases (~600 MB)

Adds the offline MuJoCo muscle-force & joint-torque replay cache via upstream `tools/install-motion-lab.py --download` and `--check`:

```bash
python scripts/setup.py --with-motion
```

You can run `--with-motion` later at any time against an existing workspace; `setup.py` is idempotent.

### All `setup.py` Options

| Flag | Default | Description |
|---|---|---|
| `--target <dir>` | `$BODYVISTA_HOME` or `~/.bodyvista-agent` | Target BodyVista workspace directory |
| `--upstream-url <url>` | `https://github.com/FreedomIntelligence/BodyVista.git` | Upstream BodyVista git repository URL |
| `--upstream-ref <sha>` | `166c94b5f80bf371cba0295467427ed8c14edddf` | Verified pinned upstream commit SHA |
| `--with-motion` | `false` | Download & verify the optional 100-case offline muscle-motion pack (~600 MB) |
| `--skip-playwright` | `false` | Skip `.venv` + `playwright` install (headless PNG `render` disabled; search/serve/direct still work) |
| `--skip-build` | `false` | Skip `npm ci` and `npm run build` |
| `--force-overlay` | `false` | Overwrite overlay files in target even when unchanged |
| `--json` | `false` | Emit only the final JSON summary on stdout |

---

## 3. Verify Installation

```bash
# 1. Search a structure (exact ID + side)
python "$BODYVISTA_HOME/scripts/anatomy_tool.py" search-structure --query 梨状肌 --side left --json

# 2. Start the unified local server in the background
python "$BODYVISTA_HOME/scripts/anatomy_tool.py" serve --port 4173 --background

# 3. Render a headless 1280x800 PNG snapshot
python "$BODYVISTA_HOME/scripts/anatomy_tool.py" render \
  --spec '{"mode":"anatomy","focus_ids":["z_e01a17dc1047a0ba"],"camera":"posterior_left","clean_ui":true}' \
  --out tmp/verify.png
```

---

## 4. Manual / Agent Self-Healing Hook Guide

If you target a newer upstream BodyVista commit (`--upstream-ref <newer-sha>`) and `git apply --check patches/bodyvista-hooks.patch` reports a conflict, **humans and AI agents can re-wire the integration manually in under 2 minutes**.

The integration touches **only 2 upstream files** across **3 minimal hook points** (plus copying `overlay/`):

### Step A — Copy Overlay Files into `<BODYVISTA_HOME>`

Copy every file under `overlay/` into `<BODYVISTA_HOME>` preserving paths:
- `overlay/src/director/index.js` -> `<BODYVISTA_HOME>/src/director/index.js`
- `overlay/src/director/motion-bridge.js` -> `<BODYVISTA_HOME>/src/director/motion-bridge.js`
- `overlay/src/director/director.css` -> `<BODYVISTA_HOME>/src/director/director.css`
- `overlay/src/director/motion-clean.css` -> `<BODYVISTA_HOME>/src/director/motion-clean.css`
- `overlay/data/fitness_aliases.json` -> `<BODYVISTA_HOME>/data/fitness_aliases.json`
- `overlay/scripts/director_server.py` -> `<BODYVISTA_HOME>/scripts/director_server.py`
- `overlay/scripts/anatomy_tool.py` -> `<BODYVISTA_HOME>/scripts/anatomy_tool.py`

### Step B — Wire the 3 Hook Points

#### Hook 1: Imports & Director Handle in `src/main.js`

1. Add `setLanguage` to the existing `./i18n.js` import line.
2. Import `installDirector` from `./director/index.js`.
3. Declare `let director = null;` next to `let interaction = null;`.

```js
import {t, translateDOM, initLanguage, registerNames, getLanguage, setLanguage, partName, setText, formatDate} from './i18n.js';
import {installDirector} from './director/index.js';
// ...
let interaction = null;
let director = null;
```

#### Hook 2: Re-apply Director Materials in `applyVisibility()` (`src/main.js`)

Inside `function applyVisibility()`, right before `updateSection();`:

```js
  director?.reapplyMaterials();
  updateSection();motion?.captureMaterialBase();renderLabels();
```

This ensures BodyVista visibility recalculations do not wipe out Director semantic role colors or translucent skeleton opacity.

#### Hook 3: Capture Muscle Workspace & Install Director (`src/main.js` + `src/muscle-workspace.js`)

1. In **`src/muscle-workspace.js`**, at the very end of `export function setupMuscleWorkspace(...)` right after `applyLocation();`, return `{ applyLocation }`:

```js
  document.addEventListener('atlas:language', syncLanguage);
  applyLocation();
  return { applyLocation };
}
```

2. In **`src/main.js`**, assign the return value of `setupMuscleWorkspace(...)` and pass it into `installDirector(...)` right before `if(!document.body.hasAttribute('data-muscle-workspace'))resumeAtlas();`:

```js
const muscleWorkspace = setupMuscleWorkspace({
  // ...existing upstream options unchanged...
});
director = installDirector({
  THREE, scene, camera, controls, renderer, partMap, systems, entries,
  getState: () => state,
  setState: next => { state = next; },
  ensure, loadDetail, applyVisibility, updateSection, frameBox, boxFor, resize,
  teardownMotion, exitMicro, closeOverlays, closeDental, setTool,
  setLanguage, getLanguage, renderLabels, blankLayers, initialLayers,
  applyMuscleLocation: muscleWorkspace.applyLocation,
});
```

### Step C — Build & Index

```bash
npm ci
npm run build
python scripts/anatomy_tool.py build-index --json
```

---

## 5. Troubleshooting

- **Headless `render` reports `playwright_not_installed`**:
  Run `python scripts/setup.py --target <BODYVISTA_HOME>` (without `--skip-playwright`) to create `<BODYVISTA_HOME>/.venv` and install `playwright`. `anatomy_tool.py` automatically detects `<BODYVISTA_HOME>/.venv` even when invoked with a different system Python.
- **Headless `render` reports `browser_launch_failed`**:
  Install Google Chrome or Microsoft Edge, or download Playwright's bundled Chromium inside `.venv`:
  `"<BODYVISTA_HOME>/.venv/bin/python" -m playwright install chromium` (POSIX) or
  `"<BODYVISTA_HOME>\.venv\Scripts\python.exe" -m playwright install chromium` (Windows).
- **`motion-forces` reports `motion_pack_not_installed`**:
  The 100-case muscle-motion pack (~600 MB) is optional. Run `python scripts/setup.py --target <BODYVISTA_HOME> --with-motion` when you need quantitative MuJoCo muscle forces or `mode: "motion"` replay.
- **Port `4173` is already in use**:
  Pass `--port <other_port>` to `serve`, `direct`, and `render` (for example `--port 4179`).
