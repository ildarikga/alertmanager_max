"""One-time setup: receive new events to discover the destination chat ID."""

import getpass
import json
import os
import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from bridge import MaxClient


def explain_error(exc):
    """Classify failures without printing URLs, headers or response bodies."""
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return ("TLS_CERTIFICATE: не удалось проверить сертификат MAX. "
                "Добавьте доверенный CA в PEM, смонтируйте его в контейнер и задайте MAX_CA_FILE. "
                "Инструкция: README, раздел «Доступ, TLS и диагностика».")
    if isinstance(reason, ssl.SSLError):
        return "TLS_HANDSHAKE: ошибка TLS-соединения; проверьте HTTPS-прокси и цепочку сертификатов."
    if isinstance(reason, socket.gaierror):
        return "DNS: контейнер не смог разрешить platform-api2.max.ru; проверьте DNS Docker и сервера."
    if isinstance(reason, TimeoutError):
        return "TIMEOUT: MAX не ответил вовремя; проверьте исходящий TCP/443, прокси и повторите запрос."
    if isinstance(reason, ConnectionRefusedError):
        return "CONNECTION_REFUSED: соединение отклонено; проверьте исходящий HTTPS и прокси."
    if isinstance(reason, ValueError):
        return "INVALID_RESPONSE: MAX вернул некорректный JSON или структуру ответа; проверьте HTTPS-прокси."
    return f"NETWORK_ERROR ({type(reason).__name__}): проверьте доступ контейнера к platform-api2.max.ru:443."


def main():
    token = os.environ.get("MAX_BOT_TOKEN") or getpass.getpass("MAX bot token: ")
    try:
        client = MaxClient(token.strip(), 0, os.environ.get("MAX_CA_FILE") or None)
    except (OSError, ValueError):
        raise SystemExit("CA_CONFIG: не удалось загрузить доверенные CA. Проверьте MAX_CA_FILE, mount и формат PEM.") from None
    marker = None
    print("Ожидание событий. Теперь добавьте бота в нужный чат. Выход: Ctrl+C.", flush=True)
    while True:
        params = {"timeout": 20, "limit": 100}
        if marker is not None:
            params["marker"] = marker
        request = Request("https://platform-api2.max.ru/updates?" + urlencode(params),
                          headers={"Authorization": client.token})
        try:
            with client.opener.open(request, timeout=30) as response:
                result = json.load(response)
                if not isinstance(result, dict) or not isinstance(result.get("updates"), list):
                    raise ValueError("Invalid updates response")
        except HTTPError as exc:
            raise SystemExit(f"MAX HTTP {exc.code}; проверьте токен и отсутствие другой подписки на события") from None
        except (URLError, OSError, ValueError) as exc:
            raise SystemExit(explain_error(exc)) from None
        for update in result.get("updates", []):
            chat_id = update.get("chat_id")
            if chat_id is None:
                chat_id = (update.get("message") or {}).get("recipient", {}).get("chat_id")
            if chat_id is not None:
                print(f"event={update.get('update_type')} chat_id={chat_id}", flush=True)
        marker = result.get("marker", marker)
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
