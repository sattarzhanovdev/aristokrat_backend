"""
Finik (эквайринг по QR, Web SDK): https://www.finik.kg/documentation/web-sdk/integration/

Запрос на создание платежа подписываем своим приватным ключом (RSA-SHA256),
уведомление об оплате проверяем публичным ключом Finik.
Ключи живут только на сервере (переменные окружения FINIK_*), в приложение не попадают.

Включение: BILLING_PROVIDER=finik + FINIK_API_KEY, FINIK_ACCOUNT_ID, FINIK_PRIVATE_KEY.
Тестовый контур Finik (деньги не списываются): FINIK_BETA=1 и ключи от бета-кабинета.
"""
import base64
import hashlib
import hmac
import json
import logging
import time
import uuid
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urlsplit

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from django.conf import settings

from . import BaseProvider, CheckoutResult, WebhookResult

log = logging.getLogger("billing.finik")

PROD_URL = "https://api.acquiring.averspay.kg"
BETA_URL = "https://beta.api.acquiring.averspay.kg"
PAYMENT_PATH = "/v1/payment"

# Публичные ключи Finik из раздела «Справочник» документации — ими Finik подписывает уведомления.
PROD_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAuF/PUmhMPPidcMxhZBPb
BSGJoSphmCI+h6ru8fG8guAlcPMVlhs+ThTjw2LHABvciwtpj51ebJ4EqhlySPyT
hqSfXI6Jp5dPGJNDguxfocohaz98wvT+WAF86DEglZ8dEsfoumojFUy5sTOBdHEu
g94B4BbrJvjmBa1YIx9Azse4HFlWhzZoYPgyQpArhokeHOHIN2QFzJqeriANO+wV
aUMta2AhRVZHbfyJ36XPhGO6A5FYQWgjzkI65cxZs5LaNFmRx6pjnhjIeVKKgF99
4OoYCzhuR9QmWkPl7tL4Kd68qa/xHLz0Psnuhm0CStWOYUu3J7ZpzRK8GoEXRcr8
tQIDAQAB
-----END PUBLIC KEY-----
"""
BETA_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAwlrlKz/8gLWd1ARWGA/8
o3a3Qy8G+hPifyqiPosiTY6nCHovANMIJXk6DH4qAqqZeLu8pLGxudkPbv8dSyG7
F9PZEAryMPzjoB/9P/F6g0W46K/FHDtwTM3YIVvstbEbL19m8yddv/xCT9JPPJTb
LsSTVZq5zCqvKzpupwlGS3Q3oPyLAYe+ZUn4Bx2J1WQrBu3b08fNaR3E8pAkCK27
JqFnP0eFfa817VCtyVKcFHb5ij/D0eUP519Qr/pgn+gsoG63W4pPHN/pKwQUUiAy
uLSHqL5S2yu1dffyMcMVi9E/Q2HCTcez5OvOllgOtkNYHSv9pnrMRuws3u87+hNT
ZwIDAQAB
-----END PUBLIC KEY-----
"""


# ---------- подпись (как в официальной библиотеке @mancho.devs/authorizer) ----------

