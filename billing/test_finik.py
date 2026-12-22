import json
from datetime import timedelta
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import SimpleTestCase, TestCase, override_settings

from .models import Invoice, Payment, today
from .providers import finik, get_provider
from .tests import client_for, make_user


def keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return private.decode(), public.decode()


OUR_PRIVATE, OUR_PUBLIC = keypair()       # ключ магазина (наш)
FINIK_PRIVATE, FINIK_PUBLIC = keypair()   # подменяет ключ Finik в тестах


class FinikSignatureTests(SimpleTestCase):
    def test_official_example_from_docs(self):
        """Пример «Как правильно проверить подпись» из документации Finik — проверка на настоящем ключе Finik."""
        body = {
            "fields": {
                "amount": 1, "webhook_url": "https://huntpro.kg/finik-callback",
                "paymentId": "141fc797-0366-480e-8ba7-2982632b2b2c",
                "success_redirect_url": "https://api.acquiring.averspay.kg/v1/redirect?paymentId=141fc797-0366-480e-8ba7-2982632b2b2c&clientId=1295102413&status=succeeded",
                "name": "HuntPro", "qrTransactionId": "aaa76e79-f808-4ac5-b88e-76a9b4055832"},
            "amount": 1, "transactionDate": 1781697937466, "clientId": "25c1aabe-fc4a-4968-85d9-90600466e9a5",
            "id": "320259584_aaa76e79-f808-4ac5-b88e-76a9b4055832_DEBIT", "status": "succeeded",
            "transactionId": "141fc797-0366-480e-8ba7-2982632b2b2c",
            "data": {"accountId": "8d4e1d11-e50c-4278-a5e2-4e55de196c6a", "description": "Order 2606",
                     "webhookUrl": "https://huntpro.kg/finik-callback", "name_en": "HuntPro"}}
        signature = (
            "jS1a8HW4BTIea8iCmoW/EF7FXUA0JSsHe/kSRBfCYdxFwvyrMe0SOfU9pAKzOOO0bIsa9FW+WqAzqxExHjcscmG8k/vwgB+dCMcM04K91vTL"
            "6eZAVOE/Hcx2iALNZnG6UVnP/jnUt8MjK+xwBhamwFktxdUovf+cVFZ2io10RAT1pOEIHtZceXbQeg7XlhcPuTAKmOuF1B4gGoksRtGglGww"
            "yvYaa9ml8OPMP3uoCaauYqT0aUKLTNsJdFfO0Q3Dvsy9uyWvuVa5t6adbIm+SHlbz9VGSZ2xrwgETUBVj86dfA3oiAgERLKhQTBSMTxRYlUK"
            "hPVHGfR3kjAhD3g4JQ==")
        text = finik.canonical_string(
            "POST", "/finik-callback",
            {"Content-Type": "application/json", "Host": "huntpro.kg", "x-api-timestamp": "1781763261255"}, body)
        self.assertTrue(finik.verify(text, signature, finik.PROD_PUBLIC_KEY))
        self.assertFalse(finik.verify(text + " ", signature, finik.PROD_PUBLIC_KEY))


@override_settings(BILLING_PROVIDER="finik", FINIK_ACCOUNT_ID="acc-1", FINIK_API_KEY="key-1",
                   FINIK_PRIVATE_KEY=OUR_PRIVATE, FINIK_BETA=False, BILLING_PUBLIC_URL="https://srv.test")
