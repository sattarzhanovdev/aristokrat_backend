#!/usr/bin/env python3
"""
Посредник для Finik: запускается на сервере в Кыргызстане.

Finik не принимает запросы с IP хостинга PythonAnywhere (США), поэтому бэкенд
шлёт уже подписанный запрос сюда, а посредник пересылает его в Finik как есть
и возвращает ответ (302 + Location — ссылку на оплату).

Ключей Finik здесь нет: подпись делает бэкенд. Посредник только проверяет
свой пароль (заголовок x-relay-token) и пропускает ровно два адреса:
  POST /v1/payment       → https://api.acquiring.averspay.kg/v1/payment
  POST /beta/v1/payment  → https://beta.api.acquiring.averspay.kg/v1/payment
Всё остальное — 404. Уведомления об оплате Finik шлёт прямо на бэкенд, мимо посредника.

Только стандартная библиотека Python 3.8+. Запуск:
    RELAY_TOKEN=длинный-пароль PORT=8080 python3 finik_relay.py
Снаружи — только через HTTPS (nginx/caddy), иначе пароль посредника идёт открытым текстом.
"""
import hmac
import http.client
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("RELAY_TOKEN", "")
PORT = int(os.environ.get("PORT") or 8080)
BIND = os.environ.get("BIND", "127.0.0.1")
TIMEOUT = int(os.environ.get("RELAY_TIMEOUT") or 20)
MAX_BODY = 64 * 1024

ROUTES = {
    "/v1/payment": "api.acquiring.averspay.kg",
    "/beta/v1/payment": "beta.api.acquiring.averspay.kg",
}
# Заголовки, которые уходят в Finik. Host ставится свой — он входит в подпись.
FORWARD = ("content-type", "signature")

log = logging.getLogger("finik_relay")


class Relay(BaseHTTPRequestHandler):
    server_version = "finik-relay"
    sys_version = ""

    def _reply(self, status, body=b"", headers=None):
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._reply(200, b"ok", {"Content-Type": "text/plain"})
        self._reply(404)

    def do_POST(self):
        host = ROUTES.get(self.path)
        if not host:
            return self._reply(404)
        if not TOKEN or not hmac.compare_digest(self.headers.get("x-relay-token", ""), TOKEN):
            log.warning("отказ: неверный пароль посредника от %s", self.client_address[0])
            return self._reply(403)
        try:
            length = int(self.headers.get("content-length") or 0)
        except ValueError:
            return self._reply(400)
        if length <= 0 or length > MAX_BODY:
            return self._reply(413 if length > MAX_BODY else 400)
        body = self.rfile.read(length)

        upstream_path = "/v1/payment"
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() in FORWARD or k.lower().startswith("x-api-")}
        headers["Host"] = host
        try:
            conn = http.client.HTTPSConnection(host, timeout=TIMEOUT)
            conn.request("POST", upstream_path, body=body, headers=headers)
            res = conn.getresponse()
            data = res.read()
        except OSError as e:
            log.error("Finik недоступен: %s", e)
            return self._reply(502, b'{"error":"finik unavailable"}', {"Content-Type": "application/json"})
        finally:
            conn.close()

        out = {"Content-Type": res.getheader("content-type") or "application/json"}
        if res.getheader("location"):
            out["Location"] = res.getheader("location")
        log.info("%s → %s %s", self.path, host, res.status)
        self._reply(res.status, data, out)

    def log_message(self, fmt, *args):  # без IP и тел запросов в логе по умолчанию
        pass


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if len(TOKEN) < 24:
        raise SystemExit("Задайте RELAY_TOKEN (не короче 24 символов)")
    log.info("finik-relay слушает %s:%s", BIND, PORT)
    ThreadingHTTPServer((BIND, PORT), Relay).serve_forever()


if __name__ == "__main__":
    main()
