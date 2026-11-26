import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from bridge import MaxClient, handler_for, render


def payload(status="firing"):
    return {"status": status, "alerts": [
        {"status": status, "labels": {"alertname": "HostDown", "instance": "node:9100"},
         "annotations": {"identifier": "node:9100", "description": "Сервер недоступен"}}
    ]}


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.client, "test-secret"))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def post(self, data, token="test-secret"):
        request = Request(self.url + "/alertmanager", data=json.dumps(data).encode(),
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urlopen(request) as response:
                return response.status
        except HTTPError as exc:
            exc.close()
            return exc.code

    def test_firing_and_resolved(self):
        for status, title in [("firing", "Alerts Firing"), ("resolved", "Alerts Resolved")]:
            self.assertEqual(self.post(payload(status)), 200)
            text = self.client.send.call_args.args[0]
            self.assertEqual(text, f"*{title}:*\n- node:9100: Сервер недоступен")

    def test_unauthorized_does_not_send(self):
        self.assertEqual(self.post(payload(), "wrong"), 401)
        self.client.send.assert_not_called()

    def test_invalid_payload_does_not_send(self):
        for invalid in [[], {}, {"status": "firing", "alerts": []},
                        {"status": "firing", "alerts": [{"labels": None}]}]:
            self.assertEqual(self.post(invalid), 400)
        self.client.send.assert_not_called()

    def test_delivery_failure_is_retryable(self):
        for failure in [URLError("offline"), HTTPError("https://example.com", 429, "rate", {}, None),
                        ValueError("invalid upstream JSON")]:
            self.client.send.side_effect = failure
            self.assertEqual(self.post(payload()), 503)

    def test_health_does_not_contact_max(self):
        with urlopen(self.url + "/healthz") as response:
            self.assertEqual(response.status, 200)
        self.client.send.assert_not_called()


class MessageTest(unittest.TestCase):
    def test_mixed_group_matches_telegram_lists(self):
        data = {"status": "firing", "alerts": [
            {"status": "resolved", "annotations": {
                "identifier": "https://spo.example.ru/", "description": "HTTP status code is 0"}},
            {"status": "firing", "annotations": {
                "description": "Proxmox6:9100: Диск заполнен (< 5%)\n  VALUE = 0.0244\n  DEVICE = /dev/nvme1n1p1"}},
            {"status": "firing", "labels": {"instance": "Demo:9100"}, "annotations": {
                "identifier": "Demo:9100", "description": "Demo:9100: Используемая память свыше 95% - 97.77"}},
            {"status": "resolved", "annotations": {"description": "Sevastopol-eip:9100 is down"}},
        ]}
        self.assertEqual(render(data), (
            "*Alerts Firing:*\n"
            "- : Proxmox6:9100: Диск заполнен (< 5%)\n  VALUE = 0.0244\n  DEVICE = /dev/nvme1n1p1\n"
            "- Demo:9100: Demo:9100: Используемая память свыше 95% - 97.77\n\n"
            "*Alerts Resolved:*\n"
            "- https://spo.example.ru/: HTTP status code is 0\n"
            "- : Sevastopol-eip:9100 is down"
        ))

    def test_limit_with_emoji(self):
        data = payload()
        data["alerts"][0]["annotations"]["description"] = "🔥" * 5000
        text = render(data)
        self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4000)
        self.assertIn("Сообщение сокращено", text)

    def test_max_request_contract(self):
        client = MaxClient("secret", "-123")
        response = Mock()
        response.read.return_value = b'{"message": {"body": {"mid": "test"}}}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        client.opener = Mock()
        client.opener.open.return_value = response
        client.send("Тест")
        request = client.opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "secret")
        self.assertIn("chat_id=-123", request.full_url)
        self.assertEqual(json.loads(request.data), {"text": "Тест", "notify": True})


if __name__ == "__main__":
    unittest.main()
