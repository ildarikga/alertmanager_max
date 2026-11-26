# Уведомления Alertmanager → MAX

Схема: `Prometheus → Alertmanager → max-bridge → MAX Bot API → чат MAX`.
Переходник принимает стандартный webhook Alertmanager, формирует текст и отправляет
одно сообщение в заданный чат. Поддерживает `firing` и `resolved`.

Формат совпадает со списками из прежнего Telegram-шаблона:

```text
*Alerts Firing:*
- Demo:9100: Используемая память свыше 95%
- : Proxmox6:9100: Диск заполнен (< 5%)
  VALUE = 0.0244
  DEVICE = /dev/nvme1n1p1

*Alerts Resolved:*
- https://example.ru/: HTTP status code is 0
```

Каждый пункт составляется как `- annotations.identifier: annotations.description`.
Если `identifier` отсутствует, сохраняется `- : описание`, как в исходном шаблоне.
Переносы и отступы из `description` сохраняются. Даже одиночный алерт выводится
списком под соответствующим заголовком; пустые секции не выводятся.
Заголовки со звёздочками отправляются обычным текстом, без Markdown-парсинга.
Labels, summary, generatorURL и дополнительный заголовок не добавляются.
Списки формируются из алертов одного webhook; группировкой управляет Alertmanager.
Для объединения разных alertname и instance в одном уведомлении можно задать
`group_by: []` в маршруте MAX, если это соответствует желаемой группировке.

## 1. Что сделать в MAX