@patch.object(finik, "PROD_PUBLIC_KEY", FINIK_PUBLIC)
class FinikFlowTests(TestCase):
    def setUp(self):
        self.r1 = make_user("r1", apartment_no="12")
        self.c = client_for(self.r1)
        self.inv = Invoice.objects.create(user=self.r1, title="Паркинг", amount="1500",
                                          due_date=today() - timedelta(days=1), block_on_overdue=True)

    def pay(self, response=None):
        response = response or Mock(status_code=302, headers={"location": "https://qr.finik.kg/abc"}, text="")
        with patch.object(finik.requests, "post", return_value=response) as post:
            r = self.c.post(f"/api/billing/invoices/{self.inv.pk}/pay/",
                            {"return_url": "https://aristokrat-app.netlify.app/bills"}, format="json")
        return r, post

    def webhook(self, payment, private=FINIK_PRIVATE, token=None, **changes):
        payload = {"id": "t1_DEBIT", "transactionId": "t1", "status": "SUCCEEDED", "amount": 1500,
                   "fields": {"amount": 1500, "paymentId": payment.provider_payment_id},
                   "data": {"accountId": "acc-1"}, **changes}
        token = token or finik.webhook_token(payment.pk)
        path = f"/api/billing/webhook/finik/{payment.pk}/{token}/"
        text = finik.canonical_string("POST", path, {"host": "testserver", "x-api-timestamp": "1"}, payload)
        return self.client.generic("POST", path, json.dumps(payload), content_type="application/json",
                                   HTTP_X_API_TIMESTAMP="1", HTTP_SIGNATURE=finik.sign(text, private))

    def blocked(self):
        return self.c.get("/api/billing/me/").json()["state"]["blocked"]

    def test_request_is_signed_and_link_returned(self):
        r, post = self.pay()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["checkout_url"], "https://qr.finik.kg/abc")
        self.assertEqual(post.call_args.args[0], "https://api.acquiring.averspay.kg/v1/payment")
        kw = post.call_args.kwargs
        body = json.loads(kw["data"])
        p = Payment.objects.get()
        self.assertEqual(body["Amount"], 1500)
        self.assertEqual(body["CardType"], "FINIK_QR")
        self.assertEqual(body["PaymentId"], p.provider_payment_id)
        self.assertLessEqual(len(body["PaymentId"]), 36)
        self.assertEqual(body["Data"]["accountId"], "acc-1")
        self.assertEqual(body["RedirectUrl"], f"https://aristokrat-app.netlify.app/bills?payment={p.pk}")
        self.assertEqual(body["Data"]["webhookUrl"],
                         f"https://srv.test/api/billing/webhook/finik/{p.pk}/{finik.webhook_token(p.pk)}/")
        text = finik.canonical_string("POST", "/v1/payment", {"host": "api.acquiring.averspay.kg", **kw["headers"]}, body)
        self.assertTrue(finik.verify(text, kw["headers"]["signature"], OUR_PUBLIC))
        self.assertFalse(kw["allow_redirects"])
        self.assertNotIn("key-1", r.content.decode())  # ключи наружу не уходят
        self.assertEqual(p.status, Payment.STATUS_PENDING)

    def test_webhook_pays_invoice_once_and_unblocks(self):
        self.assertTrue(self.blocked())
        self.pay()
        p = Payment.objects.get()
        self.assertEqual(self.webhook(p).status_code, 200)
        self.assertEqual(self.webhook(p).status_code, 200)  # повтор от Finik
        p.refresh_from_db()
        self.inv.refresh_from_db()
        self.assertEqual(p.status, Payment.STATUS_SUCCEEDED)
        self.assertEqual(self.inv.status, Invoice.STATUS_PAID)
        self.assertEqual(self.c.get(f"/api/billing/payments/{p.pk}/").json()["status"], "succeeded")
        self.assertFalse(self.blocked())

    def test_late_payment_after_expiry_is_accepted(self):
        self.pay()
        p = Payment.objects.get()
        Payment.objects.update(status=Payment.STATUS_FAILED)
        self.webhook(p)
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.status, Invoice.STATUS_PAID)

    def test_forged_or_foreign_webhooks_pay_nothing(self):
        self.pay()
        p = Payment.objects.get()
        self.assertEqual(self.webhook(p, private=OUR_PRIVATE).status_code, 400)   # не Finik
        self.assertEqual(self.webhook(p, token="0" * 40).status_code, 400)        # чужой адрес
        self.webhook(p, data={"accountId": "other-shop"})
        self.webhook(p, amount=1)
        self.webhook(p, amount="NaN")
        self.webhook(p, fields={"paymentId": "other"})
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.status, Invoice.STATUS_ISSUED)
        self.assertTrue(self.blocked())

    def test_finik_error_is_reported(self):
        r, _ = self.pay(Mock(status_code=401, headers={}, text='{"ErrorMessage": "An invalid signature is provided"}'))
        self.assertEqual(r.status_code, 502)
        self.assertEqual(Payment.objects.get().status, Payment.STATUS_FAILED)

    def test_demo_page_cannot_pay_finik_payment(self):
        from .providers.demo import sign_payment
        self.pay()
        p = Payment.objects.get()
        self.assertEqual(self.client.post(f"/api/billing/demo/{sign_payment(p.pk)}/", {"action": "pay"}).status_code, 404)

    @override_settings(FINIK_PRIVATE_KEY="")
    def test_without_keys_online_payment_is_off(self):
        self.assertIsNone(get_provider())
        r, post = self.pay()
        post.assert_not_called()
        self.assertEqual(r.status_code, 400)

    @override_settings(FINIK_BETA=True)
    def test_beta_uses_test_server_and_finik_test_key(self):
        r, post = self.pay()
        self.assertEqual(post.call_args.args[0], "https://beta.api.acquiring.averspay.kg/v1/payment")
        p = Payment.objects.get()
        with patch.object(finik, "BETA_PUBLIC_KEY", FINIK_PUBLIC):
            self.assertEqual(self.webhook(p).status_code, 200)
        self.assertIn("тест", get_provider().title)