def _js_numbers(value):
    """Как JSON.stringify: 100.0 пишется как 100."""
    if isinstance(value, dict):
        return {k: _js_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_js_numbers(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def canonical_json(body) -> str:
    """Сортируются только ключи верхнего уровня, порядок вложенных остаётся как пришёл."""
    return json.dumps(_js_numbers(dict(sorted(body.items()))), separators=(",", ":"), ensure_ascii=False)


def canonical_string(method, path, headers, body, query=None) -> str:
    """Строка для подписи: метод, путь, host и x-api-*, query (если есть), тело."""
    lower = {k.lower(): str(v) for k, v in headers.items()}
    api = sorted(k for k in lower if k.startswith("x-api-"))
    parts = [method.lower(), path, "&".join(f"{k}:{lower[k]}" for k in ["host", *api])]
    if query:
        parts.append("&".join(
            f"{quote(k, safe='')}={quote(str(v or ''), safe='')}" for k, v in sorted(query.items())
        ))
    parts.append(canonical_json(body))
    return "\n".join(parts)


def sign(text: str, private_pem: str) -> str:
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    return base64.b64encode(key.sign(text.encode(), padding.PKCS1v15(), hashes.SHA256())).decode()


def verify(text: str, signature: str, public_pem: str) -> bool:
    try:
        key = serialization.load_pem_public_key(public_pem.encode())
        key.verify(base64.b64decode(signature or "", validate=True), text.encode(), padding.PKCS1v15(), hashes.SHA256())
        return True
    except (InvalidSignature, ValueError):
        return False


def webhook_token(payment_id) -> str:
    """Секрет в адресе уведомления. Finik подписывает уведомления всех магазинов одним ключом,
    поэтому без секрета чужой магазин мог бы прислать своё настоящее уведомление с номером нашего платежа."""
    return hmac.new(settings.SECRET_KEY.encode(), f"finik-webhook:{payment_id}".encode(), hashlib.sha256).hexdigest()[:40]


def _amount(value: Decimal):
    return int(value) if value == int(value) else float(value)


class FinikProvider(BaseProvider):
    code = "finik"

    @property
    def title(self):
        return "Finik (тестовый режим)" if settings.FINIK_BETA else "Finik"

    @staticmethod
    def configured():
        return bool(settings.FINIK_API_KEY and settings.FINIK_ACCOUNT_ID and settings.FINIK_PRIVATE_KEY)

    @property
    def client_send(self):
        """Запрос в Finik отправляет приложение жителя (с IP в КР), сервер только подписывает."""
        return bool(settings.FINIK_CLIENT_SEND)

    def _signed_request(self, payment):
        """Подписанный запрос на создание платежа: (PaymentId, адрес Finik, заголовки, тело-строка)."""
        from ..views import _with_params  # общий помощник для адреса возврата

        base = BETA_URL if settings.FINIK_BETA else PROD_URL
        site = settings.BILLING_PUBLIC_URL.rstrip("/")
        inv = payment.invoice
        provider_payment_id = str(uuid.uuid4())  # Finik: уникальная строка до 36 символов
        back = payment.return_url or settings.BILLING_RETURN_URL
        body = {
            "Amount": _amount(payment.amount),
            "CardType": "FINIK_QR",
            "PaymentId": provider_payment_id,
            "RedirectUrl": _with_params(back, payment=payment.pk),
            "Lang": "ru",
            "Data": {
                "accountId": settings.FINIK_ACCOUNT_ID,
                "name_en": settings.FINIK_NAME,
                "description": f"{inv.number} · {inv.title}"[:200],
                "webhookUrl": f"{site}/api/billing/webhook/finik/{payment.pk}/{webhook_token(payment.pk)}/",
                "endDate": int((time.time() + settings.FINIK_QR_TTL_MINUTES * 60) * 1000),
            },
        }
        headers = {"x-api-key": settings.FINIK_API_KEY, "x-api-timestamp": str(int(time.time() * 1000))}
        # подпись всегда для настоящего адреса Finik, кто бы ни отправлял запрос
        text = canonical_string("POST", PAYMENT_PATH, {"host": urlsplit(base).netloc, **headers}, body)
        send = {**headers, "Content-Type": "application/json", "signature": sign(text, settings.FINIK_PRIVATE_KEY)}
        return provider_payment_id, base + PAYMENT_PATH, send, canonical_json(body)

    def client_request(self, payment):
        """Для приложения: подписанный запрос, который оно само отправит в Finik.
        Приватный ключ не уходит: подпись действует только для этого платежа и этой суммы."""
        pid, url, headers, body = self._signed_request(payment)
        return pid, {"url": url, "method": "POST", "headers": headers, "body": body}

    def create_checkout(self, payment, request):
        pid, url, send, body = self._signed_request(payment)
        relay = settings.FINIK_RELAY_URL.rstrip("/")
        if relay:  # Finik не пускает IP хостинга — идём через посредника в КР (relay/finik_relay.py)
            url = relay + ("/beta" if settings.FINIK_BETA else "") + PAYMENT_PATH
            send = {**send, "x-relay-token": settings.FINIK_RELAY_TOKEN}
        response = requests.post(
            url, data=body.encode(), allow_redirects=False, headers=send,
            timeout=settings.FINIK_TIMEOUT_SECONDS,
        )
        link = response.headers.get("location", "")
        if response.status_code != 302 or not self.valid_checkout_url(link):
            log.error("finik: платёж %s, ответ %s: %s", payment.pk, response.status_code, response.text[:300])
            raise RuntimeError(f"Finik ответил {response.status_code}")
        return CheckoutResult(url=link, provider_payment_id=pid, raw={"beta": bool(settings.FINIK_BETA)})

    @staticmethod
    def valid_checkout_url(url) -> bool:
        """Ссылка на оплату — только страница Finik (её присылает и приложение, поэтому проверяем)."""
        u = urlsplit(url or "")
        return u.scheme == "https" and (u.hostname or "").endswith(".finik.kg")

    def parse_webhook(self, request, pk=None, token=None):
        """Finik шлёт уведомление только об успешной оплате. Невалидное — исключение (ответ 400)."""
        if not pk or not hmac.compare_digest(str(token or ""), webhook_token(pk)):
            raise ValueError("неверный токен уведомления")
        payload = json.loads(request.body)
        if not isinstance(payload, dict):
            raise ValueError("тело не объект")
        headers = {"host": request.get_host(),
                   **{k: v for k, v in request.headers.items() if k.lower().startswith("x-api-")}}
        text = canonical_string(request.method, request.path, headers, payload, request.GET.dict())
        public = BETA_PUBLIC_KEY if settings.FINIK_BETA else PROD_PUBLIC_KEY
        if not verify(text, request.headers.get("signature", ""), public):
            log.error("finik: неверная подпись уведомления по платежу %s", pk)
            raise ValueError("неверная подпись")

        status = str(payload.get("status", "")).lower()
        res = WebhookResult(payment_id=int(pk), raw=payload, response_body='{"ok":true}',
                            response_content_type="application/json")
        if status == "succeeded":
            res.succeeded = True
        elif status == "failed":
            res.failed = True
        return res

    @staticmethod
    def matches(payment, payload) -> bool:
        """Уведомление относится к этому платежу: наш счёт Finik, тот же PaymentId и полная сумма."""
        fields = payload.get("fields") if isinstance(payload.get("fields"), dict) else {}
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        try:
            paid = Decimal(str(payload.get("amount")))
        except InvalidOperation:
            return False
        return (
            paid.is_finite() and paid == payment.amount
            and str(fields.get("paymentId") or "") == payment.provider_payment_id
            and data.get("accountId", settings.FINIK_ACCOUNT_ID) == settings.FINIK_ACCOUNT_ID
        )
