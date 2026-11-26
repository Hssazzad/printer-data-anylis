"""Static checks that report templates do not build HTML from raw data.

These guard against stored XSS: values from the database (customer names,
phones, invoice ids, dates, error text) must be escaped before they are put
into innerHTML, and click handlers must not be built from data.
"""

import re
import unittest
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent / "templates"

# Pages whose rendering was hardened; new risky code there should fail this test.
HARDENED = ["customer_warranty.html", "customer_kyc.html", "stock_out_analysis.html", "equivalent_models.html"]

# A JS template expression that reads a field from a record object, e.g. ${r.phone} or ${d.customer.id}.
RAW_FIELD = re.compile(r"\$\{\s*(?:r|c|d|p|a|row|item|record)\.[\w.]+\s*(?:\|\|[^}]*)?\}")
# An inline event handler whose code contains a ${...} expression.
INLINE_HANDLER_WITH_DATA = re.compile(r'\son\w+="[^"]*\$\{')
# err.message placed straight into a template string.
RAW_ERROR = re.compile(r"\$\{\s*err(?:or)?\.message\s*\}")


class TemplateEscapingTests(unittest.TestCase):
    def _source(self, name):
        return (TEMPLATES / name).read_text(encoding="utf-8")

    def test_no_inline_handlers_built_from_data(self):
        for name in HARDENED:
            with self.subTest(template=name):
                hits = INLINE_HANDLER_WITH_DATA.findall(self._source(name))
                # Allowed: values the page computes itself, never data from the server —
                # sidebar menu ids, the pager's own page numbers.
                internal = ("toggleSubmenu", "goToPage(${", "${fnName}(${")
                hits = [h for h in hits if not any(k in h for k in internal)]
                self.assertEqual(hits, [], f"{name} builds an inline handler from data")

    def test_record_fields_are_escaped(self):
        for name in ["customer_warranty.html", "customer_kyc.html"]:
            with self.subTest(template=name):
                lines = [
                    f"{n}: {line.strip()[:100]}"
                    for n, line in enumerate(self._source(name).splitlines(), 1)
                    # textContent never parses HTML, so raw values are safe there.
                    if RAW_FIELD.search(line) and ".textContent" not in line
                ]
                self.assertEqual(lines, [], f"{name} inserts unescaped record fields")

    def test_error_messages_are_escaped(self):
        for name in HARDENED:
            with self.subTest(template=name):
                self.assertIsNone(RAW_ERROR.search(self._source(name)), f"{name} inserts err.message unescaped")

    def test_phone_links_only_allow_digits(self):
        source = self._source("customer_warranty.html")
        self.assertIn("replace(/[^0-9+]/g, '')", source)


if __name__ == "__main__":
    unittest.main()
