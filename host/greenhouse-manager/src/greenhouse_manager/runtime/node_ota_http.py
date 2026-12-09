from __future__ import annotations

import json
import logging
import re
import ssl
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .node_ota_manager import NodeOtaDownloadForbidden, NodeOtaManager
from .pairing_discovery import is_local_source

_LOGGER = logging.getLogger(__name__)

_DOWNLOAD_PATH_RE = re.compile(
    r"^/api/v1/node-ota/releases/(?P<sha256>[0-9a-f]{64})/"
    r"(?P<artifact>release\.json|release\.json\.sig|firmware\.ota\.bin)$"
)
_STREAM_CHUNK_BYTES = 16 * 1024


class _NodeOtaThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        ota_manager: NodeOtaManager,
        allow_loopback: bool = False,
    ) -> None:
        self.ota_manager = ota_manager
        self.allow_loopback = allow_loopback
        super().__init__(server_address, _NodeOtaRequestHandler)


class _NodeOtaRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _NodeOtaThreadingHTTPServer

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        _LOGGER.debug("node-ota-http " + format, *args)

    def _send_json_error(self, status: HTTPStatus, reason: str) -> None:
        body = json.dumps(
            {"schema": "gh.node-ota.http-error/1", "reason": reason},
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _source_allowed(self) -> bool:
        client_ip = str(self.client_address[0])
        if self.server.allow_loopback and client_ip in {"127.0.0.1", "::1"}:
            return True
        return is_local_source(client_ip)

    def _bearer_token(self) -> str:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return ""
        return header[len("Bearer ") :].strip()

    def do_GET(self) -> None:  # noqa: N802
        if not self._source_allowed():
            self._send_json_error(HTTPStatus.FORBIDDEN, "source_not_local")
            return

        match = _DOWNLOAD_PATH_RE.fullmatch(self.path)
        if match is None:
            self._send_json_error(HTTPStatus.NOT_FOUND, "not_found")
            return

        release_sha = match.group("sha256")
        artifact = match.group("artifact")
        token = self._bearer_token()
        try:
            file_path: Path = self.server.ota_manager.authorize_download(
                bearer_token=token,
                release_sha256=release_sha,
                artifact_name=artifact,
            )
        except NodeOtaDownloadForbidden as exc:
            self._send_json_error(HTTPStatus.FORBIDDEN, exc.code)
            return

        try:
            size = file_path.stat().st_size
            content_type = (
                "application/json; charset=utf-8"
                if artifact == "release.json"
                else "application/octet-stream"
            )
            self.send_response(int(HTTPStatus.OK))
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()
            with file_path.open("rb") as fh:
                while True:
                    chunk = fh.read(_STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except OSError as exc:
            _LOGGER.warning("Node OTA stream interrupted artifact=%s err=%s", artifact, exc)


class NodeOtaDownloadServer:
    """Dedicated LAN HTTPS download server streaming verified cached node firmware."""

    def __init__(
        self,
        ota_manager: NodeOtaManager,
        *,
        bind_host: str = "0.0.0.0",
        port: int = 47115,
        cert_file: str | Path | None = None,
        key_file: str | Path | None = None,
        allow_loopback: bool = False,
    ) -> None:
        self.ota_manager = ota_manager
        self._server = _NodeOtaThreadingHTTPServer(
            (bind_host, port),
            ota_manager=ota_manager,
            allow_loopback=allow_loopback,
        )
        if cert_file is not None or key_file is not None:
            if cert_file is None or key_file is None:
                self._server.server_close()
                raise ValueError("cert_file and key_file must be provided together")
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
            self._server.socket = ctx.wrap_socket(
                self._server.socket,
                server_side=True,
            )
        self._thread: threading.Thread | None = None

    @property
    def server_port(self) -> int:
        return int(self._server.server_address[1])

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="node-ota-download-http",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        if self._thread is not None:
            if self._thread.is_alive():
                self._server.shutdown()
            self._thread.join(timeout=5.0)
            self._thread = None
        self._server.server_close()
