# Посредник Finik (сервер в Кыргызстане)

Finik отвечает «403 Permission Denied» на запросы с IP хостинга PythonAnywhere (США).
Бэкенд подписывает запрос сам и отправляет его на этот посредник, а посредник с IP в КР
пересылает его в Finik и возвращает ссылку на оплату.

- Ключей Finik на посреднике **нет**, только свой пароль `RELAY_TOKEN`.
- Пропускает только `POST /v1/payment` и `POST /beta/v1/payment`, остальное — 404.
- Уведомления об оплате Finik шлёт прямо на бэкенд, посредник в них не участвует.
- Нужен Python 3.8+, без сторонних библиотек.

## Что нужно

- Сервер (VPS) в Кыргызстане с Linux и публичным IP.
- Домен или поддомен, указывающий на этот IP, например `finik-relay.example.kg`. Нужен для HTTPS.

## Установка (Ubuntu/Debian)

```bash
sudo mkdir -p /opt/finik-relay
sudo curl -o /opt/finik-relay/finik_relay.py https://raw.githubusercontent.com/sattarzhanovdev/aristokrat_backend/main/relay/finik_relay.py
```

Пароль посредника (сохраните, он же пойдёт в `.env` бэкенда):

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Служба `/etc/systemd/system/finik-relay.service`:

```ini
[Unit]
Description=Finik relay
After=network-online.target

[Service]
Environment=RELAY_TOKEN=ВСТАВЬТЕ_ПАРОЛЬ
Environment=PORT=8080
Environment=BIND=127.0.0.1
ExecStart=/usr/bin/python3 /opt/finik-relay/finik_relay.py
DynamicUser=yes
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now finik-relay
```

HTTPS через Caddy (сам получает сертификат). `/etc/caddy/Caddyfile`:

```
finik-relay.example.kg {
    reverse_proxy 127.0.0.1:8080
}
```

```bash
sudo systemctl reload caddy
```

Проверка с любого компьютера: `curl https://finik-relay.example.kg/health` → `ok`.

## Бэкенд

В `.env` на PythonAnywhere:

```
FINIK_RELAY_URL=https://finik-relay.example.kg
FINIK_RELAY_TOKEN=тот же пароль, что RELAY_TOKEN
```

Затем Reload на вкладке Web. Пустой `FINIK_RELAY_URL` — запросы снова идут в Finik напрямую.
