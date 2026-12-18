#!/usr/bin/env python3
"""Idempotent cross-platform installer for Anatomy Director Skill + upstream BodyVista.

Default mode (~30-60s, no 600 MB motion pack download):
  1. Verifies git, node, npm, and Python 3.
  2. Clones/checks out FreedomIntelligence/BodyVista at the verified pinned commit.
  3. Applies patches/bodyvista-hooks.patch idempotently.
  4. Copies overlay/ files into the target BodyVista workspace.
  5. Creates <target>/.venv and installs playwright (without forcing a 300 MB browser download).
  6. Runs `npm ci` + `npm run build` to build dist/.
  7. Builds the local SQLite FTS5 index for all 2,900 anatomical structures + aliases.

Optional motion mode (--with-motion):
  Also downloads and verifies the 100-case offline muscle-motion pack (~600 MB)
  via upstream `tools/install-motion-lab.py --download` and `--check`.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import shutil
import stat
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import Any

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

SKILL_ROOT = Path(__file__).resolve().parents[1]
PATCH_PATH = SKILL_ROOT / "patches" / "bodyvista-hooks.patch"
OVERLAY_DIR = SKILL_ROOT / "overlay"

DEFAULT_UPSTREAM_URL = "https://github.com/FreedomIntelligence/BodyVista.git"
DEFAULT_UPSTREAM_REF = "166c94b5f80bf371cba0295467427ed8c14edddf"


def log(msg: str, *, quiet: bool = False) -> None:
    if not quiet:
        print(msg, file=sys.stderr, flush=True)


def run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
    capture: bool = True,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=capture,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Command failed (exit {proc.returncode}): {' '.join(cmd)}\n{detail}")
    return proc


def check_toolchain(*, skip_build: bool) -> dict[str, str]:
    if sys.version_info < (3, 9):
        raise RuntimeError(f"Python 3.9+ is required; found {sys.version}")

    git_bin = shutil.which("git")
    if not git_bin:
        raise RuntimeError("`git` was not found on PATH. Install Git first.")
    git_ver = run_cmd([git_bin, "--version"]).stdout.strip()

    info: dict[str, str] = {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "git": git_ver,
    }

    if not skip_build:
        node_bin = shutil.which("node")
        npm_bin = shutil.which("npm")
        if not node_bin or not npm_bin:
            raise RuntimeError(
                "`node` and `npm` are required to build BodyVista dist/ (Node.js 22.12+ recommended). "
                "Install Node.js or pass --skip-build if dist/ is already built."
            )
        info["node"] = run_cmd([node_bin, "--version"]).stdout.strip()
        info["npm"] = run_cmd([npm_bin, "--version"]).stdout.strip()
        info["npm_bin"] = npm_bin

    info["git_bin"] = git_bin
    return info


def ensure_upstream_repo(
    target: Path,
    *,
    git_bin: str,
    upstream_url: str,
    upstream_ref: str,
    quiet: bool = False,
) -> str:
    git_dir = target / ".git"
    if not git_dir.exists():
        log(f"[1/6] Cloning upstream BodyVista ({upstream_ref[:12]}) into {target} ...", quiet=quiet)
        target.mkdir(parents=True, exist_ok=True)
        run_cmd([git_bin, "init"], cwd=target)
        run_cmd([git_bin, "remote", "add", "origin", upstream_url], cwd=target)
        shallow = run_cmd([git_bin, "fetch", "--depth", "1", "origin", upstream_ref], cwd=target, check=False)
        if shallow.returncode == 0:
            run_cmd([git_bin, "checkout", "-B", "anatomy-director", "FETCH_HEAD"], cwd=target)
            return "cloned_shallow"
        # Fallback to full fetch when remote does not support direct shallow SHA fetch
        log("      Shallow SHA fetch unsupported by remote; falling back to full fetch ...", quiet=quiet)
        run_cmd([git_bin, "fetch", "origin"], cwd=target)
        run_cmd([git_bin, "checkout", "-B", "anatomy-director", upstream_ref], cwd=target)
        return "cloned_full"

    head = run_cmd([git_bin, "rev-parse", "HEAD"], cwd=target, check=False).stdout.strip()
    if head.startswith(upstream_ref) or upstream_ref.startswith(head):
        log(f"[1/6] Upstream repo already at pinned commit {head[:12]}.", quiet=quiet)
        return "already_at_pinned_ref"

    # Existing repo at different commit: check if hooks are already applied
    log(f"[1/6] Existing git repo at {head[:12]} (target ref {upstream_ref[:12]}); fetching ref ...", quiet=quiet)
    fetch = run_cmd([git_bin, "fetch", "--depth", "1", "origin", upstream_ref], cwd=target, check=False)
    if fetch.returncode != 0:
        run_cmd([git_bin, "fetch", "origin"], cwd=target)
        run_cmd([git_bin, "checkout", "-B", "anatomy-director", upstream_ref], cwd=target)
    else:
        run_cmd([git_bin, "checkout", "-B", "anatomy-director", "FETCH_HEAD"], cwd=target)
    return "checked_out_ref"


def _hooks_already_present(target: Path) -> bool:
    main_js = target / "src" / "main.js"
    mw_js = target / "src" / "muscle-workspace.js"
    if not main_js.is_file() or not mw_js.is_file():
        return False
    main_text = main_js.read_text(encoding="utf-8", errors="replace")
    mw_text = mw_js.read_text(encoding="utf-8", errors="replace")
    return (
        "installDirector" in main_text
        and "director?.reapplyMaterials()" in main_text
        and "return { applyLocation }" in mw_text
    )


def ensure_git_exclude_venv(target: Path) -> None:
    exclude = target / ".git" / "info" / "exclude"
    if not exclude.parent.is_dir():
        return
    existing = exclude.read_text(encoding="utf-8", errors="replace") if exclude.is_file() else ""
    lines = {line.strip() for line in existing.splitlines()}
    if ".venv/" not in lines:
        with exclude.open("a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write(".venv/\n")


def apply_hooks_patch(target: Path, *, git_bin: str, quiet: bool = False) -> str:
    if not PATCH_PATH.is_file():
        raise FileNotFoundError(f"Missing patch file: {PATCH_PATH}")

    ensure_git_exclude_venv(target)

    if _hooks_already_present(target):
        log("[2/6] BodyVista director hooks already applied; skipping patch.", quiet=quiet)
        return "already_applied"

    check = run_cmd([git_bin, "apply", "--check", str(PATCH_PATH)], cwd=target, check=False)
    if check.returncode != 0:
        # Double-check reverse patch (in case only part of file matched)
        rev = run_cmd([git_bin, "apply", "--reverse", "--check", str(PATCH_PATH)], cwd=target, check=False)
        if rev.returncode == 0:
            log("[2/6] Patch already applied cleanly.", quiet=quiet)
            return "already_applied"
        raise RuntimeError(
            f"Patch failed `git apply --check` against {target}.\n"
            f"Details:\n{(check.stderr or check.stdout).strip()}\n"
            f"If you are using a newer BodyVista commit, follow the Manual / Agent Self-Healing Hook Guide in "
            f"{SKILL_ROOT / 'SETUP.md'} to wire the 3 hook points manually."
        )

    run_cmd([git_bin, "apply", str(PATCH_PATH)], cwd=target)
    log("[2/6] Applied patches/bodyvista-hooks.patch cleanly.", quiet=quiet)
    return "applied"


def copy_overlay(target: Path, *, force: bool = False, quiet: bool = False) -> dict[str, Any]:
    if not OVERLAY_DIR.is_dir():
        raise FileNotFoundError(f"Missing overlay directory: {OVERLAY_DIR}")

    copied: list[str] = []
    skipped: list[str] = []
    for src in sorted(OVERLAY_DIR.rglob("*")):
        if src.is_dir():
            continue
        if "__pycache__" in src.parts or src.suffix == ".pyc":
            continue
        rel = src.relative_to(OVERLAY_DIR)
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_file() and not force and filecmp.cmp(src, dst, shallow=False):
            skipped.append(rel.as_posix())
            continue
        shutil.copy2(src, dst)
        if os.name != "nt" and dst.suffix == ".py":
            mode = dst.stat().st_mode
            dst.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        copied.append(rel.as_posix())

    log(f"[3/6] Overlay synced ({len(copied)} copied, {len(skipped)} unchanged).", quiet=quiet)
    return {"copied": copied, "unchanged": skipped}


def _select_venv_base_python() -> str:
    """Pick a standard wheel-compatible Python for .venv (avoids MSYS2/MinGW Python on Windows if standard CPython exists)."""
    plat = sysconfig.get_platform().lower()
    if os.name != "nt" or "mingw" not in plat:
        return sys.executable

    candidates: list[str] = []
    py_launcher = shutil.which("py")
    if py_launcher:
        res = run_cmd([py_launcher, "-3", "-c", "import sys; print(sys.executable)"], check=False)
        if res.returncode == 0 and res.stdout.strip():
            candidates.append(res.stdout.strip())

    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory or "windowsapps" in directory.lower():
            continue
        for name in ("python.exe", "python3.exe"):
            p = Path(directory) / name
            if p.is_file():
                candidates.append(str(p))

    seen: set[str] = set()
    for cand in candidates:
        key = str(Path(cand).resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        probe = run_cmd(
            [cand, "-c", "import sysconfig, venv, ensurepip; print(sysconfig.get_platform())"],
            check=False,
        )
        if probe.returncode == 0:
            cplat = probe.stdout.strip().lower()
            if "win" in cplat and "mingw" not in cplat:
                return cand
    return sys.executable


def _find_venv_python(venv_dir: Path) -> Path | None:
    for rel in (
        Path("Scripts") / "python.exe",
        Path("bin") / "python",
        Path("bin") / "python.exe",
    ):
        cand = venv_dir / rel
        if cand.is_file():
            return cand
    return None


def detect_local_browsers() -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(channel: str, path: Path) -> None:
        if path.is_file():
            key = str(path.resolve()).lower() if os.name == "nt" else str(path.resolve())
            if key not in seen:
                seen.add(key)
                found.append({"channel": channel, "path": str(path)})

    if os.name == "nt":
        roots = [
            os.environ.get("PROGRAMFILES", ""),
            os.environ.get("PROGRAMFILES(X86)", ""),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        for r in roots:
            if not r:
                continue
            base = Path(r)
            add("chrome", base / "Google" / "Chrome" / "Application" / "chrome.exe")
            add("msedge", base / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    elif sys.platform == "darwin":
        add("chrome", Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
        add("msedge", Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"))
        add("chromium", Path("/Applications/Chromium.app/Contents/MacOS/Chromium"))
    else:
        for channel, names in (
            ("chrome", ("google-chrome", "google-chrome-stable")),
            ("msedge", ("microsoft-edge", "microsoft-edge-stable")),
            ("chromium", ("chromium", "chromium-browser")),
        ):
            for name in names:
                exe = shutil.which(name)
                if exe:
                    add(channel, Path(exe))

    return found


def setup_playwright_venv(target: Path, *, quiet: bool = False) -> dict[str, Any]:
    venv_dir = target / ".venv"
    browsers = detect_local_browsers()
    base_py = _select_venv_base_python()
    venv_py = _find_venv_python(venv_dir)

    if venv_py is None:
        log(f"[4/6] Creating {venv_dir} using {base_py} ...", quiet=quiet)
        create = run_cmd([base_py, "-m", "venv", str(venv_dir)], check=False)
        if create.returncode != 0:
            return {
                "installed": False,
                "venv_dir": str(venv_dir),
                "base_python": base_py,
                "detected_browsers": browsers,
                "warning": f"Failed to create .venv: {(create.stderr or create.stdout).strip()}",
            }
        venv_py = _find_venv_python(venv_dir)

    if venv_py is None:
        return {
            "installed": False,
            "venv_dir": str(venv_dir),
            "base_python": base_py,
            "detected_browsers": browsers,
            "warning": "Virtualenv was created but Python executable could not be located inside .venv.",
        }

    # Check if playwright is already installed in .venv
    has_pw = run_cmd([str(venv_py), "-c", "import playwright"], check=False).returncode == 0
    if has_pw:
        log(f"[4/6] Playwright already installed in {venv_py}.", quiet=quiet)
    else:
        log(f"[4/6] Installing playwright into {venv_dir} ...", quiet=quiet)
        pip_res = run_cmd(
            [str(venv_py), "-m", "pip", "install", "--disable-pip-version-check", "playwright"],
            check=False,
        )
        if pip_res.returncode != 0:
            return {
                "installed": False,
                "venv_dir": str(venv_dir),
                "venv_python": str(venv_py),
                "base_python": base_py,
                "detected_browsers": browsers,
                "warning": (
                    "Could not install playwright into .venv (offline or wheel unavailable). "
                    "Static search/serve/direct still work; install playwright later for headless PNG rendering. "
                    f"Details: {(pip_res.stderr or pip_res.stdout).strip()[:400]}"
                ),
            }

    if browsers:
        names = ", ".join(b["channel"] for b in browsers)
        log(f"      Detected local browser channel(s): {names} (no Chromium download needed).", quiet=quiet)
    else:
        log(
            "      No local Chrome/Edge detected. Install Chrome/Edge or run "
            f"`\"{venv_py}\" -m playwright install chromium` for headless PNG rendering.",
            quiet=quiet,
        )

    return {
        "installed": True,
        "venv_dir": str(venv_dir),
        "venv_python": str(venv_py),
        "base_python": base_py,
        "detected_browsers": browsers,
    }


def build_frontend(target: Path, *, npm_bin: str, quiet: bool = False) -> dict[str, Any]:
    ran_npm_ci = False
    if not (target / "node_modules").is_dir():
        log("[5/6] Installing Node dependencies (`npm ci`) ...", quiet=quiet)
        run_cmd([npm_bin, "ci"], cwd=target)
        ran_npm_ci = True
    else:
        log("[5/6] node_modules/ present; running `npm run build` ...", quiet=quiet)

    run_cmd([npm_bin, "run", "build"], cwd=target)
    dist_index = target / "dist" / "index.html"
    if not dist_index.is_file():
        raise RuntimeError(f"Vite build succeeded but {dist_index} was not created.")
    return {"ran_npm_ci": ran_npm_ci, "dist_ready": True}


def install_motion_pack(target: Path, *, quiet: bool = False) -> dict[str, Any]:
    installer = target / "tools" / "install-motion-lab.py"
    if not installer.is_file():
        raise FileNotFoundError(f"Upstream motion installer not found at {installer}")
    log("[+] Installing optional 100-case offline muscle-motion pack (~600 MB) ...", quiet=quiet)
    run_cmd([sys.executable, "-B", "-X", "utf8", str(installer), "--download"], cwd=target)
    check = run_cmd([sys.executable, "-B", "-X", "utf8", str(installer), "--check"], cwd=target)
    try:
        parsed = json.loads(check.stdout)
    except Exception:
        parsed = {"raw": check.stdout.strip()}
    return {"installed": True, "check": parsed}


def run_build_index(target: Path, *, quiet: bool = False) -> dict[str, Any]:
    tool = target / "scripts" / "anatomy_tool.py"
    log("[6/6] Building SQLite FTS5 anatomy index ...", quiet=quiet)
    res = run_cmd(
        [sys.executable, "-X", "utf8", str(tool), "--home", str(target), "build-index", "--json"],
        cwd=target,
    )
    return json.loads(res.stdout)


def default_target() -> Path:
    env_home = os.environ.get("BODYVISTA_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.home() / ".bodyvista-agent").resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="setup.py",
        description="Install and wire upstream BodyVista with the Anatomy Director Skill overlay.",
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=None,
        help="Target directory for BodyVista workspace (default: $BODYVISTA_HOME or ~/.bodyvista-agent).",
    )
    parser.add_argument(
        "--upstream-url",
        default=DEFAULT_UPSTREAM_URL,
        help=f"Upstream BodyVista Git URL (default: {DEFAULT_UPSTREAM_URL}).",
    )
    parser.add_argument(
        "--upstream-ref",
        default=DEFAULT_UPSTREAM_REF,
        help=f"Pinned upstream BodyVista commit SHA (default: {DEFAULT_UPSTREAM_REF}).",
    )
    parser.add_argument(
        "--with-motion",
        action="store_true",
        help="Also download & verify the optional 100-case offline muscle-motion pack (~600 MB).",
    )
    parser.add_argument(
        "--skip-playwright",
        action="store_true",
        help="Skip creating .venv and installing playwright (headless PNG render disabled).",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Skip `npm ci` and `npm run build`.",
    )
    parser.add_argument(
        "--force-overlay",
        action="store_true",
        help="Overwrite overlay files in target even if unchanged.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit only the final JSON summary on stdout.",
    )
    args = parser.parse_args(argv)

    target = (args.target.expanduser().resolve() if args.target else default_target())

    toolchain = check_toolchain(skip_build=args.skip_build)
    repo_status = ensure_upstream_repo(
        target,
        git_bin=toolchain["git_bin"],
        upstream_url=args.upstream_url,
        upstream_ref=args.upstream_ref,
        quiet=args.as_json,
    )
    patch_status = apply_hooks_patch(target, git_bin=toolchain["git_bin"], quiet=args.as_json)
    overlay_status = copy_overlay(target, force=args.force_overlay, quiet=args.as_json)

    if args.skip_playwright:
        pw_status: dict[str, Any] = {"skipped": True, "installed": False, "detected_browsers": detect_local_browsers()}
    else:
        pw_status = setup_playwright_venv(target, quiet=args.as_json)

    if args.skip_build:
        build_status: dict[str, Any] = {
            "skipped": True,
            "dist_ready": (target / "dist" / "index.html").is_file(),
        }
    else:
        build_status = build_frontend(target, npm_bin=toolchain["npm_bin"], quiet=args.as_json)

    if args.with_motion:
        motion_status: dict[str, Any] = install_motion_pack(target, quiet=args.as_json)
    else:
        motion_status = {
            "installed": (target / "experiments" / "body-lab" / "motion-cache" / "catalog.json").is_file(),
            "optional_hint": f'Run `python "{Path(__file__).resolve()}" --target "{target}" --with-motion` to add 100 offline muscle-motion cases (~600 MB).',
        }

    index_status = run_build_index(target, quiet=args.as_json)

    summary = {
        "ok": True,
        "target": str(target),
        "upstream_url": args.upstream_url,
        "upstream_ref": args.upstream_ref,
        "repo_status": repo_status,
        "patch_status": patch_status,
        "overlay": {
            "copied_count": len(overlay_status["copied"]),
            "unchanged_count": len(overlay_status["unchanged"]),
        },
        "playwright": pw_status,
        "build": build_status,
        "motion_pack": motion_status,
        "index": index_status,
        "next_commands": {
            "set_env_posix": f'export BODYVISTA_HOME="{target}"',
            "set_env_powershell": f'$env:BODYVISTA_HOME = "{target}"',
            "serve": f'python "{target / "scripts" / "anatomy_tool.py"}" serve --port 4173 --background',
            "search": f'python "{target / "scripts" / "anatomy_tool.py"}" search-structure --query 梨状肌 --side left --json',
        },
    }

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
