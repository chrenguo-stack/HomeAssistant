"""Serve the host's public OTA status independently of HA, Manager and MQTT."""

from __future__ import annotations

import argparse
import os
import tempfile
from collections.abc import Callable
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .t1_ota_ipc import STATUS_URL_FILENAME, UnixSocketOtaBridge, read_public_status_url
from .t1_ota_manager import (
    PRODUCT_COMPONENT_NAMES,
    OtaControlError,
    ProductOtaStatus,
    product_component_message,
)

_LOOPBACK = "127.0.0.1"
_IPC_SOCKET = "/run/n3w/t1-ota/ha-ota.sock"
_SITE_STATUS_URL = Path("/etc/n3w-t1-ota-status/public-url")


def render_page(status: ProductOtaStatus | None) -> tuple[HTTPStatus, bytes]:
    available = status is not None and status["transaction_state_available"]
    code = HTTPStatus.OK if available else HTTPStatus.SERVICE_UNAVAILABLE
    overview = "状态不可用，请稍后刷新查看。"
    cards = []
    if status is not None:
        active = status["active_component"]
        if available:
            overview = f"当前更新 · {PRODUCT_COMPONENT_NAMES[active]}" if active else "当前没有更新任务"
        for component, name in PRODUCT_COMPONENT_NAMES.items():
            record = status["components"][component]
            message = product_component_message(record, active=active == component) if available else None
            tag = record["running_image_tag"]
            running = record["running"]
            if running is True:
                service = "服务正在运行"
            elif running is False:
                service = "服务暂不可用"
            else:
                service = "服务状态待确认"
            media = ""
            if available and record["media_state"] == "EJECT_NOT_VERIFIED":
                media = "<p>请在系统更新状态中确认 U 盘可以安全拔除。</p>"
            cards.append(
                f'<section><h2>{name}</h2><p class="result">{escape(message or "暂无升级结果")}</p>'
                f'<dl><dt>运行版本</dt><dd>{escape(tag or "待确认")}</dd>'
                f'<dt>当前服务</dt><dd>{service}</dd></dl>{media}</section>'
            )

    body = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>系统更新状态 · N3-W T1</title>
<style>
  :root {{ color-scheme: light; font: 100% system-ui, sans-serif; color: #172622; background: #f3f5f1; }}
  body {{ margin: 0; }}
  main {{ max-width: 64rem; margin: auto; padding: clamp(1.25rem, 5vw, 4rem); }}
  header {{ display: flex; flex-wrap: wrap; gap: .75rem 2rem; align-items: center;
            justify-content: space-between; border-bottom: 1px solid #afbeb4; padding-bottom: 1rem; }}
  h1 {{ margin: 0; font-size: clamp(1.55rem, 5vw, 2.6rem); }}
  a {{ color: #124a36; padding: .5rem .75rem; border: 1px solid currentColor; border-radius: .25rem; }}
  h2 {{ margin: 0; font-size: 1.1rem; }}
  .cards {{ display: grid; gap: 1rem;
           grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr)); }}
  section {{ background: #fff; padding: 1.25rem; border: 1px solid #cbd6ce; border-radius: .4rem; }}
  p, dd {{ overflow-wrap: anywhere; line-height: 1.5; }}
  .result {{ font-weight: 600; }}
  dl {{ margin: 1rem 0 0; }}
  dt {{ color: #40564a; font-size: .85rem; }}
  dd {{ margin: 0 0 .6rem; }}
</style>
</head>
<body><main>
<header><h1>系统更新状态</h1><a href="/">刷新状态</a></header>
<p>{overview}</p>
<div class="cards">{"".join(cards)}</div>
</main></body>
</html>"""
    return code, body.encode("utf-8")


class StatusPageServer(HTTPServer):
    def __init__(self, port: int, read_status: Callable[[], ProductOtaStatus]) -> None:
        self.read_status = read_status
        super().__init__((_LOOPBACK, port), StatusRequestHandler)
        self.authority = f"{_LOOPBACK}:{self.server_port}"


class StatusRequestHandler(BaseHTTPRequestHandler):
    server: StatusPageServer
    timeout = 2

    def do_GET(self) -> None:
        self._status_page(send_body=True)

    def do_HEAD(self) -> None:
        self._status_page(send_body=False)

    def _status_page(self, *, send_body: bool) -> None:
        if self.headers.get_all("Host") != [self.server.authority]:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if self.path != "/":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            status = self.server.read_status()
        except OtaControlError:
            status = None
        code, body = render_page(status)
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        # Request paths and source details are immaterial to status collection.
        return


def publish_status_url(source: Path, target: Path) -> None:
    """Mirror the site's public origin into the existing read-only Manager bind."""
    if (url := read_public_status_url(source)) is None:
        target.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(
        mode="w", dir=target.parent, encoding="ascii", delete=False,
    ) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(f"{url}\n")
            pending.flush()
            os.fchmod(pending.fileno(), 0o644)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--socket", default=_IPC_SOCKET)
    parser.add_argument("--publish-configured-url", action="store_true")
    args = parser.parse_args()
    if args.publish_configured_url:
        publish_status_url(_SITE_STATUS_URL, Path(_IPC_SOCKET).with_name(STATUS_URL_FILENAME))
        return 0
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    read_status = UnixSocketOtaBridge(args.socket).get_product_ota_status
    with StatusPageServer(args.port, read_status) as server:
        print(f"http://{server.authority}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0
