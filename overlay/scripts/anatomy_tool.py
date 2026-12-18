#!/usr/bin/env python3
"""BodyVista local 3D anatomy & muscle-motion index, Director bridge CLI, and headless renderer."""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Ensure UTF-8 stdout/stderr on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

DEFAULT_PORT = 4173

CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff]")
LATIN_TOKEN_RE = re.compile(r"[a-z0-9_]+")
NON_CORE_RE = re.compile(
    r"(?:bursa|fascia|septum|sheath|tendon sheath|retinaculum|囊|筋膜|间隔|腱鞘)",
    re.IGNORECASE,
)

COORDINATE_LABELS_ZH: dict[str, str] = {
    "pelvis_tx": "骨盆前后",
    "pelvis_ty": "骨盆高度",
    "pelvis_tz": "骨盆左右",
    "pelvis_tilt": "骨盆前倾",
    "pelvis_list": "骨盆侧倾",
    "pelvis_rotation": "骨盆转向",
    "hip_flexion": "髋屈伸",
    "hip_adduction": "髋内收",
    "hip_rotation": "髋旋转",
    "knee_angle": "膝屈曲",
    "knee_rotation": "膝内外旋",
    "ankle_angle": "踝屈伸",
    "lumbar_extension": "躯干伸展",
    "lumbar_bending": "躯干侧屈",
    "lumbar_rotation": "躯干旋转",
    "arm_flex": "肩屈伸",
    "arm_add": "肩内收",
    "arm_rot": "肩旋转",
    "elbow_flex": "肘屈曲",
    "elbow_flexion": "肘屈曲",
    "pro_sup": "前臂旋转",
    "wrist_flex": "腕屈伸",
    "wrist_dev": "腕偏转",
    "shoulder_elv": "肩抬举",
    "elv_angle": "肩抬举方向",
    "shoulder_rot": "肩旋转",
    "subtalar_angle": "距下关节",
    "mtp_angle": "跖趾屈伸",
}


class GracefulCLIError(RuntimeError):
    """Structured non-traceback CLI error serialized cleanly as JSON."""

    def __init__(self, payload: dict[str, Any], exit_code: int = 2) -> None:
        super().__init__(payload.get("message") or payload.get("error") or "CLI error")
        self.payload = payload
        self.exit_code = exit_code


