"""Tests for Report 07: SMS Center.

Runs against a temporary schema (``zz_sms_test_<random>``) with synthetic
customers; the real database is never written. The gateway is the test
gateway, so nothing is ever sent.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

import main
import sms_gateway
from db import sms
from db.connection import get_connection
from isolated_test_schema import IsolatedSchema

SCHEMA = IsolatedSchema("zz_sms_test_", ("cs",), copy_rows=())
ADMIN = {"id": 1, "username": "admin", "role": "Admin", "allowed_menus": "*"}
STAFF = {"id": 2, "username": "clerk", "role": "Staff", "allowed_menus": "*"}


def _seed(cur):
    cur.executemany(
        "INSERT INTO cs (CS_ID, CS_NAME, MOBILE, ACTIVE, STATUS, INDATE) VALUES (%s, %s, %s, 'Y', 'C', NOW())",
        [
            ("ZSMS01", "Alpha Traders", "01711-000 001"),
            ("ZSMS02", "Beta <b>Computers</b>", "01712-000 002, 01812 000 003"),
            ("ZSMS03", "Gamma Landline", "02-9550000"),
            ("ZSMS04", "Delta No Phone", None),
        ],
    )


def setUpModule():
    SCHEMA.create(seed=_seed)
    sms._table_ready = False


def tearDownModule():
    from db.connection import close_all_connections
    close_all_connections()
    sms._table_ready = False
    SCHEMA.drop()


class PureRules(unittest.TestCase):
    def test_only_bangladeshi_mobiles_are_used(self):
        self.assertEqual(sms.sms_mobile("01711-000 001"), "8801711000001")
        self.assertEqual(sms.sms_mobile("+8801911222333"), "8801911222333")
        self.assertEqual(sms.sms_mobile("01712-000 002, 01812 000 003"), "8801712000002")
        self.assertIsNone(sms.sms_mobile("02-9550000"))
        self.assertIsNone(sms.sms_mobile("01211000000"))  # 012 is not a mobile prefix
        self.assertIsNone(sms.sms_mobile(None))

    def test_phone_is_masked(self):
        self.assertEqual(sms.mask_phone("8801711000001"), "8801••••••001")

    def test_sms_parts_for_english_and_bangla(self):
        self.assertEqual(sms.sms_parts("a" * 160), 1)
        self.assertEqual(sms.sms_parts("a" * 161), 2)
        self.assertEqual(sms.sms_parts("আ" * 70), 1)
        self.assertEqual(sms.sms_parts("আ" * 71), 2)

    def test_message_validation(self):
        with self.assertRaises(sms.SmsInputError):
            sms.clean_message("Hello {phone}", None)
        with self.assertRaises(sms.SmsInputError):
            sms.clean_message("x" * (sms.MAX_MESSAGE_CHARS + 1), None)
        with self.assertRaises(sms.SmsInputError):
            sms.clean_message("", "not_a_template")
        text, key = sms.clean_message("", "dormant_reminder")
        self.assertEqual(key, "dormant_reminder")
        self.assertIn("{name}", text)

    def test_recipient_ids_are_validated_and_capped(self):
        with self.assertRaises(sms.SmsInputError):
            sms.clean_customer_ids(["ok", "bad id;--"])
        with self.assertRaises(sms.SmsInputError):
            sms.clean_customer_ids([f"C{i}" for i in range(sms.MAX_RECIPIENTS + 1)])
        self.assertEqual(sms.clean_customer_ids(["A1", "A1", "B2"]), ["A1", "B2"])


class SmsApi(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def _as(self, user):
        return patch.object(main, "_get_request_user", return_value=user)

    def _payload(self, **extra):
        body = {"customer_ids": ["ZSMS01", "ZSMS02", "ZSMS03", "ZSMS04", "ZNOPE"],
                "template_key": "dormant_reminder", "source": "dormant"}
        body.update(extra)
        return body

    def test_only_admins_can_use_the_api(self):
        for user, code in ((None, 401), (STAFF, 403)):
            with self._as(user):
                self.assertEqual(self.client.get("/api/sms/config").status_code, code)
                self.assertEqual(self.client.post("/api/sms/send", json=self._payload(confirm=True)).status_code, code)

    def test_preview_uses_database_phones_not_browser_values(self):
        with self._as(ADMIN):
            body = self._payload(phone="01999999999", customer_name="Hacker")
            data = self.client.post("/api/sms/preview", json=body).json()
        self.assertTrue(data["success"])
        rows = {r["customer_id"]: r for r in data["recipients"]}
        self.assertEqual(rows["ZSMS01"]["phone_masked"], "8801••••••001")
        self.assertTrue(rows["ZSMS02"]["will_send"])
        self.assertIn("Beta <b>Computers</b>", rows["ZSMS02"]["message"])  # raw text; the page escapes it
        self.assertEqual(rows["ZSMS03"]["skip_reason"], "No valid mobile number on record")
        self.assertEqual(rows["ZSMS04"]["skip_reason"], "No valid mobile number on record")
        self.assertEqual(rows["ZNOPE"]["skip_reason"], "Customer not found")
        self.assertEqual((data["sendable_count"], data["skipped_count"]), (2, 3))
        self.assertTrue(data["gateway"]["test_mode"])

    def test_send_requires_confirmation_and_product_when_used(self):
        with self._as(ADMIN):
            self.assertEqual(self.client.post("/api/sms/send", json=self._payload()).status_code, 422)
            r = self.client.post("/api/sms/send", json=self._payload(template_key="old_stock_offer", confirm=True))
        self.assertEqual(r.status_code, 422)
        self.assertIn("{product}", r.json()["message"])

    def test_test_mode_logs_without_sending(self):
        sent_calls = []
        with self._as(ADMIN), patch.object(sms_gateway.TestGateway, "send",
                                           side_effect=lambda phone, msg: sent_calls.append(phone) or sms_gateway.SendResult("test_logged")), \
             patch.object(main, "audit_event"):
            r = self.client.post("/api/sms/send", json=self._payload(
                template_key="old_stock_offer", context={"product": "Toner 12A"}, confirm=True))
        data = r.json()
        self.assertEqual(r.status_code, 200, data)
        self.assertEqual((data["sent"], data["skipped"], data["failed"]), (2, 3, 0))
        self.assertTrue(data["test_mode"])
        self.assertEqual(sorted(sent_calls), ["8801711000001", "8801712000002"])
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT customer_id, status, message, provider FROM sms_messages WHERE batch_id = %s ORDER BY customer_id", (data["batch_id"],))
            rows = cur.fetchall()
        self.assertEqual(len(rows), 5)
        statuses = {r["customer_id"]: r["status"] for r in rows}
        self.assertEqual(statuses["ZSMS01"], "test_logged")
        self.assertEqual(statuses["ZSMS03"], "skipped")
        self.assertTrue(all(r["provider"] == "test" for r in rows))
        self.assertIn("Toner 12A", next(r["message"] for r in rows if r["customer_id"] == "ZSMS01"))
        with self._as(ADMIN):
            log = self.client.get("/api/sms/log?page_size=10").json()
        self.assertGreaterEqual(log["total"], 5)
        self.assertNotIn("8801711000001", str(log))  # phones are masked in the log view

    def test_cross_site_send_is_refused(self):
        with self._as(ADMIN):
            r = self.client.post("/api/sms/send", json=self._payload(confirm=True),
                                 headers={"origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_unknown_provider_is_refused_not_guessed(self):
        with self._as(ADMIN), patch.dict("os.environ", {"SMS_PROVIDER": "madeup"}):
            r = self.client.post("/api/sms/send", json=self._payload(
                template_key="dormant_reminder", confirm=True))
        self.assertEqual(r.status_code, 503)


if __name__ == "__main__":
    unittest.main()
