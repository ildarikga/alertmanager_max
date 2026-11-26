"""One-time setup: receive new events to discover the destination chat ID."""

import getpass
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from bridge import MaxClient


def main():
    token = os.environ.get("MAX_BOT_TOKEN") or getpass.getpass("MAX bot token: ")
    client = MaxClient(token.strip(), 0, os.environ.get("MAX_CA_FILE") or None)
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
        except HTTPError as exc:
            raise SystemExit(f"MAX HTTP {exc.code}; проверьте токен и отсутствие другой подписки на события") from None
        except (URLError, OSError, ValueError):
            raise SystemExit("Ошибка сети, TLS или ответа MAX; проверьте доступ и доверенные CA") from None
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