1. Откройте [MAX для партнёров](https://business.max.ru/) либо мини-приложение
   «MAX для бизнеса» в мессенджере. Создайте и верифицируйте профиль.
   По текущим правилам это доступно юрлицам, ИП и самозанятым — резидентам РФ;
   обычный профиль физлица не позволяет пройти верификацию.
   [Условия подключения](https://dev.max.ru/docs/maxbusiness/connection).
2. В разделе **Чат-боты → Создать** заведите бота, например «Мониторинг серверов».
   Заполните карточку и дождитесь модерации.
   [Создание бота](https://dev.max.ru/docs/chatbots/bots-create/create).
3. Скопируйте токен: **Чат-боты → нужный бот → ⋮ → Настройки → токен**.
   Сохраните его только в локальном `.env`, в поле `MAX_BOT_TOKEN`.
   [Получение токена](https://dev.max.ru/docs-api/methods/POST/messages/).
4. В настройках бота разрешите добавление в групповые чаты: по умолчанию оно запрещено.
   Создайте отдельный групповой чат, например «Оповещения инфраструктуры», добавьте
   коллег. Бота добавьте после запуска команды из следующего раздела и назначьте
   администратором. [FAQ о чат-ботах](https://dev.max.ru/help/chatbots/).
5. Получите `chat_id` по событию от бота и внесите его в `MAX_CHAT_ID`, как описано ниже.
   Это ID чата назначения, а не никнейм или ссылка-приглашение.
   [Получение ID чата](https://dev.max.ru/docs-api/use-cases/getting-chat-id/).

Для этой интеграции достаточно бота и группового чата. Мини-приложение своего
бота, конструктор диалогов и публичный сервер для приёма событий MAX не требуются:
постоянно мы только отправляем сообщения в API MAX.

## 2. Токен и ID чата

Создайте `.env` из `.env.example`, если файла ещё нет:

```sh
cp .env.example .env
```

В PowerShell: `Copy-Item .env.example .env`. Существующий `.env` не перезаписывайте.
В редакторе заполните `MAX_BOT_TOKEN`, оставьте `MAX_CHAT_ID` пустым до получения ID.
Токен не нужно присылать в переписку или сохранять в Git.

```sh
docker compose build max-bridge
docker compose run --rm --no-deps max-bridge python get_chat_id.py
```

Пока команда ждёт, добавьте бота в нужный групповой чат и назначьте администратором.
Если бот уже добавлен, отправьте в этот чат новое сообщение. В терминале появится,
например, `event=message_created chat_id=-123456789`. Сохраните **свой** ID целиком,
включая минус, если он есть; затем остановите команду через Ctrl+C.

```dotenv
MAX_BOT_TOKEN=ваш_токен
MAX_CHAT_ID=ваш_ID_чата
WEBHOOK_TOKEN=
MAX_CA_FILE=
```

`get_chat_id.py` использует Long Polling только на этапе первичной настройки,
чтобы увидеть новые события. Не запускайте его одновременно с другим обработчиком
событий этого бота или подпиской MAX Webhook. Для уже используемого бота получите
ID из существующего обработчика. Скрипт не перечисляет все чаты бота.
[Ограничения Long Polling](https://dev.max.ru/docs-api/methods/GET/updates).

## 3. Подключить существующий Alertmanager в Docker Compose

Удобнее добавить сервис `max-bridge` из `compose.yaml` в ваш существующий Compose.
Укажите `build` на абсолютную папку этого проекта и `env_file` на его `.env`.
Оба контейнера должны находиться в одной Docker-сети. Тогда адрес переходника:
`http://max-bridge:8080/alertmanager`. Проброс порта на хост можно убрать.

Если Compose-проекты отдельные, добавьте в оба одну общую сеть:

```sh
docker network create monitoring-notify
```

В файле каждого проекта добавьте секцию верхнего уровня, а соответствующему сервису —
сеть `notify` наряду с его существующими сетями:

```yaml
networks:
  notify:
    external: true
    name: monitoring-notify
# Внутри services.max-bridge и services.alertmanager соответственно:
# networks: [default, notify]
```

В **существующий** `alertmanager.yml` добавьте receiver:

```yaml
receivers:
  # Сохраните существующие receivers и добавьте этот элемент списка.
  - name: max
    webhook_configs:
      - url: http://max-bridge:8080/alertmanager
        send_resolved: true
        max_alerts: 20
```

В начало `route.routes` добавьте маршрут, сохранив текущий корневой `route.receiver`
и остальные маршруты. Так MAX получит все алерты вместе с существующими каналами:

```yaml
route:
  receiver: existing-receiver  # Здесь оставьте ваше существующее имя.
  routes:
    - receiver: max
      continue: true
      group_by: [alertname, instance]
      group_wait: 10s
      group_interval: 1m
      repeat_interval: 4h
    # Далее существующие маршруты.
```

Наследуемые inhibition rules, silence и интервалы muting могут подавлять уведомления.
Если MAX должен стать единственным каналом, можно вместо дополнительного маршрута
выбрать `route.receiver: max`. Полный пример для отдельной установки:
`alertmanager.example.yml`. Не заменяйте им рабочую конфигурацию целиком.
[Webhook и маршрутизация Alertmanager](https://prometheus.io/docs/alerting/latest/configuration/).

Запустите переходник, проверьте изменённую конфигурацию и перезагрузите Alertmanager
(имя сервиса и путь замените на ваши):

```sh
docker compose up -d --build max-bridge
docker compose exec alertmanager amtool check-config /etc/alertmanager/alertmanager.yml
docker compose kill -s SIGHUP alertmanager
```

Если проекты отдельные, команды для Alertmanager выполняйте в его проекте.

## 4. Проверить доставку

Проверка переходника с хоста, если оставлен локальный порт 8080:

```sh
curl http://127.0.0.1:8080/healthz
curl -X POST http://127.0.0.1:8080/alertmanager -H 'Content-Type: application/json' --data-binary @examples/webhook.json
```

В PowerShell используйте `curl.exe` вместо `curl`. При заполненном `WEBHOOK_TOKEN`
добавьте заголовок `Authorization: Bearer ...` со своим токеном.
В чате должно появиться тестовое уведомление. Эта проверка обходит Alertmanager.

Для сквозной проверки после перезагрузки Alertmanager отправьте тестовый алерт
в его API (при необходимости замените адрес и порт):

```sh
curl -X POST http://127.0.0.1:9093/api/v2/alerts -H 'Content-Type: application/json' --data-binary @examples/alert.json
```

Подождите `group_wait`. Для проверки восстановления отправьте такой же алерт с теми
же labels и `endsAt` в недавнем прошлом; учитывайте `group_interval`.

Для отдельного тестового Alertmanager можно запустить профиль:

```sh
docker compose --profile example up -d --build
```

Порт 9093 должен быть свободен. Рабочий Alertmanager этот профиль не меняет.

## 5. Доступ, TLS и диагностика

### Если скрипт сообщает TLS_CERTIFICATE

Скачайте корневой и выпускающий сертификаты из источника Госуслуг и подключите
их только к приложению. Прямые ссылки приведены также в
[официальной инструкции RuStore](https://www.rustore.ru/help/developers/monetization/payment-callback/Preparing-the-server-for-RuStore%20API).
Следующие команды предназначены для Linux, выполняются из каталога проекта:

```sh
mkdir -p certs
curl --fail --show-error --location --proto '=https' --proto-redir '=https' https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt -o certs/root.crt
curl --fail --show-error --location --proto '=https' --proto-redir '=https' https://gu-st.ru/content/lending/russian_trusted_sub_ca_pem.crt -o certs/sub.crt
```

Продолжайте только если обе загрузки завершились успешно. Соберите PEM и проверьте
загрузку сертификатов Python в контейнере (токен не используется):

```sh
{ cat certs/root.crt; printf '\n'; cat certs/sub.crt; printf '\n'; } > certs/max-ca.pem
docker compose -f compose.yaml -f compose.ca.yaml run --rm --no-deps max-bridge python -c "import ssl; c=ssl.create_default_context(); c.load_verify_locations('/app/max-ca.pem'); print('CA loaded')"
docker compose -f compose.yaml -f compose.ca.yaml run --rm --no-deps max-bridge python get_chat_id.py
```

`compose.ca.yaml` монтирует PEM только для чтения и задаёт `MAX_CA_FILE` поверх `.env`.
Между сертификатами обязательно оставляйте перевод строки: скачанный PEM может
не заканчиваться новой строкой, и простой `cat` склеит END/BEGIN в одну строку.
Менять `.env` и основной `compose.yaml` для этого способа не требуется.
Для проверки и запуска с этими сертификатами всегда указывайте оба Compose-файла.
После получения ID сохраните `MAX_CHAT_ID` в `.env` и запустите:

```sh
docker compose -f compose.yaml -f compose.ca.yaml up -d max-bridge
```

Если `curl` сам сообщает ошибку проверки сертификата, скачайте сертификаты через
доверенный браузер со [страницы Госуслуг](https://www.gosuslugi.ru/crt), перенесите
PEM-файлы на сервер и повторите сборку bundle. Не используйте `curl -k`.
Если после подключения CA ошибка сохраняется, нужно проверить срок действия
сертификата, часы сервера и наличие HTTPS-прокси со своей цепочкой доверия.

### Остальные настройки

По умолчанию webhook без авторизации: используйте его только в закрытой Docker-сети.
Порт хоста в примере доступен только на `127.0.0.1`. Если нужна авторизация,
заполните `WEBHOOK_TOKEN`, положите то же значение в отдельный файл, смонтируйте
его в Alertmanager как `/run/secrets/max_webhook_token:ro` и включите
`http_config.authorization.credentials_file` из примера конфигурации.
Токен webhook и токен MAX — разные секреты.

Актуальная документация MAX требует `platform-api2.max.ru` и доверенные сертификаты
Минцифры. Если система не доверяет цепочке, получите CA из доверенного официального
источника, сохраните PEM в `certs/max-ca.pem`, раскомментируйте mount в `compose.yaml`
и задайте `MAX_CA_FILE=/app/max-ca.pem` в `.env`. Переходник добавляет этот CA к
стандартным доверенным сертификатам. Проверку TLS он не отключает.
[Требования API MAX](https://dev.max.ru/docs-api/).

```sh
docker compose logs --tail=100 max-bridge
```

- MAX HTTP 401: неверный или отозванный токен.
- MAX HTTP 403: проверьте членство бота, права и ID чата.
- MAX HTTP 429: ограничение частоты; переходник выдерживает паузу между отправками.
- Ошибка сети/TLS: проверьте исходящий HTTPS и доверенные CA.
- Скрипт получения ID выводит отдельные коды: `TLS_CERTIFICATE` (доверие к CA),
  `DNS` (разрешение имени), `TIMEOUT`, `CONNECTION_REFUSED`, `TLS_HANDSHAKE`,
  `INVALID_RESPONSE` или `CA_CONFIG` (загрузка файла CA). Токен и тело ответа
  в диагностике не печатаются. После обновления кода пересоберите образ:
  `docker compose build max-bridge`, затем повторите получение ID.
- 401 от переходника: не совпадает токен webhook.
- Healthcheck показывает только работоспособность HTTP-сервера, не доступность MAX.

При ошибке доставки переходник возвращает 503, чтобы Alertmanager повторил запрос.
Ответ 200 выдаётся только после подтверждения создания сообщения API MAX.
При сетевом обрыве после принятия сообщения возможны дубли при повторе; долговременной
очереди и гарантии exactly-once здесь нет. Один экземпляр ограничивает частоту;
несколько экземпляров на один чат не используют общий ограничитель.
Текст ограничен 4000 символами с пометкой о сокращении; для подробностей используйте
Alertmanager. Группировка по instance помогает сохранять уведомления небольшими.

## Локальная проверка кода

Python 3.12+, сторонних библиотек нет:

```sh
python -m unittest -v
```

Тесты проверяют формат сообщений, восстановление, авторизацию webhook,
невалидные payload, возврат 503 при ошибках MAX и контракт исходящего запроса.
Реальных сообщений они не отправляют.