def resolve_home(cli_home: str | None = None) -> Path:
    """Resolve BodyVista workspace root: --home -> BODYVISTA_HOME -> script parent (if catalog.json) -> ~/.bodyvista-agent."""
    if cli_home:
        return Path(cli_home).expanduser().resolve()
    env_home = os.environ.get("BODYVISTA_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    script_parent = Path(__file__).resolve().parents[1]
    if (script_parent / "catalog.json").is_file():
        return script_parent
    return (Path.home() / ".bodyvista-agent").resolve()


@dataclass(frozen=True)
class HomePaths:
    home: Path
    index_db: Path
    catalog_path: Path
    anatomy_locale_path: Path
    showcase_lock_path: Path
    motion_cache_dir: Path
    motion_catalog_path: Path
    motion_locale_data_path: Path
    atlas_muscles_path: Path
    model_data_path: Path
    aliases_path: Path
    director_server_path: Path
    venv_dir: Path

    @classmethod
    def from_home(cls, home: Path) -> "HomePaths":
        home = home.resolve()
        script_dir = Path(__file__).resolve().parent
        script_parent = script_dir.parent
        motion_cache = home / "experiments" / "body-lab" / "motion-cache"

        aliases_candidate = home / "data" / "fitness_aliases.json"
        if not aliases_candidate.is_file():
            fallback_aliases = script_parent / "data" / "fitness_aliases.json"
            if fallback_aliases.is_file():
                aliases_candidate = fallback_aliases

        server_candidate = home / "scripts" / "director_server.py"
        if not server_candidate.is_file():
            fallback_server = script_dir / "director_server.py"
            if fallback_server.is_file():
                server_candidate = fallback_server

        return cls(
            home=home,
            index_db=home / "scripts" / ".anatomy_index.db",
            catalog_path=home / "catalog.json",
            anatomy_locale_path=home / "src" / "locales" / "anatomy.json",
            showcase_lock_path=home / "tools" / "pages-assets" / "showcase-v1.3.0.json",
            motion_cache_dir=motion_cache,
            motion_catalog_path=motion_cache / "catalog.json",
            motion_locale_data_path=home / "experiments" / "body-lab" / "motion-locale-data.js",
            atlas_muscles_path=home / "experiments" / "body-lab" / "atlas-muscles.json",
            model_data_path=home / "experiments" / "body-lab" / "fullbody-model-data.json",
            aliases_path=aliases_candidate,
            director_server_path=server_candidate,
            venv_dir=home / ".venv",
        )


def cjk_ngrams(text: str) -> str:
    """Produce space-separated unigrams, bigrams, and Latin tokens for FTS5 matching."""
    if not text:
        return ""
    low = text.lower()
    tokens: list[str] = []
    tokens.extend(LATIN_TOKEN_RE.findall(low))
    for run in re.findall(r"[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff]+", low):
        tokens.append(run)
        for ch in run:
            tokens.append(ch)
        for i in range(len(run) - 1):
            tokens.append(run[i : i + 2])
    seen: set[str] = set()
    out: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return " ".join(out)


def infer_side(name_zh: str, name_en: str) -> str:
    low_en = (name_en or "").lower()
    if name_zh.startswith("左侧") or re.search(r"\bleft\b", low_en):
        return "left"
    if name_zh.startswith("右侧") or re.search(r"\bright\b", low_en):
        return "right"
    return "midline"


def parse_motion_locale_js(path: Path) -> dict[str, tuple[str, str]]:
    """Parse `export const dataStrings = { "zh": ["en", "ja"], ... };` safely without JS eval."""
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    result: dict[str, tuple[str, str]] = {}
    pattern = re.compile(
        r'^\s*"((?:[^"\\]|\\.)+)"\s*:\s*\[\s*"((?:[^"\\]|\\.)*)"\s*,\s*"((?:[^"\\]|\\.)*)"\s*\]',
        re.MULTILINE,
    )
    for m in pattern.finditer(text):
        try:
            zh = json.loads(f'"{m.group(1)}"')
            en = json.loads(f'"{m.group(2)}"')
            ja = json.loads(f'"{m.group(3)}"')
            result[zh] = (en, ja)
        except Exception:
            continue
    return result


def coord_label_zh(name: str) -> str:
    m = re.match(r"^(.*?)_(FE|LB|AR)$", name)
    if m:
        axis_map = {"FE": "屈伸", "LB": "侧屈", "AR": "旋转"}
        seg = m.group(1).replace("T1_head_neck", "头颈").replace("Abs", "腹部").replace("_", "–")
        return f"{seg} · {axis_map[m.group(2)]}"
    m = re.match(r"^(.*)_([rl])$", name)
    if m:
        side = "右" if m.group(2) == "r" else "左"
        return f"{side}{COORDINATE_LABELS_ZH.get(m.group(1), m.group(1))}"
    return COORDINATE_LABELS_ZH.get(name, name)


def build_unit_lookup(paths: HomePaths) -> dict[str, dict[str, Any]]:
    """Map MuJoCo muscle unit names to human-readable Chinese/English labels & catalog IDs."""
    lookup: dict[str, dict[str, Any]] = {}
    if paths.model_data_path.is_file():
        model = json.loads(paths.model_data_path.read_text(encoding="utf-8"))
        for m in model.get("muscles", []):
            name = m.get("name")
            if name:
                lookup[name] = {
                    "name": name,
                    "region": m.get("region", ""),
                    "max_isometric_force_n": m.get("maxIsometricForce"),
                    "label_zh": "",
                    "catalog_ids": [],
                }
    if paths.atlas_muscles_path.is_file():
        atlas = json.loads(paths.atlas_muscles_path.read_text(encoding="utf-8"))
        for part in atlas.get("parts", []):
            pid = part.get("id", "")
            label = part.get("label", "")
            for unit in part.get("units", []) or []:
                entry = lookup.setdefault(
                    unit,
                    {
                        "name": unit,
                        "region": "",
                        "max_isometric_force_n": None,
                        "label_zh": "",
                        "catalog_ids": [],
                    },
                )
                if label and not entry["label_zh"]:
                    entry["label_zh"] = label
                if pid and pid not in entry["catalog_ids"]:
                    entry["catalog_ids"].append(pid)
    return lookup


def build_index(paths: HomePaths) -> dict[str, Any]:
    """Build SQLite FTS5 index from catalog.json, optional offline motion catalog, and fitness_aliases.json."""
    if not paths.catalog_path.is_file():
        raise GracefulCLIError(
            {
                "ok": False,
                "error": "workspace_not_initialized",
                "home": str(paths.home),
                "message": (
                    f"BodyVista catalog.json was not found at {paths.catalog_path}. "
                    "Run `python scripts/setup.py` first or pass `--home <bodyvista_dir>`."
                ),
            }
        )

    catalog = json.loads(paths.catalog_path.read_text(encoding="utf-8"))
    anatomy_locale = (
        json.loads(paths.anatomy_locale_path.read_text(encoding="utf-8"))
        if paths.anatomy_locale_path.is_file()
        else {}
    )
    aliases_data = (
        json.loads(paths.aliases_path.read_text(encoding="utf-8"))
        if paths.aliases_path.is_file()
        else {"structures": {}, "lifts": {}}
    )
    motion_locale = parse_motion_locale_js(paths.motion_locale_data_path)

    parts_by_id = {p["id"]: p for p in catalog.get("parts", [])}
    systems_by_id = {s["id"]: s.get("name", s["id"]) for s in catalog.get("systems", [])}

    struct_aliases_by_part: dict[str, list[str]] = {}
    alias_keys_by_part: dict[str, list[str]] = {}
    alias_rows: list[tuple[str, str, str, str, str, str]] = []

    missing_struct_ids: list[str] = []
    for key, info in aliases_data.get("structures", {}).items():
        all_ids: list[str] = []
        for side_field in ("left", "right", "midline"):
            for pid in info.get(side_field, []):
                if pid not in parts_by_id:
                    missing_struct_ids.append(f"{key}:{pid}")
                all_ids.append(pid)
        terms = list(dict.fromkeys([info.get("label_zh", ""), info.get("label_en", ""), *info.get("aliases", [])]))
        terms = [t for t in terms if t]
        for pid in all_ids:
            struct_aliases_by_part.setdefault(pid, []).extend(terms)
            alias_keys_by_part.setdefault(pid, []).append(key)
        alias_rows.append(
            (
                key,
                "structure",
                info.get("label_zh", ""),
                info.get("label_en", ""),
                json.dumps(terms, ensure_ascii=False),
                json.dumps(
                    {
                        "category": info.get("category", ""),
                        "left": info.get("left", []),
                        "right": info.get("right", []),
                        "midline": info.get("midline", []),
                    },
                    ensure_ascii=False,
                ),
            )
        )

    if missing_struct_ids:
        raise ValueError(f"Invalid structure IDs in {paths.aliases_path}: {missing_struct_ids}")

    # Optional offline motion catalog (--with-motion)
    motions: list[dict[str, Any]] = []
    motion_pack_installed = False
    showcase_meta: dict[str, Any] = {}
    if paths.showcase_lock_path.is_file():
        showcase_meta = json.loads(paths.showcase_lock_path.read_text(encoding="utf-8"))
    if paths.motion_catalog_path.is_file():
        motion_cat = json.loads(paths.motion_catalog_path.read_text(encoding="utf-8"))
        motions = motion_cat.get("motions", [])
        motion_pack_installed = len(motions) > 0

    motions_by_id = {m["id"]: m for m in motions}
    lift_aliases_by_motion: dict[str, list[str]] = {}
    missing_motion_ids: list[str] = []
    for key, info in aliases_data.get("lifts", {}).items():
        terms = list(dict.fromkeys([info.get("label_zh", ""), info.get("label_en", ""), *info.get("aliases", [])]))
        terms = [t for t in terms if t]
        for cid in info.get("motion_case_ids", []):
            if motion_pack_installed:
                if cid not in motions_by_id:
                    missing_motion_ids.append(f"{key}:{cid}")
                else:
                    lift_aliases_by_motion.setdefault(cid, []).extend(terms)
        # Attach lift terms to primary structures even when offline motion pack is not installed
        for skey in info.get("primary", []):
            sinfo = aliases_data.get("structures", {}).get(skey, {})
            for side_field in ("left", "right", "midline"):
                for pid in sinfo.get(side_field, []):
                    struct_aliases_by_part.setdefault(pid, []).extend(terms)
        alias_rows.append(
            (
                key,
                "lift",
                info.get("label_zh", ""),
                info.get("label_en", ""),
                json.dumps(terms, ensure_ascii=False),
                json.dumps(
                    {
                        "primary": info.get("primary", []),
                        "synergist": info.get("synergist", []),
                        "stabilizer": info.get("stabilizer", []),
                        "bone_ref": info.get("bone_ref", []),
                        "motion_case_ids": info.get("motion_case_ids", []),
                    },
                    ensure_ascii=False,
                ),
            )
        )

    if motion_pack_installed and missing_motion_ids:
        raise ValueError(f"Invalid motion case IDs in {paths.aliases_path}: {missing_motion_ids}")

    db_path = paths.index_db
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    conn = sqlite3.connect(str(tmp_db))
    try:
        cur = conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode = WAL;
            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE structures (
                id TEXT PRIMARY KEY,
                name_zh TEXT NOT NULL,
                name_en TEXT NOT NULL,
                name_ja TEXT NOT NULL,
                side TEXT NOT NULL,
                systems_json TEXT NOT NULL,
                systems_zh TEXT NOT NULL,
                regions_json TEXT NOT NULL,
                color_category TEXT NOT NULL,
                aliases_json TEXT NOT NULL,
                alias_keys_json TEXT NOT NULL,
                description TEXT NOT NULL,
                is_non_core INTEGER NOT NULL DEFAULT 0
            );
            CREATE VIRTUAL TABLE structures_fts USING fts5(
                id UNINDEXED,
                name_zh,
                name_en,
                name_ja,
                aliases,
                systems,
                regions,
                description,
                ngrams,
                tokenize='unicode61'
            );
            CREATE TABLE motions (
                id TEXT PRIMARY KEY,
                label_zh TEXT NOT NULL,
                label_en TEXT NOT NULL,
                label_ja TEXT NOT NULL,
                category TEXT NOT NULL,
                region TEXT NOT NULL,
                view_name TEXT NOT NULL,
                primary_muscle TEXT NOT NULL,
                description_zh TEXT NOT NULL,
                description_en TEXT NOT NULL,
                frames INTEGER NOT NULL,
                duration_s REAL NOT NULL,
                cache_sha256 TEXT NOT NULL,
                load_kg REAL NOT NULL,
                equipment_type TEXT NOT NULL,
                aliases_json TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE motions_fts USING fts5(
                id UNINDEXED,
                label_zh,
                label_en,
                label_ja,
                category,
                region,
                primary_muscle,
                description_zh,
                description_en,
                aliases,
                ngrams,
                tokenize='unicode61'
            );
            CREATE TABLE aliases (
                key TEXT NOT NULL,
                kind TEXT NOT NULL,
                label_zh TEXT NOT NULL,
                label_en TEXT NOT NULL,
                terms_json TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY (key, kind)
            );
            """
        )

        # Populate structures
        for part in catalog.get("parts", []):
            pid = part["id"]
            name_zh = part.get("name", "")
            loc = anatomy_locale.get(name_zh)
            name_en = part.get("english") or (loc[0] if loc and len(loc) > 0 else "")
            name_ja = loc[1] if loc and len(loc) > 1 else ""
            side = infer_side(name_zh, name_en)
            sys_ids = part.get("systems", [])
            sys_zh = " · ".join(systems_by_id.get(s, s) for s in sys_ids)
            regions = part.get("regions", [])
            color_cat = part.get("color_category", "")
            knowledge = part.get("knowledge") or {}
            facts = knowledge.get("facts") or knowledge.get("points") or []
            fact_texts = [f if isinstance(f, str) else (f.get("text") or f.get("title") or "") for f in facts]
            summary = knowledge.get("summary") or knowledge.get("intro") or (fact_texts[0] if fact_texts else "")
            desc = " ".join(x for x in [summary, *fact_texts[:2]] if x).strip()
            if len(desc) > 400:
                desc = desc[:397] + "..."

            part_aliases = list(dict.fromkeys(struct_aliases_by_part.get(pid, [])))
            part_alias_keys = list(dict.fromkeys(alias_keys_by_part.get(pid, [])))
            is_non_core = 1 if NON_CORE_RE.search(f"{name_zh} {name_en}") else 0

            cur.execute(
                """
                INSERT INTO structures (
                    id, name_zh, name_en, name_ja, side,
                    systems_json, systems_zh, regions_json, color_category,
                    aliases_json, alias_keys_json, description, is_non_core
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    name_zh,
                    name_en,
                    name_ja,
                    side,
                    json.dumps(sys_ids, ensure_ascii=False),
                    sys_zh,
                    json.dumps(regions, ensure_ascii=False),
                    color_cat,
                    json.dumps(part_aliases, ensure_ascii=False),
                    json.dumps(part_alias_keys, ensure_ascii=False),
                    desc,
                    is_non_core,
                ),
            )
            alias_str = " ".join(part_aliases)
            region_str = " ".join(regions)
            sys_str = " ".join(sys_ids) + " " + sys_zh
            ngram_text = cjk_ngrams(f"{name_zh} {name_en} {name_ja} {alias_str} {sys_str} {color_cat}")
            cur.execute(
                """
                INSERT INTO structures_fts (
                    id, name_zh, name_en, name_ja, aliases, systems, regions, description, ngrams
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, name_zh, name_en, name_ja, alias_str, sys_str, region_str, desc, ngram_text),
            )

        # Populate optional motions
        for m in motions:
            mid = m["id"]
            label_zh = m.get("label", "")
            desc_zh = m.get("description", "")
            loc_label = motion_locale.get(label_zh, ("", ""))
            loc_desc = motion_locale.get(desc_zh, ("", ""))
            label_en, label_ja = loc_label
            desc_en = loc_desc[0]
            cat = m.get("category", "")
            region = m.get("region", "")
            view_name = m.get("view", "front")
            primary_muscle = m.get("muscle", "")
            ver = m.get("verification") or {}
            frames = int(ver.get("frames", 0))
            duration_s = float(ver.get("durationSeconds", 0.0))
            cache_sha = (m.get("cachedResult") or {}).get("sha256", "")
            scene = m.get("scene") or {}
            load_kg = float(scene.get("loadKg", 0.0) or 0.0)
            equip = (scene.get("equipment") or {}).get("type") or ("dumbbell" if load_kg > 0 else "none")
            m_aliases = list(dict.fromkeys(lift_aliases_by_motion.get(mid, [])))

            cur.execute(
                """
                INSERT INTO motions (
                    id, label_zh, label_en, label_ja, category, region, view_name,
                    primary_muscle, description_zh, description_en,
                    frames, duration_s, cache_sha256, load_kg, equipment_type, aliases_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    label_zh,
                    label_en,
                    label_ja,
                    cat,
                    region,
                    view_name,
                    primary_muscle,
                    desc_zh,
                    desc_en,
                    frames,
                    duration_s,
                    cache_sha,
                    load_kg,
                    equip,
                    json.dumps(m_aliases, ensure_ascii=False),
                ),
            )
            alias_str = " ".join(m_aliases)
            ngram_text = cjk_ngrams(
                f"{mid} {label_zh} {label_en} {label_ja} {cat} {region} {primary_muscle} {desc_zh} {desc_en} {alias_str}"
            )
            cur.execute(
                """
                INSERT INTO motions_fts (
                    id, label_zh, label_en, label_ja, category, region, primary_muscle,
                    description_zh, description_en, aliases, ngrams
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    label_zh,
                    label_en,
                    label_ja,
                    cat,
                    region,
                    primary_muscle,
                    desc_zh,
                    desc_en,
                    alias_str,
                    ngram_text,
                ),
            )

        cur.executemany(
            "INSERT INTO aliases (key, kind, label_zh, label_en, terms_json, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
            alias_rows,
        )

        counts = {
            "ok": True,
            "home": str(paths.home),
            "structures": len(catalog.get("parts", [])),
            "motions": len(motions),
            "motion_pack_installed": motion_pack_installed,
            "structure_aliases": len(aliases_data.get("structures", {})),
            "lift_aliases": len(aliases_data.get("lifts", {})),
            "aliases_total": len(alias_rows),
            "showcase_release": showcase_meta.get("releaseTag", "v1.3.0"),
            "db_path": str(db_path),
        }
        for k, v in counts.items():
            cur.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (k, str(v)))
        conn.commit()
    finally:
        conn.close()

    # Clean any stale WAL/SHM sidecars before swapping
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(tmp_db) + suffix)
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError:
                pass
    if db_path.exists():
        db_path.unlink()
    tmp_db.replace(db_path)
    return counts


def ensure_index(paths: HomePaths, *, readonly: bool = True) -> sqlite3.Connection:
    if not paths.index_db.is_file():
        build_index(paths)
    if readonly:
        uri = paths.index_db.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    else:
        conn = sqlite3.connect(str(paths.index_db))
    conn.row_factory = sqlite3.Row
    return conn


def build_fts_query(raw_query: str) -> str:
    """Convert arbitrary Chinese/English query into a safe FTS5 MATCH expression."""
    q = raw_query.strip().lower()
    parts: list[str] = []
    for tok in re.findall(r"[a-z0-9_]+|[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff]+", q):
        if CJK_RE.search(tok):
            if len(tok) <= 2:
                parts.append(f'"{tok}"')
            else:
                bigrams = [f'"{tok[i:i+2]}"' for i in range(len(tok) - 1)]
                parts.append("(" + " AND ".join(bigrams) + ")")
        else:
            parts.append(f'"{tok}"*')
    return " AND ".join(parts)


def search_structure(
    paths: HomePaths,
    query: str,
    limit: int = 15,
    side: str | None = None,
    system: str | None = None,
) -> list[dict[str, Any]]:
    conn = ensure_index(paths, readonly=True)
    try:
        q_clean = query.strip()
        q_low = q_clean.lower()
        inferred_side = side
        q_core = q_clean
        if not inferred_side:
            if q_core.startswith("左侧") or q_core.startswith("左"):
                if len(q_core) >= 3:
                    inferred_side = "left"
                    q_core = re.sub(r"^左侧?", "", q_core).strip()
            elif q_core.startswith("右侧") or q_core.startswith("右"):
                if len(q_core) >= 3:
                    inferred_side = "right"
                    q_core = re.sub(r"^右侧?", "", q_core).strip()
            elif re.match(r"^left\s+", q_low):
                inferred_side = "left"
                q_core = re.sub(r"^left\s+", "", q_clean, flags=re.I).strip()
            elif re.match(r"^right\s+", q_low):
                inferred_side = "right"
                q_core = re.sub(r"^right\s+", "", q_clean, flags=re.I).strip()

        q_core_low = q_core.lower()

        alias_boost: dict[str, int] = {}
        cur = conn.cursor()
        for row in cur.execute("SELECT key, kind, label_zh, label_en, terms_json, payload_json FROM aliases"):
            terms = [t.lower() for t in json.loads(row["terms_json"])]
            payload = json.loads(row["payload_json"])
            matched_level = 0
            if q_low in terms or q_core_low in terms:
                matched_level = 100 if row["kind"] == "structure" else 60
            elif any(q_core_low in t or t in q_core_low for t in terms if len(t) >= 2):
                matched_level = 50 if row["kind"] == "structure" else 30
            if not matched_level:
                continue
            if row["kind"] == "structure":
                for sfield in ("left", "right", "midline"):
                    for pid in payload.get(sfield, []):
                        alias_boost[pid] = max(alias_boost.get(pid, 0), matched_level)
            elif row["kind"] == "lift":
                for role, bonus in (("primary", 45), ("synergist", 20), ("stabilizer", 10)):
                    for skey in payload.get(role, []):
                        srow = cur.execute(
                            "SELECT payload_json FROM aliases WHERE key=? AND kind='structure'", (skey,)
                        ).fetchone()
                        if srow:
                            sp = json.loads(srow["payload_json"])
                            for sfield in ("left", "right", "midline"):
                                for pid in sp.get(sfield, []):
                                    alias_boost[pid] = max(alias_boost.get(pid, 0), bonus)

        fts_expr = build_fts_query(q_core or q_clean)
        candidate_scores: dict[str, float] = {}
        if fts_expr:
            try:
                rows = cur.execute(
                    """
                    SELECT id, bm25(structures_fts, 0.0, 6.0, 5.0, 4.0, 5.0, 1.5, 1.0, 0.5, 1.0) AS rank
                    FROM structures_fts
                    WHERE structures_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT 120
                    """,
                    (fts_expr,),
                ).fetchall()
                for r in rows:
                    candidate_scores[r["id"]] = -float(r["rank"])
            except sqlite3.OperationalError:
                pass

        for pid in alias_boost:
            candidate_scores.setdefault(pid, 0.0)

        if len(candidate_scores) < limit:
            like_pat = f"%{q_core or q_clean}%"
            for r in cur.execute(
                """
                SELECT id FROM structures
                WHERE lower(name_zh) LIKE lower(?) OR lower(name_en) LIKE lower(?)
                   OR lower(name_ja) LIKE lower(?) OR lower(aliases_json) LIKE lower(?)
                LIMIT 60
                """,
                (like_pat, like_pat, like_pat, like_pat),
            ):
                candidate_scores.setdefault(r["id"], 0.0)

        if not candidate_scores:
            return []

        placeholders = ",".join("?" for _ in candidate_scores)
        rows = cur.execute(
            f"SELECT * FROM structures WHERE id IN ({placeholders})", list(candidate_scores.keys())
        ).fetchall()

        scored: list[tuple[float, dict[str, Any]]] = []
        for r in rows:
            pid = r["id"]
            if inferred_side and r["side"] != inferred_side:
                continue
            sys_list = json.loads(r["systems_json"])
            if system and system != "all" and system not in sys_list:
                continue

            name_zh = r["name_zh"]
            name_en = r["name_en"]
            base_zh = re.sub(r"^(左侧|右侧)", "", name_zh)
            score = candidate_scores.get(pid, 0.0) + alias_boost.get(pid, 0)

            if name_zh.lower() == q_low or base_zh.lower() == q_core_low:
                score += 120.0
            elif name_en.lower() == q_low or re.sub(r"\s+(left|right)$", "", name_en.lower()) == q_core_low:
                score += 110.0
            elif q_core_low in name_zh.lower() or q_core_low in name_en.lower():
                score += 35.0

            if r["is_non_core"] and not NON_CORE_RE.search(q_clean):
                score -= 60.0

            item = {
                "id": pid,
                "name_zh": name_zh,
                "name_en": name_en,
                "name_ja": r["name_ja"],
                "side": r["side"],
                "systems": sys_list,
                "systems_zh": r["systems_zh"],
                "regions": json.loads(r["regions_json"]),
                "color_category": r["color_category"],
                "alias_keys": json.loads(r["alias_keys_json"]),
                "description": r["description"],
                "score": round(score, 2),
            }
            scored.append((score, item))

        side_order = {"left": 0, "right": 1, "midline": 2}
        scored.sort(key=lambda x: (-x[0], side_order.get(x[1]["side"], 3), len(x[1]["name_zh"]), x[1]["name_zh"]))
        return [item for _, item in scored[:limit]]
    finally:
        conn.close()


def search_motion(
    paths: HomePaths,
    query: str,
    limit: int = 15,
    category: str | None = None,
) -> list[dict[str, Any]]:
    conn = ensure_index(paths, readonly=True)
    try:
        q_clean = query.strip()
        q_low = q_clean.lower()
        cur = conn.cursor()

        if not q_clean:
            sql = "SELECT * FROM motions"
            params: list[Any] = []
            if category:
                sql += " WHERE category = ?"
                params.append(category)
            sql += " ORDER BY id LIMIT ?"
            params.append(limit)
            return [_motion_row_to_dict(r, 0.0) for r in cur.execute(sql, params).fetchall()]

        alias_boost: dict[str, float] = {}
        for row in cur.execute("SELECT key, terms_json, payload_json FROM aliases WHERE kind='lift'"):
            terms = [t.lower() for t in json.loads(row["terms_json"])]
            payload = json.loads(row["payload_json"])
            bonus = 0.0
            if q_low in terms:
                bonus = 100.0
            elif any(q_low in t or t in q_low for t in terms if len(t) >= 2):
                bonus = 60.0
            if bonus:
                for idx, cid in enumerate(payload.get("motion_case_ids", [])):
                    alias_boost[cid] = max(alias_boost.get(cid, 0.0), bonus - idx * 2.0)

        fts_expr = build_fts_query(q_clean)
        candidate_scores: dict[str, float] = {}
        if fts_expr:
            try:
                rows = cur.execute(
                    """
                    SELECT id, bm25(motions_fts, 0.0, 6.0, 5.0, 3.0, 4.0, 1.5, 3.0, 2.0, 2.0, 5.0, 1.0) AS rank
                    FROM motions_fts
                    WHERE motions_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT 100
                    """,
                    (fts_expr,),
                ).fetchall()
                for r in rows:
                    candidate_scores[r["id"]] = -float(r["rank"])
            except sqlite3.OperationalError:
                pass

        for cid in alias_boost:
            candidate_scores.setdefault(cid, 0.0)

        if len(candidate_scores) < limit:
            like_pat = f"%{q_clean}%"
            for r in cur.execute(
                """
                SELECT id FROM motions
                WHERE lower(id) LIKE lower(?) OR lower(label_zh) LIKE lower(?)
                   OR lower(label_en) LIKE lower(?) OR lower(category) LIKE lower(?)
                   OR lower(description_zh) LIKE lower(?) OR lower(description_en) LIKE lower(?)
                   OR lower(aliases_json) LIKE lower(?)
                LIMIT 50
                """,
                (like_pat,) * 7,
            ):
                candidate_scores.setdefault(r["id"], 0.0)

        if not candidate_scores:
            return []

        placeholders = ",".join("?" for _ in candidate_scores)
        rows = cur.execute(
            f"SELECT * FROM motions WHERE id IN ({placeholders})", list(candidate_scores.keys())
        ).fetchall()

        scored: list[tuple[float, dict[str, Any]]] = []
        for r in rows:
            if category and r["category"] != category:
                continue
            mid = r["id"]
            score = candidate_scores.get(mid, 0.0) + alias_boost.get(mid, 0.0)
            if mid.lower() == q_low or r["label_zh"].lower() == q_low or r["label_en"].lower() == q_low:
                score += 120.0
            elif q_low in r["label_zh"].lower() or q_low in r["label_en"].lower():
                score += 40.0
            elif q_low in r["category"].lower():
                score += 20.0
            scored.append((score, _motion_row_to_dict(r, score)))

        scored.sort(key=lambda x: (-x[0], x[1]["id"]))
        return [item for _, item in scored[:limit]]
    finally:
        conn.close()


def _motion_row_to_dict(r: sqlite3.Row, score: float) -> dict[str, Any]:
    return {
        "id": r["id"],
        "label_zh": r["label_zh"],
        "label_en": r["label_en"],
        "label_ja": r["label_ja"],
        "category": r["category"],
        "region": r["region"],
        "view": r["view_name"],
        "primary_muscle": r["primary_muscle"],
        "frames": r["frames"],
        "duration_s": r["duration_s"],
        "load_kg": r["load_kg"],
        "equipment_type": r["equipment_type"],
        "description_zh": r["description_zh"],
        "description_en": r["description_en"],
        "score": round(score, 2),
    }


def _r(val: float, digits: int = 2) -> float:
    out = round(float(val), digits)
    return 0.0 if out == 0.0 else out


def _summarize_frame(
    frame: dict[str, Any],
    frame_index: int,
    total_frames: int,
    unit_lookup: dict[str, dict[str, Any]],
    top: int,
    primary_muscle: str,
) -> dict[str, Any]:
    phase = _r(frame_index / max(1, total_frames - 1), 4)
    muscles_raw = frame.get("muscles", [])
    muscles_sorted = sorted(
        (m for m in muscles_raw if isinstance(m.get("force"), (int, float)) and math.isfinite(m["force"])),
        key=lambda m: (float(m.get("force", 0.0)), float(m.get("activation", 0.0))),
        reverse=True,
    )
    top_muscles = []
    for m in muscles_sorted[:top]:
        u = unit_lookup.get(m["name"], {})
        top_muscles.append(
            {
                "name": m["name"],
                "label_zh": u.get("label_zh") or m["name"],
                "region": u.get("region", ""),
                "catalog_ids": u.get("catalog_ids", []),
                "force_n": _r(m.get("force", 0.0), 2),
                "activation": _r(m.get("activation", 0.0), 4),
                "passive_force_n": _r(m.get("passiveForce", 0.0), 2),
                "active_capacity_n": _r(m.get("activeCapacity", 0.0), 2),
            }
        )

    primary_entry = next((m for m in muscles_raw if m.get("name") == primary_muscle), None)
    primary_summary = None
    if primary_entry:
        u = unit_lookup.get(primary_muscle, {})
        primary_summary = {
            "name": primary_muscle,
            "label_zh": u.get("label_zh") or primary_muscle,
            "force_n": round(float(primary_entry.get("force", 0.0)), 2),
            "activation": round(float(primary_entry.get("activation", 0.0)), 4),
        }

    torques_raw = frame.get("torques") or {}
    muscle_torques_raw = frame.get("muscleTorques") or {}
    torques_sorted = sorted(
        (
            (k, float(v))
            for k, v in torques_raw.items()
            if isinstance(v, (int, float)) and math.isfinite(v) and not k.startswith("pelvis_t")
        ),
        key=lambda kv: abs(kv[1]),
        reverse=True,
    )
    top_torques = [
        {
            "coordinate": k,
            "label_zh": coord_label_zh(k),
            "net_torque_nm": round(v, 3),
            "muscle_torque_nm": round(float(muscle_torques_raw.get(k, 0.0)), 3),
        }
        for k, v in torques_sorted[:top]
    ]

    return {
        "frame_index": frame_index,
        "phase": phase,
        "time_s": round(float(frame.get("t", 0.0)), 3),
        "balance_error_nm": float(frame.get("balanceErrorNm", 0.0)),
        "primary_muscle": primary_summary,
        "top_muscles": top_muscles,
        "top_joint_torques": top_torques,
    }


def _motion_pack_missing_error(paths: HomePaths, case_id: str) -> GracefulCLIError:
    return GracefulCLIError(
        {
            "ok": False,
            "error": "motion_pack_not_installed",
            "optional": True,
            "case_id": case_id,
            "home": str(paths.home),
            "message": (
                "The optional offline muscle-motion pack (~600 MB, 100 verified movement cases) "
                "is not installed in this BodyVista workspace. Static 3D anatomy (2,900 structures) "
                "works without it. Install the motion pack via `python scripts/setup.py --with-motion`."
            ),
            "install_command": f'python scripts/setup.py --with-motion --target "{paths.home}"',
        },
        exit_code=2,
    )


def motion_forces(
    paths: HomePaths,
    case_id: str,
    phase: float | None = None,
    top: int = 10,
) -> dict[str, Any]:
    if not paths.motion_catalog_path.is_file():
        raise _motion_pack_missing_error(paths, case_id)

    conn = ensure_index(paths, readonly=True)
    try:
        motion_count_row = conn.execute("SELECT COUNT(*) AS n FROM motions").fetchone()
        motion_count = int(motion_count_row["n"]) if motion_count_row else 0
        if motion_count == 0:
            raise GracefulCLIError(
                {
                    "ok": False,
                    "error": "motion_index_stale",
                    "case_id": case_id,
                    "home": str(paths.home),
                    "message": (
                        "Offline motion catalog exists on disk but is not indexed yet. "
                        f'Run `python scripts/anatomy_tool.py --home "{paths.home}" build-index --json`.'
                    ),
                },
                exit_code=2,
            )

        row = conn.execute("SELECT * FROM motions WHERE id = ?", (case_id,)).fetchone()
        if not row:
            raise GracefulCLIError(
                {
                    "ok": False,
                    "error": "unknown_motion_case",
                    "case_id": case_id,
                    "message": f"Unknown motion case_id: {case_id}. Use `search-motion` to list valid case IDs.",
                },
                exit_code=2,
            )
        sha = row["cache_sha256"]
        gz_path = paths.motion_cache_dir / f"{sha}.json.gz"
        if not gz_path.is_file():
            raise _motion_pack_missing_error(paths, case_id)

        with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
            payload = json.load(fh)
        frames = (payload.get("result") or {}).get("frames") or []
        if not frames:
            raise GracefulCLIError(
                {
                    "ok": False,
                    "error": "empty_motion_frames",
                    "case_id": case_id,
                    "message": f"No simulation frames found in cached motion {case_id}.",
                },
                exit_code=2,
            )

        unit_lookup = build_unit_lookup(paths)
        primary_muscle = row["primary_muscle"]
        n = len(frames)

        min_f: dict[str, float] = {}
        max_f: dict[str, float] = {}
        peak_idx_by_muscle: dict[str, int] = {}
        for idx, fr in enumerate(frames):
            for m in fr.get("muscles", []):
                name = m.get("name")
                val = float(m.get("force", 0.0))
                if name not in min_f or val < min_f[name]:
                    min_f[name] = val
                if name not in max_f or val > max_f[name]:
                    max_f[name] = val
                    peak_idx_by_muscle[name] = idx

        dynamic_movers = sorted(
            ((name, max_f[name] - min_f[name], max_f[name], min_f[name], peak_idx_by_muscle[name]) for name in max_f),
            key=lambda x: x[1],
            reverse=True,
        )
        top_dynamic = [
            {
                "name": name,
                "label_zh": unit_lookup.get(name, {}).get("label_zh") or name,
                "region": unit_lookup.get(name, {}).get("region", ""),
                "catalog_ids": unit_lookup.get(name, {}).get("catalog_ids", []),
                "delta_force_n": _r(delta, 2),
                "min_force_n": _r(mn, 2),
                "max_force_n": _r(mx, 2),
                "peak_phase": _r(pidx / max(1, n - 1), 4),
            }
            for name, delta, mx, mn, pidx in dynamic_movers[:top]
        ]

        out: dict[str, Any] = {
            "case_id": case_id,
            "label_zh": row["label_zh"],
            "label_en": row["label_en"],
            "category": row["category"],
            "region": row["region"],
            "load_kg": row["load_kg"],
            "equipment_type": row["equipment_type"],
            "primary_muscle": primary_muscle,
            "primary_muscle_zh": unit_lookup.get(primary_muscle, {}).get("label_zh") or primary_muscle,
            "total_frames": n,
            "duration_s": row["duration_s"],
            "top_dynamic_muscles": top_dynamic,
        }

        if phase is not None:
            clamped = max(0.0, min(1.0, float(phase)))
            idx = int(round(clamped * (n - 1)))
            out["requested_phase"] = clamped
            out["snapshot"] = _summarize_frame(frames[idx], idx, n, unit_lookup, top, primary_muscle)
        else:
            mid_idx = n // 2
            peak_idx = peak_idx_by_muscle.get(
                primary_muscle,
                dynamic_movers[0][4] if dynamic_movers else mid_idx,
            )
            out["phases"] = {
                "start": _summarize_frame(frames[0], 0, n, unit_lookup, top, primary_muscle),
                "mid": _summarize_frame(frames[mid_idx], mid_idx, n, unit_lookup, top, primary_muscle),
                "peak": _summarize_frame(frames[peak_idx], peak_idx, n, unit_lookup, top, primary_muscle),
            }
        return out
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Serve, Direct, and Headless Render helpers
# ---------------------------------------------------------------------------

def encode_spec_b64url(spec: dict[str, Any]) -> str:
    raw = json.dumps(spec, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _interactive_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of spec normalized for interactive browser links/pushes."""
    interactive = dict(spec)
    interactive["clean_ui"] = False
    return interactive


def build_direct_url(spec: dict[str, Any], port: int = DEFAULT_PORT) -> str:
    interactive = _interactive_spec(spec)
    params: dict[str, str] = {}
    mode = interactive.get("mode", "anatomy")
    lang = interactive.get("lang", "zh")
    if lang == "zh":
        params["lang"] = "zh-CN"
    elif lang in ("zh-CN", "en", "ja"):
        params["lang"] = lang
    if mode == "motion":
        params["workspace"] = "muscle-motion"
        motion_cfg = interactive.get("motion") or {}
        if motion_cfg.get("case_id"):
            params["case"] = str(motion_cfg["case_id"])
    params["director"] = encode_spec_b64url(interactive)
    return f"http://127.0.0.1:{port}/?{urllib.parse.urlencode(params)}"


def check_server_health(port: int = DEFAULT_PORT, timeout: float = 1.5) -> dict[str, Any] | None:
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def cmd_serve(paths: HomePaths, port: int = DEFAULT_PORT, background: bool = False) -> dict[str, Any]:
    health = check_server_health(port)
    if health and health.get("ok"):
        return {
            "status": "already_running",
            "url": f"http://127.0.0.1:{port}/",
            "port": port,
            "home": str(paths.home),
            "health": health,
        }
    if not paths.director_server_path.is_file():
        raise GracefulCLIError(
            {
                "ok": False,
                "error": "director_server_missing",
                "message": f"Missing director_server.py at {paths.director_server_path}. Run setup.py first.",
            }
        )

    cmd = [
        sys.executable,
        "-X",
        "utf8",
        str(paths.director_server_path),
        "--home",
        str(paths.home),
        "--port",
        str(port),
    ]
    if background:
        log_dir = paths.home / ".runtime-cache"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"director-server-{port}.log"
        popen_kwargs: dict[str, Any] = {
            "cwd": str(paths.home),
            "stdin": subprocess.DEVNULL,
            "stderr": subprocess.STDOUT,
            "close_fds": True,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = (
                subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NEW_PROCESS_GROUP
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        else:
            popen_kwargs["start_new_session"] = True

        with open(log_path, "ab") as log_fh:
            popen_kwargs["stdout"] = log_fh
            proc = subprocess.Popen(cmd, **popen_kwargs)

        deadline = time.time() + 12.0
        while time.time() < deadline:
            health = check_server_health(port, timeout=1.0)
            if health and health.get("ok"):
                return {
                    "status": "started",
                    "pid": proc.pid,
                    "url": f"http://127.0.0.1:{port}/",
                    "port": port,
                    "home": str(paths.home),
                    "log": str(log_path),
                    "health": health,
                }
            time.sleep(0.25)
        raise GracefulCLIError(
            {
                "ok": False,
                "error": "server_start_failed",
                "port": port,
                "log": str(log_path),
                "message": f"Director server failed to start on port {port}. See {log_path}",
            }
        )
    else:
        subprocess.run(cmd, cwd=str(paths.home), check=True)
        return {"status": "stopped", "port": port, "home": str(paths.home)}


def cmd_direct(spec: dict[str, Any], port: int = DEFAULT_PORT) -> dict[str, Any]:
    interactive = _interactive_spec(spec)
    health = check_server_health(port)
    if not health or not health.get("ok"):
        raise GracefulCLIError(
            {
                "ok": False,
                "error": "server_not_running",
                "port": port,
                "url": build_direct_url(interactive, port=port),
                "message": (
                    f"Director server is not running on http://127.0.0.1:{port}. "
                    f"Run `python scripts/anatomy_tool.py serve --port {port} --background` first."
                ),
            }
        )
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/direct",
        data=json.dumps(interactive, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    body["url"] = build_direct_url(interactive, port=port)
    return body


def _iter_path_pythons() -> list[str]:
    found: list[str] = []
    names = ("python.exe", "python3.exe") if os.name == "nt" else ("python3", "python")
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        if os.name == "nt" and "windowsapps" in directory.lower():
            continue
        for name in names:
            cand = Path(directory) / name
            if cand.is_file():
                found.append(str(cand))
    if os.name == "nt":
        py_launcher = shutil.which("py")
        if py_launcher:
            try:
                out = subprocess.run(
                    [py_launcher, "-3", "-c", "import sys; print(sys.executable)"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if out.returncode == 0 and out.stdout.strip():
                    found.append(out.stdout.strip())
            except Exception:
                pass
    return found


def _find_playwright_python(paths: HomePaths) -> str | None:
    """Return a Python executable that has playwright importable, prioritizing <home>/.venv."""
    raw_candidates: list[str] = [
        str(paths.venv_dir / "Scripts" / "python.exe"),
        str(paths.venv_dir / "bin" / "python"),
        str(paths.venv_dir / "bin" / "python.exe"),
        sys.executable,
        *_iter_path_pythons(),
    ]
    seen: set[str] = set()
    candidates: list[str] = []
    for cand in raw_candidates:
        if not cand:
            continue
        p = Path(cand)
        if not p.is_file():
            continue
        key = str(p.resolve()).lower() if os.name == "nt" else str(p.resolve())
        if key not in seen:
            seen.add(key)
            candidates.append(str(p))

    for py in candidates:
        try:
            proc = subprocess.run(
                [py, "-c", "import playwright"],
                capture_output=True,
                timeout=8,
            )
            if proc.returncode == 0:
                return py
        except Exception:
            continue
    return None


def _system_browser_executables() -> list[str]:
    candidates: list[str] = []
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    if sys.platform == "darwin":
        for mac_path in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ):
            if Path(mac_path).is_file():
                candidates.append(mac_path)
    return candidates


def _render_with_playwright_inproc(
    paths: HomePaths,
    specs: list[dict[str, Any]],
    out_paths: list[Path],
    port: int,
    width: int,
    height: int,
    timeout_ms: int,
) -> list[dict[str, Any]]:
    from playwright.sync_api import sync_playwright

    # Auto-start server if not already running
    if not check_server_health(port):
        cmd_serve(paths, port=port, background=True)

    launch_args = [
        "--use-gl=angle",
        "--enable-webgl",
        "--ignore-gpu-blocklist",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
    ]
    launch_attempts: list[dict[str, Any]] = [
        {"channel": "chrome", "headless": True, "args": launch_args},
        {"channel": "msedge", "headless": True, "args": launch_args},
        {"headless": True, "args": launch_args},
        *(
            {"executable_path": exe, "headless": True, "args": launch_args}
            for exe in _system_browser_executables()
        ),
    ]

    results: list[dict[str, Any]] = []
    with sync_playwright() as p:
        browser = None
        last_err: Exception | None = None
        for kwargs in launch_attempts:
            try:
                browser = p.chromium.launch(**kwargs)
                break
            except Exception as exc:
                last_err = exc
        if browser is None:
            raise GracefulCLIError(
                {
                    "ok": False,
                    "error": "browser_launch_failed",
                    "message": f"Failed to launch headless Chrome, Edge, or Chromium: {last_err}",
                    "install_hint": (
                        "Install Google Chrome or Microsoft Edge, or run "
                        f'`"{sys.executable}" -m playwright install chromium`.'
                    ),
                    "urls": [build_direct_url(s, port=port) for s in specs],
                },
                exit_code=2,
            )

        try:
            context = browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=1,
            )
            page = context.new_page()

            def route_handler(route):
                url = route.request.url
                if (
                    url.startswith(f"http://127.0.0.1:{port}")
                    or url.startswith(f"http://localhost:{port}")
                    or url.startswith("data:")
                    or url.startswith("blob:")
                ):
                    route.continue_()
                else:
                    route.abort()

            page.route("**/*", route_handler)

            console_errors: list[str] = []
            page.on("pageerror", lambda err: console_errors.append(str(err)))

            base_url = f"http://127.0.0.1:{port}/?lang=zh-CN&clean_ui=1"
            page.goto(base_url, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_function("() => Boolean(window.__ANATOMY_DIRECTOR__)", timeout=timeout_ms)

            for spec, out_path in zip(specs, out_paths):
                render_spec = dict(spec)
                render_spec["clean_ui"] = True
                out_path.parent.mkdir(parents=True, exist_ok=True)

                apply_result = page.evaluate(
                    """async (spec) => {
                        return await window.__ANATOMY_DIRECTOR__.applySpec(spec);
                    }""",
                    render_spec,
                )

                page.wait_for_function(
                    "() => window.__ANATOMY_DIRECTOR__ && window.__ANATOMY_DIRECTOR__.isReady()",
                    timeout=timeout_ms,
                )
                page.evaluate(
                    """() => new Promise(resolve => {
                        requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 180)));
                    })"""
                )

                page.screenshot(path=str(out_path), type="png")
                state = page.evaluate("() => window.__ANATOMY_DIRECTOR__.getState()")
                results.append(
                    {
                        "ok": True,
                        "out": str(out_path.resolve()),
                        "bytes": out_path.stat().st_size,
                        "width": width,
                        "height": height,
                        "url": build_direct_url(spec, port=port),
                        "mode": render_spec.get("mode", "anatomy"),
                        "renderer_python": sys.executable,
                        "apply_result": apply_result,
                        "state_summary": {
                            "mode": state.get("mode"),
                            "ready": state.get("ready"),
                            "visible_count": state.get("visible_count"),
                            "motion_case": state.get("motion_case"),
                            "motion_phase": state.get("motion_phase"),
                        },
                        "page_errors": list(console_errors),
                    }
                )
        finally:
            browser.close()

    return results


def cmd_render(
    paths: HomePaths,
    specs: list[dict[str, Any]],
    out_paths: list[Path],
    port: int = DEFAULT_PORT,
    width: int = 1280,
    height: int = 800,
    timeout_ms: int = 120000,
) -> list[dict[str, Any]]:
    try:
        import playwright  # noqa: F401
        has_pw = True
    except ImportError:
        has_pw = False

    if has_pw:
        return _render_with_playwright_inproc(paths, specs, out_paths, port, width, height, timeout_ms)

    pw_python = _find_playwright_python(paths)
    if not pw_python:
        raise GracefulCLIError(
            {
                "ok": False,
                "error": "playwright_not_installed",
                "home": str(paths.home),
                "message": (
                    "Playwright is not installed in the current Python environment or workspace .venv. "
                    "Headless PNG rendering is unavailable, but `search-structure`, `serve`, `direct`, "
                    "and interactive browser URLs still work."
                ),
                "install_hint": (
                    f'Run `python scripts/setup.py --target "{paths.home}"` to create .venv with Playwright, '
                    "or install it manually via `pip install playwright`."
                ),
                "urls": [build_direct_url(s, port=port) for s in specs],
            },
            exit_code=2,
        )

    payload = {
        "home": str(paths.home),
        "specs": specs,
        "out_paths": [str(p) for p in out_paths],
        "port": port,
        "width": width,
        "height": height,
        "timeout_ms": timeout_ms,
    }
    proc = subprocess.run(
        [pw_python, "-X", "utf8", str(Path(__file__).resolve()), "_render_worker"],
        input=json.dumps(payload, ensure_ascii=False),
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=str(paths.home),
    )
    if proc.returncode != 0:
        # Propagate structured JSON errors cleanly if emitted by worker
        stdout = (proc.stdout or "").strip()
        if stdout.startswith("{"):
            try:
                err_obj = json.loads(stdout)
                if isinstance(err_obj, dict) and err_obj.get("ok") is False:
                    raise GracefulCLIError(err_obj, exit_code=proc.returncode)
            except GracefulCLIError:
                raise
            except Exception:
                pass
        raise GracefulCLIError(
            {
                "ok": False,
                "error": "render_worker_failed",
                "renderer_python": pw_python,
                "message": (proc.stderr or proc.stdout or "Render worker failed").strip(),
                "urls": [build_direct_url(s, port=port) for s in specs],
            },
            exit_code=2,
        )
    return json.loads(proc.stdout)


def _load_spec_from_args(spec_str: str | None, spec_file: str | None) -> dict[str, Any]:
    if spec_file:
        return json.loads(Path(spec_file).read_text(encoding="utf-8"))
    if spec_str:
        return json.loads(spec_str)
    raise ValueError("Provide either --spec or --spec-file")


def main(argv: list[str] | None = None) -> int:
    home_parent = argparse.ArgumentParser(add_help=False)
    home_parent.add_argument(
        "--home",
        default=argparse.SUPPRESS,
        help="Path to BodyVista workspace (overrides BODYVISTA_HOME / default ~/.bodyvista-agent).",
    )

    parser = argparse.ArgumentParser(
        prog="anatomy_tool.py",
        description="BodyVista local 3D anatomy & muscle-motion index, Director CLI, and headless renderer.",
    )
    parser.add_argument(
        "--home",
        default=None,
        help="Path to BodyVista workspace (overrides BODYVISTA_HOME / default ~/.bodyvista-agent).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser(
        "build-index",
        parents=[home_parent],
        help="Build SQLite FTS5 index from catalog, optional motions, and aliases.",
    )
    p_build.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_ss = sub.add_parser(
        "search-structure",
        parents=[home_parent],
        help="Search anatomical structures (zh/en/ja + fitness aliases).",
    )
    p_ss.add_argument("--query", "-q", required=True, help="Search text.")
    p_ss.add_argument("--limit", type=int, default=15, help="Max results.")
    p_ss.add_argument("--side", choices=["left", "right", "midline"], default=None, help="Filter by side.")
    p_ss.add_argument("--system", default=None, help="Filter by system id.")
    p_ss.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_sm = sub.add_parser(
        "search-motion",
        parents=[home_parent],
        help="Search installed muscle-motion cases (zh/en/ja).",
    )
    p_sm.add_argument("--query", "-q", default="", help="Search text.")
    p_sm.add_argument("--limit", type=int, default=15, help="Max results.")
    p_sm.add_argument("--category", default=None, help="Filter by category.")
    p_sm.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_mf = sub.add_parser(
        "motion-forces",
        parents=[home_parent],
        help="Read cached muscle forces and joint torques for a motion case (requires --with-motion).",
    )
    p_mf.add_argument("--case", required=True, dest="case_id", help="Motion case ID.")
    p_mf.add_argument("--phase", type=float, default=None, help="Normalized phase 0..1 (omit for start/mid/peak).")
    p_mf.add_argument("--top", type=int, default=10, help="Top N active muscles and torques.")
    p_mf.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_serve = sub.add_parser(
        "serve",
        parents=[home_parent],
        help="Ensure the local BodyVista + Director Bridge server is running.",
    )
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port (default {DEFAULT_PORT}).")
    p_serve.add_argument("--background", action="store_true", help="Start in background if not running.")
    p_serve.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_direct = sub.add_parser(
        "direct",
        parents=[home_parent],
        help="Push a SceneSpec to the live Director Bridge.",
    )
    p_direct.add_argument("--spec-file", default=None, help="Path to SceneSpec JSON file.")
    p_direct.add_argument("--spec", default=None, help="Inline SceneSpec JSON string.")
    p_direct.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port (default {DEFAULT_PORT}).")

    p_render = sub.add_parser(
        "render",
        parents=[home_parent],
        help="Render SceneSpec(s) to PNG via headless Chrome/Edge/Chromium.",
    )
    p_render.add_argument("--spec-file", default=None, help="Path to single SceneSpec JSON file.")
    p_render.add_argument("--spec", default=None, help="Inline SceneSpec JSON string.")
    p_render.add_argument("--out", default=None, help="Output PNG path for single spec.")
    p_render.add_argument("--specs-file", default=None, help="Path to JSON array of SceneSpecs (or [{name, spec}]).")
    p_render.add_argument("--out-dir", default=None, help="Output directory for --specs-file.")
    p_render.add_argument("--width", type=int, default=1280, help="Viewport width (default 1280).")
    p_render.add_argument("--height", type=int, default=800, help="Viewport height (default 800).")
    p_render.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port (default {DEFAULT_PORT}).")
    p_render.add_argument("--timeout", type=int, default=120000, help="Timeout in ms (default 120000).")

    sub.add_parser("_render_worker", help=argparse.SUPPRESS)

    args = parser.parse_args(argv)
    paths = HomePaths.from_home(resolve_home(getattr(args, "home", None)))

    try:
        if args.command == "build-index":
            counts = build_index(paths)
            if args.as_json:
                print(json.dumps(counts, ensure_ascii=False, indent=2))
            else:
                motion_note = (
                    f"{counts['motions']} motions"
                    if counts["motion_pack_installed"]
                    else "0 motions (optional motion pack not installed; run setup.py --with-motion to enable)"
                )
                print(
                    f"Indexed {counts['structures']} structures, {motion_note}, "
                    f"{counts['structure_aliases']} structure aliases, {counts['lift_aliases']} lift aliases "
                    f"into {counts['db_path']}"
                )
            return 0

        if args.command == "search-structure":
            res = search_structure(paths, args.query, limit=args.limit, side=args.side, system=args.system)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                if not res:
                    print("No structures found.")
                for item in res:
                    print(
                        f"{item['id']} | {item['name_zh']} ({item['name_en']}) "
                        f"[{item['side']}] [{item['systems_zh']}] [{','.join(item['regions'])}]"
                    )
            return 0

        if args.command == "search-motion":
            res = search_motion(paths, args.query, limit=args.limit, category=args.category)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                if not res:
                    if not paths.motion_catalog_path.is_file():
                        print(
                            "No motions indexed (optional offline motion pack not installed; "
                            "run `python scripts/setup.py --with-motion` to install 100 verified cases)."
                        )
                    else:
                        print("No motions found.")
                for item in res:
                    load = f" ({item['load_kg']}kg)" if item["load_kg"] else ""
                    print(
                        f"{item['id']} | [{item['category']}] {item['label_zh']} / {item['label_en']}{load} "
                        f"| {item['frames']} frames ({item['duration_s']}s) | primary={item['primary_muscle']}"
                    )
            return 0

        if args.command == "motion-forces":
            res = motion_forces(paths, args.case_id, phase=args.phase, top=args.top)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"Case: {res['case_id']} — {res['label_zh']} ({res['label_en']}) [{res['category']}]")
                print(
                    f"Frames: {res['total_frames']}, Duration: {res['duration_s']}s, "
                    f"Primary: {res['primary_muscle']} ({res['primary_muscle_zh']})"
                )
                print("\nTop dynamic muscles (delta N across motion):")
                for m in res["top_dynamic_muscles"]:
                    print(
                        f"  {m['name']:24s} {m['label_zh']:18s} delta={m['delta_force_n']:7.2f} N "
                        f"({m['min_force_n']}..{m['max_force_n']} N, peak@{m['peak_phase']})"
                    )
                snaps = {"snapshot": res["snapshot"]} if "snapshot" in res else res.get("phases", {})
                for label, snap in snaps.items():
                    print(
                        f"\nPhase [{label}] (phase={snap['phase']}, t={snap['time_s']}s, frame={snap['frame_index']}):"
                    )
                    for m in snap["top_muscles"]:
                        print(
                            f"  {m['name']:24s} {m['label_zh']:18s} "
                            f"force={m['force_n']:7.2f} N  act={m['activation']:.3f}"
                        )
            return 0

        if args.command == "serve":
            res = cmd_serve(paths, port=args.port, background=args.background)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.command == "direct":
            spec = _load_spec_from_args(args.spec, args.spec_file)
            res = cmd_direct(spec, port=args.port)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.command == "render":
            specs: list[dict[str, Any]] = []
            out_paths: list[Path] = []
            if args.specs_file:
                if not args.out_dir:
                    raise ValueError("--out-dir is required when using --specs-file")
                raw_list = json.loads(Path(args.specs_file).read_text(encoding="utf-8"))
                if not isinstance(raw_list, list):
                    raise ValueError("--specs-file must contain a JSON array")
                out_dir = Path(args.out_dir)
                for idx, entry in enumerate(raw_list):
                    if isinstance(entry, dict) and "spec" in entry:
                        name = str(entry.get("name") or f"scene_{idx+1:02d}")
                        if not name.endswith(".png"):
                            name += ".png"
                        specs.append(entry["spec"])
                        out_paths.append(out_dir / name)
                    else:
                        specs.append(entry)
                        out_paths.append(out_dir / f"scene_{idx+1:02d}.png")
            else:
                if not args.out:
                    raise ValueError("--out is required for single-spec render")
                specs.append(_load_spec_from_args(args.spec, args.spec_file))
                out_paths.append(Path(args.out))

            res = cmd_render(
                paths=paths,
                specs=specs,
                out_paths=out_paths,
                port=args.port,
                width=args.width,
                height=args.height,
                timeout_ms=args.timeout,
            )
            print(json.dumps(res if args.specs_file else res[0], ensure_ascii=False, indent=2))
            return 0

        if args.command == "_render_worker":
            payload = json.loads(sys.stdin.read())
            worker_paths = HomePaths.from_home(resolve_home(payload.get("home")))
            res = _render_with_playwright_inproc(
                paths=worker_paths,
                specs=payload["specs"],
                out_paths=[Path(p) for p in payload["out_paths"]],
                port=int(payload["port"]),
                width=int(payload["width"]),
                height=int(payload["height"]),
                timeout_ms=int(payload["timeout_ms"]),
            )
            print(json.dumps(res, ensure_ascii=False))
            return 0

        return 1
    except GracefulCLIError as exc:
        print(json.dumps(exc.payload, ensure_ascii=False, indent=2))
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
