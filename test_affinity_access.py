"""Access control for the Customer Affinity APIs.

These endpoints return customer names, phone numbers and addresses, so they
must require a signed-in user with report permission. The database layer is
mocked: no real data is read or changed.
"""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main

ADMIN = {"username": "admin", "role": "Admin", "allowed_menus": "*"}
NO_REPORTS = {"username": "clerk", "role": "Staff", "allowed_menus": "[]"}

# (url, name of the database function the endpoint reads from)
ENDPOINTS = [
    ("/api/customer-affinity/overview", "get_affinity_overview"),
    ("/api/customer-affinity/customers", "get_customer_affinity_list"),
    ("/api/customer-affinity/bootstrap", "get_customer_affinity_list"),
    ("/api/customer-affinity/customer/CS00000001", "get_customer_product_breakdown"),
    ("/api/customer-affinity/product/PD00000001", "get_product_customer_affinity"),
    ("/api/customer-affinity/dropdown", "get_customers_dropdown"),
]

SECRET_PHONE = "01700-000000"


def _fake_data():
    """Return values that would leak contact details if an endpoint answered."""
    customer = {"customer_id": "CS00000001", "customer_name": "Test", "phone": SECRET_PHONE, "address": "Secret road"}
    return {
        "get_affinity_overview": {"total_active_customers": 1},
        "get_customer_affinity_list": [customer],
        "get_customer_product_breakdown": {"customer": {"id": "CS00000001", "mobile": SECRET_PHONE}, "products": [], "category_affinity": []},
        "get_product_customer_affinity": {"product_id": "PD00000001", "customers": [{"mobile": SECRET_PHONE}]},
        "get_customers_dropdown": [customer],
    }


class CustomerAffinityAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.data_patches = [
            patch.object(main.database, name, return_value=value) for name, value in _fake_data().items()
        ]
        self.mocks = {p.attribute: p.start() for p in self.data_patches}

    def tearDown(self):
        for p in self.data_patches:
            p.stop()

    def _get_as(self, user, url, can_view):
        with patch.object(main, "_report_user", return_value=user), \
             patch.object(main.database, "can_view_reports", return_value=can_view):
            return self.client.get(url)

    def test_signed_out_requests_are_rejected_without_reading_data(self):
        for url, fn in ENDPOINTS:
            with self.subTest(url=url):
                response = self._get_as(None, url, can_view=False)
                self.assertEqual(response.status_code, 401)
                self.assertNotIn(SECRET_PHONE, response.text)
        for name, mock in self.mocks.items():
            mock.assert_not_called()

    def test_users_without_report_permission_are_forbidden(self):
        for url, _fn in ENDPOINTS:
            with self.subTest(url=url):
                response = self._get_as(NO_REPORTS, url, can_view=False)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(SECRET_PHONE, response.text)
        for mock in self.mocks.values():
            mock.assert_not_called()

    def test_permitted_users_get_the_data(self):
        for url, fn in ENDPOINTS:
            with self.subTest(url=url):
                self.mocks[fn].reset_mock()
                response = self._get_as(ADMIN, url, can_view=True)
                self.assertEqual(response.status_code, 200)
                self.mocks[fn].assert_called()

    def test_customer_affinity_page_still_requires_login(self):
        with patch.object(main, "is_authenticated", return_value=False):
            response = self.client.get("/menus/customer-affinity", follow_redirects=False)
        self.assertEqual(response.status_code, 303)


if __name__ == "__main__":
    unittest.main()
