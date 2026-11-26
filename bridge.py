"""Alertmanager webhook -> MAX Bot API, using Python's standard library."""

import hmac
import json
import logging
import os
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

LOG = logging.getLogger("max-bridge")
MAX_BODY = 1024 * 1024


def render(payload):
    if not isinstance(payload, dict) or payload.get("status") not in ("firing", "resolved"):
        raise ValueError("Expected Alertmanager status: firing or resolved")
    alerts = payload.get("alerts")
    if not isinstance(alerts, list) or not alerts:
        raise ValueError("Expected nonempty alerts array")
    lines = [f"{'🔴 СРАБОТАЛО' if payload['status'] == 'firing' else '🟢 ВОССТАНОВЛЕНО'} | Алертов: {len(alerts)}"]
    for alert in alerts:
        if not isinstance(alert, dict):
            raise ValueError("Invalid alert")
        labels, notes = alert.get("labels", {}), alert.get("annotations", {})
        if not isinstance(labels, dict) or not isinstance(notes, dict):
            raise ValueError("Invalid labels or annotations")
        state = alert.get("status", payload["status"])
        lines.extend(["", f"[{state}] {labels.get('alertname', 'Alert')}"])
        for key in ("severity", "instance", "job", "namespace"):
            if labels.get(key):
                lines.append(f"{key}: {labels[key]}")
        for key in ("summary", "description", "runbook_url"):
            if notes.get(key):
                lines.append(str(notes[key]))
        if alert.get("generatorURL"):
            lines.append(str(alert["generatorURL"]))
    if payload.get("truncatedAlerts"):
        lines.append(f"Ещё алертов вне webhook: {payload['truncatedAlerts']}")
    text = "\n".join(lines)
    # UTF-16 units also keep us below 4000 when the text contains emoji.
    if len(text.encode("utf-16-le")) // 2 > 4000:
        suffix = "\n… Сообщение сокращено. Подробности в Alertmanager."
        budget = (4000 - len(suffix.encode("utf-16-le")) // 2) * 2
        text = text.encode("utf-16-le")[:budget].decode("utf-16-le", errors="ignore") + suffix
    return text


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MaxClient:
    def __init__(self, token, chat_id, ca_file=None):
        self.token = token
        self.url = "https://platform-api2.max.ru/messages?" + urlencode(
            {"chat_id": int(chat_id), "disable_link_preview": "true"}
        )
        context = ssl.create_default_context()
        if ca_file:
            context.load_verify_locations(cafile=ca_file)
        self.opener = build_opener(NoRedirect(), HTTPSHandler(context=context))
        self.lock = threading.Lock()
        self.next_send = 0.0

    def send(self, text):
        request = Request(self.url, data=json.dumps({"text": text, "notify": True}).encode(),
                          headers={"Authorization": self.token, "Content-Type": "application/json"})
        with self.lock:
            time.sleep(max(0, self.next_send - time.monotonic()))
            try:
                with self.opener.open(request, timeout=10) as response:
                    result = json.load(response)
                    if result.get("success") is False or not result.get("message"):
                        raise ValueError("MAX did not confirm message creation")
            finally:
                self.next_send = time.monotonic() + 0.6


def handler_for(client, webhook_token=""):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def reply(self, status, message):
            body = json.dumps({"message": message}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.reply(200 if self.path == "/healthz" else 404, "ok" if self.path == "/healthz" else "not found")

        def do_POST(self):
            if self.path != "/alertmanager":
                self.reply(404, "not found")
                return
            if webhook_token and not hmac.compare_digest(
                self.headers.get("Authorization", ""), f"Bearer {webhook_token}"
            ):
                self.reply(401, "unauthorized")
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get("Transfer-Encoding") or not 0 < size <= MAX_BODY:
                    self.reply(413, "expected Content-Length between 1 and 1048576")
                    return
                payload = json.loads(self.rfile.read(size))
                text = render(payload)
            except (ValueError, UnicodeError):
                self.reply(400, "invalid Alertmanager payload")
                return
            try:
                client.send(text)
            except HTTPError as exc:
                LOG.error("MAX HTTP status %s", exc.code)
                self.reply(503, "MAX rejected notification; retry required")
                return
            except (URLError, OSError, ValueError):
                LOG.error("MAX delivery failed (network, TLS or response error)")
                self.reply(503, "MAX delivery failed; retry required")
                return
            self.reply(200, "sent")

        def log_message(self, format, *args):
            # Do not log payloads, Authorization, URLs or upstream response bodies.
            LOG.info("webhook request completed")

    return Handler


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("MAX_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("MAX_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("Set MAX_BOT_TOKEN and MAX_CHAT_ID")
    client = MaxClient(token, chat_id, os.environ.get("MAX_CA_FILE") or None)
    server = ThreadingHTTPServer((os.environ.get("LISTEN_HOST", "127.0.0.1"), 8080),
                                 handler_for(client, os.environ.get("WEBHOOK_TOKEN", "")))
    LOG.info("MAX bridge listening on port 8080")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
