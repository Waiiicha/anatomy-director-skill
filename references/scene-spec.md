# Declarative `SceneSpec` Reference

A `SceneSpec` is a declarative JSON object consumed identically by:
- **Live Director** (`anatomy_tool.py direct` -> `POST /api/direct` -> WebSocket/SSE)
- **Headless Renderer** (`anatomy_tool.py render` -> `window.__ANATOMY_DIRECTOR__.applySpec(spec)`)
- **Reproducible Deep Links** (`http://127.0.0.1:4173/?director=<base64url-json>`)

---

## Full Example

```json
{
  "mode": "anatomy",
  "lang": "zh",
  "focus_ids": [
    "z_e01a17dc1047a0ba",
    "z_98cfd2e473952973",
    "z_252b39f05350ea70"
  ],
  "role_colors": {
    "primary": {
      "ids": ["z_e01a17dc1047a0ba"],
      "color": "#d9483b",
      "label": "Left Piriformis"
    },
    "synergist": ["z_98cfd2e473952973"],
    "stabilizer": [],
    "nerve": {
      "ids": ["z_252b39f05350ea70"],
      "color": "#eab308",
      "label": "Left Sciatic Nerve"
    },
    "bone_ref": []
  },
  "hide_ids": ["z_db4c9d48439b4b69"],
  "hide_systems": ["skin"],
  "show_systems": ["skeletal"],
  "context_mode": "skeleton_translucent",
  "camera": "posterior_left",
  "clipping": null,
  "caption": {
    "title": "Deep Left Hip Dissection: Piriformis & Sciatic Nerve",
    "subtitle": "Superficial gluteus maximus hidden; translucent skeletal landmarks"
  }
}
```

---

## Field Reference

| Field | Type | Default | Description |
|---|---|---|---|
| `mode` | `"anatomy" \| "motion"` | `"anatomy"` | `"anatomy"` uses the 2,900-structure static 3D atlas (always available). `"motion"` opens the 100-case Muscle Motion replay workspace (requires `--with-motion`). |
| `lang` | `"zh" \| "en" \| "ja"` | `"zh"` | UI and default legend language (`"zh"` maps to `"zh-CN"`). |
| `focus_ids` | `string[]` | `[]` | Exact BodyVista `catalog.json` IDs (`z_...`) resolved via `search-structure`. Structures are ensured loaded, highlighted, and auto-framed by combined 3D bounding box. |
| `role_colors` | `object` | `{}` | Assigns semantic colors & legend entries. Each key maps to either `string[]` (IDs using default role hex) or `{ ids: string[], color?: string, label?: string }`. |
| `hide_ids` | `string[]` | `[]` | Specific structure IDs to hide so deep structures are exposed (e.g., hide superficial gluteus maximus `z_db4c9d48439b4b69` to show piriformis and sciatic nerve). |
| `hide_systems` | `string[]` | `[]` | Body systems forced hidden (level `0`), e.g. `["skin"]`. |
| `show_systems` | `string[] \| Record<string, 0\|1\|2\|3>` | `[]` | Body systems to load and show. An array sets level `3`; an object sets explicit depth levels `0..3`. Valid system IDs include `skeletal`, `muscular`, `nervous`, `cardiovascular`, `respiratory`, `digestive`, `urinary`, `reproductive`, `lymphatic`, `endocrine`, `skin`, `joints`. |
| `context_mode` | `"skeleton_translucent" \| "translucent_others" \| "isolate" \| "full"` | `"skeleton_translucent"` if targets exist, else `"full"` | Controls non-target surrounding anatomy: translucent bones (`0.26` opacity), translucent surrounding structures (`0.14` opacity), strict isolation of targets only, or full opaque context. |
| `camera` | `string \| { preset?, azimuth?, elevation?, zoom? }` | `"front"` | Camera orientation and zoom around the framed target bounding box (see Camera Reference below). |
| `clipping` | `{ axis, position } \| null` | `null` | Cross-section clipping plane: `axis` in `"sagittal" \| "coronal" \| "transverse"` (or `"x" \| "y" \| "z"`), `position` in `-1.0 .. +1.0`. |
| `motion` | `{ case_id, phase?, playing?, observe_muscles?, display? } \| null` | `null` | Used only when `mode: "motion"` (requires `--with-motion`). |
| `caption` | `string \| { title?, subtitle?, legend? } \| null` | `null` | Frosted-glass bottom-left overlay card. Auto-generates legend items from `role_colors` if `legend` is omitted. |
| `clean_ui` | `boolean` | `false` | Defaults to `false` for interactive links (`?director=...`) and live `direct` sync (collapsing the sidebar natively while keeping BodyVista controls and the sidebar toggle accessible). Automatically forced `true` only during headless `render` snapshots so the 3D canvas fills 100% of the viewport. |

---

## Default Role Colors

| Role Key | Default Hex | Default Meaning |
|---|---|---|
| `primary` | `#d9483b` | Primary mover / target structure |
| `synergist` | `#e08a2e` | Synergist / secondary mover |
| `stabilizer` | `#2b8cbe` | Stabilizer / antagonist reference |
| `nerve` | `#eab308` | Nerve pathway (higher emissive visibility) |
| `bone_ref` | `#d8d0c0` | Bony landmark reference (`0.92` opacity) |

