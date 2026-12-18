#!/usr/bin/env python3
"""Unified local HTTP + WebSocket/SSE server for BodyVista + Agent Director Bridge.

Serves on a single local port (default http://127.0.0.1:4173):
  - Built BodyVista static site from <home>/dist/
  - Optional Offline Muscle-Motion replay workspace (/experiments/body-lab/* + /src/vendor/*)
  - Non-invasive Director iframe bridge (/director/motion-bridge.js, /director/motion-clean.css)
  - Director Bridge API:
      GET  /api/health
      GET  /api/state
      POST /api/direct
      GET  /api/events   (SSE live updates)
      GET  /ws           (RFC 6455 WebSocket live updates)
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import mimetypes
import os
import queue
import re
import socket
import struct
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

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

WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".glb": "model/gltf-binary",
    ".bin": "application/octet-stream",
    ".gz": "application/octet-stream",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

MOTION_CACHE_JSON_RE = re.compile(r"^/experiments/body-lab/motion-cache/([a-f0-9]{64})\.json(\.gz)?$")


def resolve_home(cli_home: str | None = None) -> Path:
    """Resolve BodyVista home: --home -> BODYVISTA_HOME -> script parent (if catalog.json) -> ~/.bodyvista-agent."""
    if cli_home:
        return Path(cli_home).expanduser().resolve()
    env_home = os.environ.get("BODYVISTA_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    script_parent = Path(__file__).resolve().parents[1]
    if (script_parent / "catalog.json").is_file():
        return script_parent
    return (Path.home() / ".bodyvista-agent").resolve()


def ws_encode_text(text: str) -> bytes:
    payload = text.encode("utf-8")
    length = len(payload)
    if length < 126:
        header = bytes([0x81, length])
    elif length < 65536:
        header = struct.pack("!BBH", 0x81, 126, length)
    else:
        header = struct.pack("!BBQ", 0x81, 127, length)
    return header + payload


def ws_encode_pong(payload: bytes) -> bytes:
    length = len(payload)
    if length < 126:
        header = bytes([0x8A, length])
    else:
        header = struct.pack("!BBH", 0x8A, 126, length)
    return header + payload


def _recv_exact(sock: socket.socket, n: int) -> bytes | None:
    chunks = bytearray()
    while len(chunks) < n:
        try:
            chunk = sock.recv(n - len(chunks))
        except (OSError, TimeoutError):
            return None
        if not chunk:
            return None
        chunks.extend(chunk)
    return bytes(chunks)


def ws_read_frame(sock: socket.socket) -> tuple[int, bytes] | None:
    head = _recv_exact(sock, 2)
    if not head:
        return None
    b1, b2 = head[0], head[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        ext = _recv_exact(sock, 2)
        if not ext:
            return None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = _recv_exact(sock, 8)
        if not ext:
            return None
        length = struct.unpack("!Q", ext)[0]
    if length > 4 * 1024 * 1024:
        return None
    mask_key = _recv_exact(sock, 4) if masked else b""
    if masked and not mask_key:
        return None
    payload = _recv_exact(sock, length) if length else b""
    if payload is None:
        return None
    if masked:
        payload = bytes(payload[i] ^ mask_key[i & 3] for i in range(len(payload)))
    return opcode, payload


class DirectorHub:
    """Thread-safe registry of live WebSocket and SSE browser tabs + latest SceneSpec state."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ws_clients: dict[int, tuple[socket.socket, threading.Lock]] = {}
        self._sse_clients: dict[int, queue.Queue[str]] = {}
        self._next_id = 1
        self.last_spec: dict[str, Any] | None = None
        self.last_spec_at: float | None = None
        self.last_client_state: dict[str, Any] | None = None
        self.last_client_state_at: float | None = None

    def register_ws(self, sock: socket.socket) -> int:
        with self._lock:
            cid = self._next_id
            self._next_id += 1
            self._ws_clients[cid] = (sock, threading.Lock())
            return cid

    def unregister_ws(self, cid: int) -> None:
        with self._lock:
            self._ws_clients.pop(cid, None)

    def register_sse(self) -> tuple[int, queue.Queue[str]]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._lock:
            cid = self._next_id
            self._next_id += 1
            self._sse_clients[cid] = q
            return cid, q

    def unregister_sse(self, cid: int) -> None:
        with self._lock:
            self._sse_clients.pop(cid, None)

    def update_client_state(self, state: dict[str, Any]) -> None:
        with self._lock:
            self.last_client_state = state
            self.last_client_state_at = time.time()

    def counts(self) -> dict[str, int]:
        with self._lock:
            ws_n = len(self._ws_clients)
            sse_n = len(self._sse_clients)
        return {"live_clients": ws_n + sse_n, "ws_clients": ws_n, "sse_clients": sse_n}

    def broadcast_spec(self, spec: dict[str, Any]) -> dict[str, int]:
        now = time.time()
        msg = json.dumps({"type": "direct", "spec": spec, "timestamp": now}, ensure_ascii=False)
        frame = ws_encode_text(msg)

        with self._lock:
            self.last_spec = spec
            self.last_spec_at = now
            ws_snapshot = list(self._ws_clients.items())
            sse_snapshot = list(self._sse_clients.items())

        dead_ws: list[int] = []
        sent_ws = 0
        for cid, (sock, slock) in ws_snapshot:
            try:
                with slock:
                    sock.sendall(frame)
                sent_ws += 1
            except OSError:
                dead_ws.append(cid)
        for cid in dead_ws:
            self.unregister_ws(cid)

        sent_sse = 0
        for cid, q in sse_snapshot:
            try:
                q.put_nowait(msg)
                sent_sse += 1
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(msg)
                    sent_sse += 1
                except Exception:
                    pass

        return {
            "live_clients": sent_ws + sent_sse,
            "ws_clients": sent_ws,
            "sse_clients": sent_sse,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            ws_n = len(self._ws_clients)
            sse_n = len(self._sse_clients)
            return {
                "live_clients": ws_n + sse_n,
                "ws_clients": ws_n,
                "sse_clients": sse_n,
                "last_spec": self.last_spec,
                "last_spec_at": self.last_spec_at,
                "client_state": self.last_client_state,
                "client_state_at": self.last_client_state_at,
            }


def safe_subpath(root: Path, rel: str) -> Path | None:
    clean = rel.lstrip("/")
    if not clean or ".." in Path(clean).parts:
        return None
    root_resolved = root.resolve()
    target = (root_resolved / clean).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError:
        return None
    return target


def mime_for(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in MIME_TYPES:
        return MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


class DirectorHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        repo_root: Path,
        quiet: bool = False,
    ) -> None:
        self.hub = DirectorHub()
        self.repo_root = repo_root.resolve()
        self.dist_dir = self.repo_root / "dist"
        self.body_lab_dir = self.repo_root / "experiments" / "body-lab"
        self.vendor_dir = self.repo_root / "src" / "vendor"
        candidate_director = self.repo_root / "src" / "director"
        if candidate_director.is_dir():
            self.director_src_dir = candidate_director
        else:
            self.director_src_dir = Path(__file__).resolve().parents[1] / "src" / "director"
        self.quiet = quiet
        super().__init__(server_address, handler_cls)

    def offline_motion_ready(self) -> bool:
        return all(
            (self.body_lab_dir / p).is_file()
            for p in ("motion-cache/catalog.json", "atlas-muscles.bin", "geometry/bone-volumes.bin")
        )


class DirectorHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "BodyVistaDirector/1"

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.server, "quiet", False):
            return
        sys.stderr.write(f"[director] {self.address_string()} - {format % args}\n")

    def send_bytes(
        self,
        status: int,
        data: bytes,
        content_type: str,
        *,
        head: bool = False,
        cache_control: str = "no-cache",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if not head and data:
            self.wfile.write(data)

    def send_json(self, status: int, obj: Any, *, head: bool = False) -> None:
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_bytes(status, raw, "application/json; charset=utf-8", head=head)

    def send_file(self, target: Path, *, head: bool = False, cache_control: str = "no-cache") -> None:
        size = target.stat().st_size
        start, end = 0, size - 1
        range_hdr = self.headers.get("Range")
        if range_hdr:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_hdr.strip())
            if m and any(m.groups()):
                first, last = m.groups()
                start = int(first) if first else max(0, size - int(last))
                end = min(end, int(last)) if first and last else end
            else:
                start = size
            if start > end or start < 0:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        status = HTTPStatus.PARTIAL_CONTENT if range_hdr else HTTPStatus.OK
        remaining = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", mime_for(target))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(remaining))
        if range_hdr:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if not head:
            with target.open("rb") as fh:
                fh.seek(start)
                try:
                    while remaining > 0:
                        chunk = fh.read(min(remaining, 128 * 1024))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return

    def handle_websocket(self) -> None:
        key = self.headers.get("Sec-WebSocket-Key")
        if not key or self.headers.get("Upgrade", "").lower() != "websocket":
            self.send_json(400, {"error": "Invalid WebSocket upgrade request"})
            return
        accept = base64.b64encode(hashlib.sha1((key.strip() + WS_MAGIC).encode("ascii")).digest()).decode("ascii")
        self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()

        sock: socket.socket = self.connection
        srv: DirectorHTTPServer = self.server  # type: ignore[assignment]
        hub = srv.hub
        cid = hub.register_ws(sock)
        self.close_connection = True
        try:
            sock.settimeout(None)
            while True:
                frame = ws_read_frame(sock)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:  # close
                    break
                if opcode == 0x9:  # ping
                    try:
                        sock.sendall(ws_encode_pong(payload))
                    except OSError:
                        break
                elif opcode == 0x1:  # text
                    try:
                        msg = json.loads(payload.decode("utf-8"))
                        if isinstance(msg, dict) and isinstance(msg.get("state"), dict):
                            hub.update_client_state(msg["state"])
                    except Exception:
                        pass
        finally:
            hub.unregister_ws(cid)

    def handle_sse(self) -> None:
        srv: DirectorHTTPServer = self.server  # type: ignore[assignment]
        hub = srv.hub
        cid, q = hub.register_sse()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=20.0)
                    self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            hub.unregister_sse(cid)

    def do_HEAD(self) -> None:
        self._serve_get(head=True)

    def do_GET(self) -> None:
        self._serve_get(head=False)

    def _serve_get(self, *, head: bool) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        srv: DirectorHTTPServer = self.server  # type: ignore[assignment]
        hub = srv.hub

        # Director Bridge endpoints
        if path == "/ws" and not head:
            return self.handle_websocket()
        if path == "/api/events" and not head:
            return self.handle_sse()
        if path == "/api/health":
            return self.send_json(
                200,
                {
                    "ok": True,
                    "home": str(srv.repo_root),
                    "port": srv.server_port,
                    "dist_ready": (srv.dist_dir / "index.html").is_file(),
                    "offline_motion_ready": srv.offline_motion_ready(),
                    "has_last_spec": hub.last_spec is not None,
                    **hub.counts(),
                },
                head=head,
            )
        if path == "/api/state":
            return self.send_json(200, hub.snapshot(), head=head)

        # Director iframe bridge assets
        if path == "/director/motion-bridge.js":
            target = srv.director_src_dir / "motion-bridge.js"
            return self.send_file(target, head=head) if target.is_file() else self.send_json(404, {"error": "Not found"}, head=head)
        if path == "/director/motion-clean.css":
            target = srv.director_src_dir / "motion-clean.css"
            return self.send_file(target, head=head) if target.is_file() else self.send_json(404, {"error": "Not found"}, head=head)

        # Offline Muscle-Motion player & assets
        if path in ("/experiments/body-lab", "/experiments/body-lab/", "/experiments/body-lab/index.html"):
            opts = [(k, v) for k, v in parse_qsl(parsed.query) if k in ("case", "demo", "lang")]
            loc = "/?workspace=muscle-motion" + ("&" + urlencode(opts) if opts else "")
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", loc)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/experiments/body-lab/player.html":
            index_file = srv.body_lab_dir / "index.html"
            if not index_file.is_file():
                return self.send_json(404, {"error": "experiments/body-lab/index.html not found"}, head=head)
            html = index_file.read_text(encoding="utf-8")
            inject = (
                "<head>\n"
                '  <meta name="bodyvista-mode" content="replay" />\n'
                '  <link rel="stylesheet" href="/director/motion-clean.css" />\n'
                '  <script type="module" src="/director/motion-bridge.js"></script>'
            )
            html = html.replace("<head>", inject, 1)
            return self.send_bytes(200, html.encode("utf-8"), "text/html; charset=utf-8", head=head)

        m_cache = MOTION_CACHE_JSON_RE.fullmatch(path)
        if m_cache:
            sha = m_cache.group(1)
            wants_raw_gz = bool(m_cache.group(2))
            gz_target = srv.body_lab_dir / "motion-cache" / f"{sha}.json.gz"
            if not gz_target.is_file():
                return self.send_json(404, {"error": "Motion cache file not found"}, head=head)
            if wants_raw_gz:
                # public-replay.js expects raw gzip bytes (0x1f 0x8b) for DecompressionStream('gzip')
                return self.send_file(gz_target, head=head, cache_control="private, max-age=31536000, immutable")
            raw_gz = gz_target.read_bytes()
            accept_enc = self.headers.get("Accept-Encoding", "").lower()
            if "gzip" in accept_enc:
                return self.send_bytes(
                    200,
                    raw_gz,
                    "application/json; charset=utf-8",
                    head=head,
                    cache_control="private, max-age=31536000, immutable",
                    extra_headers={"Content-Encoding": "gzip"},
                )
            return self.send_bytes(
                200,
                gzip.decompress(raw_gz),
                "application/json; charset=utf-8",
                head=head,
                cache_control="private, max-age=31536000, immutable",
            )

        if path.startswith("/experiments/body-lab/"):
            rel = path[len("/experiments/body-lab/") :]
            target = safe_subpath(srv.body_lab_dir, rel)
            if target and target.is_file():
                cc = "private, max-age=86400" if target.suffix in (".bin", ".glb") else "no-cache"
                return self.send_file(target, head=head, cache_control=cc)
            return self.send_json(404, {"error": f"Not found: {path}"}, head=head)

        if path.startswith("/src/vendor/"):
            rel = path[len("/src/vendor/") :]
            target = safe_subpath(srv.vendor_dir, rel)
            if target and target.is_file():
                return self.send_file(target, head=head, cache_control="private, max-age=86400")
            return self.send_json(404, {"error": f"Not found: {path}"}, head=head)

        # Main BodyVista built site (dist/)
        if path == "/" or path == "":
            path = "/index.html"
        elif path.endswith("/"):
            path = path + "index.html"

        target = safe_subpath(srv.dist_dir, path)
        if target and target.is_file():
            cc = "private, max-age=86400" if target.suffix in (".glb", ".png", ".svg") else "no-cache"
            return self.send_file(target, head=head, cache_control=cc)

        if path == "/index.html" and not (srv.dist_dir / "index.html").is_file():
            return self.send_bytes(
                503,
                f"BodyVista dist/ is not built yet in {srv.repo_root}. Run `npm run build` first.".encode("utf-8"),
                "text/plain; charset=utf-8",
                head=head,
            )

        return self.send_json(404, {"error": f"Not found: {path}"}, head=head)

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        srv: DirectorHTTPServer = self.server  # type: ignore[assignment]
        hub = srv.hub

        if path != "/api/direct":
            return self.send_json(404, {"error": f"Unknown POST endpoint: {path}"})

        # Restrict to localhost requests
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host not in ("127.0.0.1", "localhost", ""):
            return self.send_json(403, {"error": "Director bridge accepts local requests only"})

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 2 * 1024 * 1024:
                return self.send_json(413, {"error": "Invalid SceneSpec payload size"})
            raw = self.rfile.read(length)
            spec = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return self.send_json(400, {"error": f"Invalid JSON body: {exc}"})

        if not isinstance(spec, dict):
            return self.send_json(422, {"error": "SceneSpec must be a JSON object"})

        delivery = hub.broadcast_spec(spec)
        return self.send_json(
            200,
            {
                "ok": True,
                "mode": spec.get("mode", "anatomy"),
                **delivery,
            },
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BodyVista local server + Agent Director Bridge.")
    parser.add_argument(
        "--home",
        default=None,
        help="Path to BodyVista workspace (default: BODYVISTA_HOME, script parent, or ~/.bodyvista-agent).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=4173, help="Bind port (default 4173)")
    parser.add_argument("--quiet", action="store_true", help="Suppress per-request access logs")
    args = parser.parse_args(argv)

    repo_root = resolve_home(args.home)
    server = DirectorHTTPServer((args.host, args.port), DirectorHandler, repo_root=repo_root, quiet=args.quiet)
    print(
        f"BodyVista Director Server listening at http://{args.host}:{args.port}/ "
        f"(home={repo_root}, dist_ready={(server.dist_dir / 'index.html').is_file()}, "
        f"offline_motion={server.offline_motion_ready()})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
