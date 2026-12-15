"""Embedded HTTP server: local monitor page (static/index.html) + REST API on port 5050."""

import http.server
import json
import logging
import socketserver
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("GatewayInfrastructure")

STATIC_DIR = Path(__file__).resolve().parent / "static"
HTML_DASHBOARD = (STATIC_DIR / "index.html").read_text(encoding="utf-8")


def create_web_handler(
    data_provider: Callable[[], Dict[str, Any]],
    command_consumer: Callable[[Dict[str, Any]], None],
    events_provider: Optional[Callable[[int], List[Dict[str, Any]]]] = None,
    ota_trigger_provider: Optional[Callable[[Optional[str], Optional[str]], Dict[str, Any]]] = None,
):
    """Factory creating an HTTP request handler for Local Monitor UI and REST API."""

    class LocalMonitorRequestHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path_only = parsed.path
            if path_only in ("/", "/index.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(HTML_DASHBOARD.encode("utf-8"))
            elif path_only == "/api/telemetry":
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                snapshot = data_provider()
                self.wfile.write(json.dumps(snapshot).encode("utf-8"))
            elif path_only == "/api/events":
                qs = urllib.parse.parse_qs(parsed.query)
                limit_val = 40
                if "limit" in qs and qs["limit"]:
                    try:
                        limit_val = int(qs["limit"][0])
                    except ValueError:
                        limit_val = 40
                events = events_provider(limit_val) if events_provider else []
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(json.dumps(events).encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path_only = parsed.path
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len) if content_len > 0 else b""

            if path_only == "/api/control":
                try:
                    cmd = json.loads(body.decode("utf-8"))
                    command_consumer(cmd)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success", "command": cmd}).encode("utf-8"))
                except Exception as err:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": str(err)}).encode("utf-8"))
            elif path_only == "/api/ota/trigger":
                if not ota_trigger_provider:
                    self.send_response(501)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(json.dumps({"ok": False, "error": "OTA trigger not configured"}).encode("utf-8"))
                    return
                fw_title = None
                fw_version = None
                if body:
                    try:
                        payload_obj = json.loads(body.decode("utf-8"))
                        if isinstance(payload_obj, dict):
                            fw_title = payload_obj.get("fw_title") or payload_obj.get("title")
                            fw_version = payload_obj.get("fw_version") or payload_obj.get("version")
                    except Exception:
                        pass
                result = ota_trigger_provider(fw_title, fw_version)
                status_code = 200 if result.get("ok") else 409
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(json.dumps(result).encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

    return LocalMonitorRequestHandler


class EmbeddedWebMonitor:
    """Embedded HTTP server hosting the local monitoring station dashboard (T10)."""

    def __init__(self, host: str = "0.0.0.0", port: int = 5050):
        self.host = host
        self.port = port
        self.server: Optional[socketserver.TCPServer] = None
        self.thread: Optional[threading.Thread] = None

    def start(
        self,
        data_provider: Callable[[], Dict[str, Any]],
        command_consumer: Callable[[Dict[str, Any]], None],
        events_provider: Optional[Callable[[int], List[Dict[str, Any]]]] = None,
        ota_trigger_provider: Optional[Callable[[Optional[str], Optional[str]], Dict[str, Any]]] = None,
    ):
        handler_cls = create_web_handler(
            data_provider,
            command_consumer,
            events_provider=events_provider,
            ota_trigger_provider=ota_trigger_provider,
        )
        socketserver.TCPServer.allow_reuse_address = True
        try:
            self.server = socketserver.TCPServer((self.host, self.port), handler_cls)
            self.port = self.server.server_address[1]
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            print(f"[Web Monitor UI] Local Dashboard running at: http://localhost:{self.port}")
        except Exception as err:
            print(f"[Web Monitor UI] Failed to start HTTP server on port {self.port}: {err}")

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