Custom role keys (e.g., `"ligament"`, `"artery"`) are supported when given an object with `{ ids, color, label }`.

---

## Camera Reference

### Named Presets

| Preset | Anatomical View Direction |
|---|---|
| `front` | Anterior (0 deg) |
| `back` | Posterior (180 deg) |
| `left` | Anatomical Left Lateral (+90 deg) |
| `right` | Anatomical Right Lateral (-90 deg) |
| `posterior_left` | Posterior-left 3/4 oblique (ideal for left hip/glute/back dissections) |
| `posterior_right` | Posterior-right 3/4 oblique |
| `anterior_left` | Anterior-left 3/4 oblique |
| `anterior_right` | Anterior-right 3/4 oblique |
| `top` | Superior (cranial) |
| `bottom` | Inferior (caudal) |
| `perspective` | Front-right elevated 3/4 |

### Custom Spherical Coordinates

```json
{
  "camera": {
    "azimuth": 145,
    "elevation": 18,
    "zoom": 1.25
  }
}
```

- `azimuth` (degrees): `0` = anterior (`front`), `+90` = anatomical left (`left`), `180` = posterior (`back`), `-90` = anatomical right (`right`).
- `elevation` (degrees): clamped to `-85 .. +85` (positive looks downward from above; negative looks upward from below).
- `zoom` (multiplier): `1.0` = default auto-fit bounding box; `> 1.0` zooms closer (e.g., `1.3` for tight joint/nerve close-up); `< 1.0` pulls wider for regional context (e.g., `0.8`).

---

## Motion Mode (`mode: "motion"`, Optional Pack)

Requires the optional 100-case offline muscle-motion pack (`python scripts/setup.py --with-motion`).

```json
{
  "mode": "motion",
  "lang": "en",
  "motion": {
    "case_id": "dumbbell_curl_2kg",
    "phase": 0.5,
    "playing": false,
    "observe_muscles": ["BIClong_r"],
    "display": "anatomy"
  },
  "camera": "anterior_right",
  "caption": {
    "title": "Dumbbell Biceps Curl (2 kg) — Mid-Range Peak Torque",
    "subtitle": "Phase 0.50 · MuJoCo anatomical surface replay"
  }
}
```

| Motion Field | Type | Description |
|---|---|---|
| `case_id` | `string` | Verified motion case ID from `anatomy_tool.py search-motion` (e.g., `dumbbell_curl_2kg`, `db_side_raise`). |
| `phase` | `number` (`0..1`) | Normalized movement phase (`0.0` start, `0.5` midpoint, `1.0` end). |
| `playing` | `boolean` | Keep paused (`false`) for deterministic snapshots; `true` for live browser playback. |
| `observe_muscles` | `string[]` | MuJoCo muscle unit names (e.g. `["BIClong_r"]` from `motion-forces`). |
| `display` | `"anatomy" \| "paths"` | `"anatomy"` renders full volumetric muscle surfaces; `"paths"` renders line-of-action paths. |

---

## Batch Multi-Angle Rendering (`--specs-file`)

Pass a JSON array to `anatomy_tool.py render --specs-file views.json --out-dir out/` to reuse a single headless browser session across multiple angles:

```json
[
  {
    "name": "01_posterior_left.png",
    "spec": { "mode": "anatomy", "focus_ids": ["z_e01a17dc1047a0ba"], "camera": "posterior_left" }
  },
  {
    "name": "02_lateral_left.png",
    "spec": { "mode": "anatomy", "focus_ids": ["z_e01a17dc1047a0ba"], "camera": "left" }
  }
]
```

---

## Browser Runtime API (`window.__ANATOMY_DIRECTOR__`)

Exposed on `window` by `src/director/index.js`:

- `await window.__ANATOMY_DIRECTOR__.applySpec(spec)` — Applies a `SceneSpec` deterministically and resolves with `getState()`.
- `window.__ANATOMY_DIRECTOR__.isReady()` — Returns `true` once required meshes or motion surfaces are loaded and painted.
- `window.__ANATOMY_DIRECTOR__.getState()` — Returns mode, readiness, loaded/visible structure counts, camera vectors, and motion state.
- `window.__ANATOMY_DIRECTOR__.reset()` — Clears material overrides, caption overlay, and `clean_ui` class.

---

## Visual & Troubleshooting Notes

- **Caption styling**: `#director-caption` uses a clean frosted-glass card without colored left or top accent bars.
- **Unresolved structure IDs**: Always resolve exact `z_...` IDs with `anatomy_tool.py search-structure` first; never invent IDs.
- **Side consistency**: Verify `side` (`left` / `right` / `midline`) on every returned ID so left-side muscles and nerves are not mixed with right-side structures.
- **Motion pack absent**: If `mode: "motion"` or `motion-forces` reports `motion_pack_not_installed`, stay in `"anatomy"` mode for static dissection or install the optional pack via `python scripts/setup.py --with-motion`.
