---
name: anatomy-director-skill
description: >
  Direct and render interactive 3D human anatomy dissections (2,900 structures across 12 body
  systems) and optional biomechanics muscle-motion replays locally using BodyVista. Use whenever
  explaining anatomical relationships, musculoskeletal attachments, nerve entrapments, deep vs.
  superficial muscle layers, exercise biomechanics, joint mechanics, or when the user asks to
  visualize, highlight, hide, dissect, or inspect specific muscles, bones, joints, ligaments, or
  nerves in 3D.
---

# Anatomy Director Skill

Control a local offline **BodyVista** 3D human anatomy engine via declarative `SceneSpec` JSON to deliver **synchronized live browser views** and **clean HD PNG dissections**.

## Workspace Resolution

The CLI (`anatomy_tool.py`) resolves the BodyVista workspace in this order:
1. `--home <path>` flag
2. `BODYVISTA_HOME` environment variable
3. Parent directory of `anatomy_tool.py` (when invoked from `<BODYVISTA_HOME>/scripts/anatomy_tool.py`)
4. Default fallback: `~/.bodyvista-agent`

Let `TOOL="$BODYVISTA_HOME/scripts/anatomy_tool.py"` (or invoke this skill's `overlay/scripts/anatomy_tool.py --home <dir>`).

---

## Standard Workflow

### 1. Check Workspace Availability

Check whether `$BODYVISTA_HOME` (default `~/.bodyvista-agent`) contains `catalog.json` and `dist/index.html`.

- If missing or not built, read [SETUP.md](SETUP.md) and run the idempotent installer:
  ```bash
  python scripts/setup.py
  ```
- Only pass `--with-motion` (~600 MB) when the user needs quantitative MuJoCo muscle forces (`motion-forces`) or `mode: "motion"` replay. Static 3D anatomy (2,900 structures) works out of the box without it.

### 2. Ensure Local Server Is Running

```bash
python "$TOOL" serve --port 4173 --background
```

This is idempotent (`already_running` if active) and serves static 3D assets, `/api/health`, `/api/direct`, WebSocket `/ws`, and SSE `/api/events` on `http://127.0.0.1:4173`.

### 3. Resolve Exact Structure or Motion IDs

**Never guess `catalog.json` IDs.** Always look up exact `z_...` IDs (and verify `left` / `right` / `midline` side) first:

```bash
# Search structures (Chinese, English, Japanese, and fitness aliases)
python "$TOOL" search-structure --query "梨状肌" --side left --json
python "$TOOL" search-structure --query "gluteus medius" --side left --json
python "$TOOL" search-structure --query "sciatic nerve" --side left --json
```

When the optional motion pack (`--with-motion`) is installed and biomechanics dynamics are relevant:

```bash
python "$TOOL" search-motion --query "dumbbell curl" --limit 10 --json
python "$TOOL" motion-forces --case dumbbell_curl_2kg --top 10 --json
```

If `motion-forces` returns `"error": "motion_pack_not_installed"`, explain that the motion pack is optional and continue with static 3D anatomy dissection (`mode: "anatomy"`), or offer to install `--with-motion`.

### 4. Build a Declarative `SceneSpec`

Consult [references/scene-spec.md](references/scene-spec.md) for the complete schema, role color defaults, camera presets/angles, clipping planes, and motion options.

Best practices for clear dissections:
- Hide occluding superficial layers (`hide_ids`, e.g., hide gluteus maximus when showing piriformis and sciatic nerve) and `hide_systems: ["skin"]`.
- Use `context_mode: "skeleton_translucent"` so bony landmarks stay visible without obscuring target muscles or nerves.
- Assign semantic `role_colors` (`primary`, `synergist`, `stabilizer`, `nerve`, `bone_ref`) with clear labels matching the user's language (`lang: "zh" | "en" | "ja"`).
- Pick an unobstructed camera angle (`posterior_left`, `anterior_right`, or explicit `{ azimuth, elevation, zoom }`).

### 5. Push Live Update + Render HD PNG

Push to any open browser tab on `http://127.0.0.1:4173`:

```bash
python "$TOOL" direct --spec-file scene.json
```

Render a crisp `1280x800` headless PNG snapshot (automatically discovers `<BODYVISTA_HOME>/.venv` Playwright):

```bash
python "$TOOL" render --spec-file scene.json --out tmp/dissection.png --width 1280 --height 800
```

For multi-angle explanations, batch all angles in one browser session with `--specs-file views.json --out-dir tmp/views/`.

**Graceful fallback**: If `render` returns `"ok": false` (`playwright_not_installed` or `browser_launch_failed`), still deliver the reproducible `url` from `direct`/`render` output and note the install hint from [SETUP.md](SETUP.md).

### 6. Deliver Dual Output

Always present both:
1. **Visual snapshot**: The rendered HD PNG file path (verify the image visually when your environment supports image inspection).
2. **Interactive 3D view**: The reproducible `http://127.0.0.1:4173/?director=...` deep link (plus note that any open browser tab on `http://127.0.0.1:4173` has already synced live via `direct`).

*Optional Orca note*: When running inside an Orca chat environment that supports inline visuals, you may embed the rendered PNG inside a clean `::orca-visual` HTML card (keep cards minimal and clean — never add colored left or top accent bars).

---

## Safety & Attribution

- All 3D anatomical views and muscle-force estimates are for **educational, biomechanics, and coaching illustration only** — never for clinical diagnosis or medical treatment decisions.
- Never fabricate structure IDs, anatomical attachments, or numerical muscle forces; cite only values returned by `anatomy_tool.py`.
