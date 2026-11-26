"""Access control for read APIs and menu management.

Covers endpoints that used to answer without any sign-in check. The database
layer is mocked, so no real data is read or changed.
"""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main

ADMIN = {"id": 1, "username": "admin", "role": "Admin", "allowed_menus": "*"}
STAFF = {"id": 2, "username": "clerk", "role": "Staff", "allowed_menus": "[]"}
SECRET_PHONE = "01700-000000"

# Every database function these endpoints can reach, with a harmless fake value.
FAKE_DB = {
    "get_ink_dependency_overview": {"printers": 1},
    "get_printer_models_list": [],
    "get_ink_products_list": [],
    "get_refill_due_alerts": [{"customer_name": "Test", "phone": SECRET_PHONE}],
    "get_printer_ink_matrix": {"inks": []},
    "get_ink_printer_matrix": {"customers": [{"phone": SECRET_PHONE}]},
    "get_peak_timing_summary": {},
    "get_products_peak_ranking": [],
    "get_product_peak_detail": {"product_id": "PD1"},
    "get_products_dropdown_list": [],
    "get_categories_list": [],
    "get_dashboard_kpis": {},
    "test_connection": True,
    "get_main_menus_table": [],
    "get_submenus_table": [],
    "create_sidebar_menu": 99,
    "update_sidebar_menu": True,
    "delete_sidebar_menu": True,
}

# Customer or report data: sign-in plus report permission.
REPORT_ENDPOINTS = [
    "/api/ink-dependency/bootstrap",
    "/api/ink-dependency/overview",
    "/api/ink-dependency/printers",
    "/api/ink-dependency/printer/PR1",
    "/api/ink-dependency/inks",
    "/api/ink-dependency/ink/IN1",
    "/api/ink-dependency/refill-alerts",
    "/api/peak-timing",
    "/api/products-peak-ranking",
    "/api/peak/bootstrap",
    "/api/product-peak-detail/PD1",
]

# Plain lists used by many pages: sign-in only.
LOGIN_ENDPOINTS = [
    "/api/products-list",
    "/api/categories",
    "/api/stats",
    "/api/db-status",
    "/api/menus/main-list",
    "/api/menus/sub-list",
]

MENU_WRITES = [
    ("post", "/api/menus", {"title": "X"}, "create_sidebar_menu"),
    ("put", "/api/menus/5", {"title": "X"}, "update_sidebar_menu"),
    ("delete", "/api/menus/5", None, "delete_sidebar_menu"),
]


class ApiAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.patches = [patch.object(main.database, name, return_value=value) for name, value in FAKE_DB.items()]
        self.db = {p.attribute: p.start() for p in self.patches}

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _as(self, user, can_view_reports=False):
        """Context that makes every auth helper see `user` (None = signed out)."""
        return _Session(user, can_view_reports)

    def _assert_no_data_read(self):
        for name, mock in self.db.items():
            self.assertFalse(mock.called, f"{name} was called for a rejected request")

    # ---- report data -------------------------------------------------------
    def test_report_endpoints_reject_signed_out_users(self):
        with self._as(None):
            for url in REPORT_ENDPOINTS:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 401)
                    self.assertNotIn(SECRET_PHONE, response.text)
        self._assert_no_data_read()

    def test_report_endpoints_reject_users_without_report_permission(self):
        with self._as(STAFF, can_view_reports=False):
            for url in REPORT_ENDPOINTS:
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
        self._assert_no_data_read()

    def test_report_endpoints_allow_permitted_users(self):
        with self._as(ADMIN, can_view_reports=True):
            for url in REPORT_ENDPOINTS:
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)

    # ---- plain lists -------------------------------------------------------
    def test_list_endpoints_require_sign_in(self):
        with self._as(None):
            for url in LOGIN_ENDPOINTS:
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 401)
        self._assert_no_data_read()

    def test_list_endpoints_work_for_any_signed_in_user(self):
        with self._as(STAFF):
            for url in LOGIN_ENDPOINTS:
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)

    # ---- menu management ---------------------------------------------------
    def _write(self, method, url, body):
        kwargs = {"json": body} if body is not None else {}
        return getattr(self.client, method)(url, **kwargs)

    def test_menu_changes_reject_signed_out_users(self):
        with self._as(None):
            for method, url, body, _fn in MENU_WRITES:
                with self.subTest(method=method):
                    self.assertEqual(self._write(method, url, body).status_code, 401)
        self._assert_no_data_read()

    def test_menu_changes_reject_non_admins(self):
        with self._as(STAFF, can_view_reports=True):
            for method, url, body, _fn in MENU_WRITES:
                with self.subTest(method=method):
                    self.assertEqual(self._write(method, url, body).status_code, 403)
        self._assert_no_data_read()

    def test_menu_changes_allowed_for_admins(self):
        with self._as(ADMIN, can_view_reports=True):
            for method, url, body, fn in MENU_WRITES:
                with self.subTest(method=method):
                    self.assertEqual(self._write(method, url, body).status_code, 200)
                    self.assertTrue(self.db[fn].called)


class _Session:
    """Patch the session helpers in main so a request looks signed in as `user`."""

    def __init__(self, user, can_view_reports):
        self.patches = [
            patch.object(main, "is_authenticated", return_value=user is not None),
            patch.object(main, "_get_request_user", return_value=user),
            patch.object(main, "_report_user", return_value=user),
            patch.object(main.database, "can_view_reports", return_value=can_view_reports),
        ]

    def __enter__(self):
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()
        return False


if __name__ == "__main__":
    unittest.main()