@override_settings(BILLING_PROVIDER="finik", FINIK_ACCOUNT_ID="acc-1", FINIK_API_KEY="key-1",
                   FINIK_PRIVATE_KEY=OUR_PRIVATE, FINIK_BETA=False, BILLING_PUBLIC_URL="https://srv.test",
                   FINIK_RELAY_URL="https://relay.kg/", FINIK_RELAY_TOKEN="relay-secret")
class FinikRelayTests(TestCase):
    def setUp(self):
        self.r1 = make_user("r1", apartment_no="12")
        self.inv = Invoice.objects.create(user=self.r1, title="Паркинг", amount="10", due_date=today())

    def pay(self):
        ok = Mock(status_code=302, headers={"location": "https://qr.finik.kg/abc"}, text="")
        with patch.object(finik.requests, "post", return_value=ok) as post:
            r = client_for(self.r1).post(f"/api/billing/invoices/{self.inv.pk}/pay/", {}, format="json")
        return r, post

    def test_goes_through_relay_but_signed_for_finik(self):
        r, post = self.pay()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(post.call_args.args[0], "https://relay.kg/v1/payment")
        kw = post.call_args.kwargs
        self.assertEqual(kw["headers"]["x-relay-token"], "relay-secret")
        body = json.loads(kw["data"])
        api = {k: v for k, v in kw["headers"].items() if k.startswith("x-api-")}
        text = finik.canonical_string("POST", "/v1/payment", {"host": "api.acquiring.averspay.kg", **api}, body)
        self.assertTrue(finik.verify(text, kw["headers"]["signature"], OUR_PUBLIC))

    @override_settings(FINIK_BETA=True)
    def test_beta_through_relay(self):
        _, post = self.pay()
        self.assertEqual(post.call_args.args[0], "https://relay.kg/beta/v1/payment")


class RelayScriptTests(SimpleTestCase):
    """Посредник пересылает подписанный запрос в Finik как есть и никого не пускает без пароля."""

    def setUp(self):
        import importlib.util, threading
        from http.server import ThreadingHTTPServer
        from pathlib import Path
        path = Path(__file__).resolve().parent.parent / "relay" / "finik_relay.py"
        spec = importlib.util.spec_from_file_location("finik_relay", path)
        self.relay = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.relay)
        self.relay.TOKEN = "t" * 30
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.relay.Relay)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def call(self, path, token="t" * 30, **headers):
        import requests as rq
        return rq.post(self.base + path, data=b'{"Amount":10}', allow_redirects=False,
                       headers={"x-relay-token": token, "x-api-key": "k", "x-api-timestamp": "1",
                                "signature": "s", "content-type": "application/json", **headers}, timeout=5)

    def test_forwards_to_finik_and_returns_location(self):
        upstream = Mock(status=302, getheader=lambda h: {"location": "https://qr.finik.kg/x",
                                                          "content-type": "application/json"}.get(h))
        upstream.read.return_value = b""
        with patch.object(self.relay.http.client, "HTTPSConnection") as conn:
            conn.return_value.getresponse.return_value = upstream
            r = self.call("/v1/payment", **{"x-other": "secret"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["Location"], "https://qr.finik.kg/x")
        conn.assert_called_with("api.acquiring.averspay.kg", timeout=self.relay.TIMEOUT)
        args, kw = conn.return_value.request.call_args
        self.assertEqual(args[:2], ("POST", "/v1/payment"))
        sent = kw["headers"]
        self.assertEqual(sent["Host"], "api.acquiring.averspay.kg")
        self.assertEqual(sent["signature"], "s")
        self.assertNotIn("x-relay-token", {k.lower() for k in sent})   # пароль посредника в Finik не уходит
        self.assertNotIn("x-other", {k.lower() for k in sent})
        self.assertEqual(kw["body"], b'{"Amount":10}')

    def test_beta_route(self):
        upstream = Mock(status=401, getheader=lambda h: None)
        upstream.read.return_value = b"{}"
        with patch.object(self.relay.http.client, "HTTPSConnection") as conn:
            conn.return_value.getresponse.return_value = upstream
            self.assertEqual(self.call("/beta/v1/payment").status_code, 401)
        conn.assert_called_with("beta.api.acquiring.averspay.kg", timeout=self.relay.TIMEOUT)

    def test_rejects_without_token_and_other_paths(self):
        with patch.object(self.relay.http.client, "HTTPSConnection") as conn:
            self.assertEqual(self.call("/v1/payment", token="wrong").status_code, 403)
            self.assertEqual(self.call("/v1/other").status_code, 404)
            self.assertEqual(self.call("/v1/payment", token="").status_code, 403)
        conn.assert_not_called()


@override_settings(BILLING_PROVIDER="finik", FINIK_ACCOUNT_ID="acc-1", FINIK_API_KEY="key-1",
                   FINIK_PRIVATE_KEY=OUR_PRIVATE, FINIK_BETA=False, BILLING_PUBLIC_URL="https://srv.test",
                   FINIK_CLIENT_SEND=True, FINIK_RELAY_URL="")
@patch.object(finik, "PROD_PUBLIC_KEY", FINIK_PUBLIC)
class FinikFromAppTests(TestCase):
    """Пока Finik не пускает IP хостинга: сервер подписывает, запрос шлёт приложение жителя."""

    def setUp(self):
        self.r1 = make_user("r1", apartment_no="12")
        self.c = client_for(self.r1)
        self.inv = Invoice.objects.create(user=self.r1, title="Паркинг", amount="10", due_date=today())

    def pay(self, **data):
        with patch.object(finik.requests, "post") as post:
            r = self.c.post(f"/api/billing/invoices/{self.inv.pk}/pay/", data, format="json")
        post.assert_not_called()  # сервер сам в Finik не ходит
        return r

    def test_web_gets_hint_and_no_payment(self):
        r = self.pay()
        self.assertEqual(r.status_code, 400)
        self.assertIn("мобильном приложении", r.json()["message"])
        self.assertFalse(Payment.objects.exists())
        self.assertTrue(self.c.get("/api/billing/me/").json()["online_payment"]["app_only"])

    def test_app_gets_signed_request_without_private_key(self):
        r = self.pay(client_send=True)
        self.assertEqual(r.status_code, 201)
        req = r.json()["provider_request"]
        self.assertEqual(req["url"], "https://api.acquiring.averspay.kg/v1/payment")
        self.assertNotIn("PRIVATE", json.dumps(req))
        body = json.loads(req["body"])
        self.assertEqual(req["body"], finik.canonical_json(body))  # отправлять ровно эту строку
        p = Payment.objects.get()
        self.assertEqual(body["PaymentId"], p.provider_payment_id)
        self.assertEqual(body["Amount"], 10)
        api = {k: v for k, v in req["headers"].items() if k.startswith("x-api-")}
        text = finik.canonical_string("POST", "/v1/payment", {"host": "api.acquiring.averspay.kg", **api}, body)
        self.assertTrue(finik.verify(text, req["headers"]["signature"], OUR_PUBLIC))

    def test_app_reports_link_and_second_tap_reuses_it(self):
        pid = self.pay(client_send=True).json()["payment_id"]
        url = f"/api/billing/payments/{pid}/checkout/"
        self.assertEqual(self.c.post(url, {"checkout_url": "https://evil.example/x"}, format="json").status_code, 400)
        self.assertEqual(self.c.post(url, {"checkout_url": "https://qr.finik.kg.evil.com/x"}, format="json").status_code, 400)
        ok = self.c.post(url, {"checkout_url": "https://qr.finik.kg/abc"}, format="json")
        self.assertEqual(ok.status_code, 200)
        again = self.pay(client_send=True).json()
        self.assertEqual(again, {"payment_id": pid, "checkout_url": "https://qr.finik.kg/abc"})
        self.assertEqual(Payment.objects.count(), 1)

    def test_app_reports_failure(self):
        pid = self.pay(client_send=True).json()["payment_id"]
        self.c.post(f"/api/billing/payments/{pid}/checkout/", {"error": "403", "status": 403}, format="json")
        self.assertEqual(Payment.objects.get().status, Payment.STATUS_FAILED)
        self.assertEqual(self.pay(client_send=True).status_code, 201)  # можно попробовать снова

    def test_other_resident_cannot_touch_payment(self):
        pid = self.pay(client_send=True).json()["payment_id"]
        other = client_for(make_user("r2", apartment_no="13"))
        r = other.post(f"/api/billing/payments/{pid}/checkout/", {"checkout_url": "https://qr.finik.kg/x"}, format="json")
        self.assertEqual(r.status_code, 404)

    def test_webhook_still_pays_invoice(self):
        self.pay(client_send=True)
        p = Payment.objects.get()
        payload = {"id": "t1_DEBIT", "transactionId": "t1", "status": "succeeded", "amount": 10,
                   "fields": {"amount": 10, "paymentId": p.provider_payment_id}, "data": {"accountId": "acc-1"}}
        path = f"/api/billing/webhook/finik/{p.pk}/{finik.webhook_token(p.pk)}/"
        text = finik.canonical_string("POST", path, {"host": "testserver", "x-api-timestamp": "1"}, payload)
        r = self.client.generic("POST", path, json.dumps(payload), content_type="application/json",
                                HTTP_X_API_TIMESTAMP="1", HTTP_SIGNATURE=finik.sign(text, FINIK_PRIVATE))
        self.assertEqual(r.status_code, 200)
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.status, Invoice.STATUS_PAID)
