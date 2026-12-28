#!/usr/bin/env python3
"""Tests for checks.py. Run with: python test_checks.py

Needs data.js next to checks.py (the repo copy), because the duplicate-URL
check reads it.
"""

import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, "checks.py")
DATA = os.path.join(HERE, "data.js")

PARTISIA_URL = "https://jobs.ashbyhq.com/partisiablockchain/7fc355e5-6020-4386-bd3c-d95d66149b08"


def run(*args):
    proc = subprocess.run([sys.executable, CHECKS] + list(args),
                          capture_output=True, text=True)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def row_json(**overrides):
    row = {
        "date": datetime.date.today().isoformat(),
        "company": "Acme Robotics",
        "title": "Frontend Developer",
        "url": "https://example.com/jobs/987654",
        "track": "fe",
    }
    row.update(overrides)
    return json.dumps(row, ensure_ascii=False)


class UrlChecks(unittest.TestCase):
    def test_misspelt_portfolio_fails(self):
        code, out = run("url", "https://marwanshahata.is-a.dev/")
        self.assertEqual(code, 1, out)
        self.assertIn("marwanshehata.is-a.dev", out)

    def test_misspelt_linkedin_fails_with_character_diff(self):
        code, out = run("url", "https://www.linkedin.com/in/MarwanShahata")
        self.assertEqual(code, 1, out)
        self.assertIn("MarwanShehata", out)
        self.assertIn("^", out)

    def test_canonical_urls_pass(self):
        for url in ("https://marwanshehata.is-a.dev/",
                    "https://github.com/MarwanShehata",
                    "https://www.linkedin.com/in/MarwanShehata"):
            code, out = run("url", url)
            self.assertEqual(code, 0, out)
            self.assertIn("url ok", out)

    def test_lowercase_github_fails(self):
        code, out = run("url", "https://github.com/marwanshehata")
        self.assertEqual(code, 1, out)


class RowChecks(unittest.TestCase):
    def test_partisia_duplicate_fails(self):
        self.assertTrue(os.path.exists(DATA), "data.js must sit next to checks.py")
        with open(DATA, encoding="utf-8") as handle:
            self.assertIn(PARTISIA_URL, handle.read())
        code, out = run("row", row_json(url=PARTISIA_URL, company="Partisia Blockchain Applications",
                                        title="Front End Developer"))
        self.assertEqual(code, 1, out)
        self.assertIn("already in data.js", out)
        self.assertIn("Partisia", out)

    def test_new_url_passes(self):
        code, out = run("row", row_json())
        self.assertEqual(code, 0, out)
        self.assertIn("row ok", out)

    def test_future_date_fails(self):
        future = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
        code, out = run("row", row_json(date=future))
        self.assertEqual(code, 1, out)
        self.assertIn("future", out)

    def test_bad_date_format_fails(self):
        code, out = run("row", row_json(date="Dec 28"))
        self.assertEqual(code, 1, out)
        self.assertIn("YYYY-MM-DD", out)

    def test_missing_field_fails(self):
        code, out = run("row", row_json(company=""))
        self.assertEqual(code, 1, out)
        self.assertIn("missing field", out)

    def test_bad_track_fails(self):
        code, out = run("row", row_json(track="ot"))
        self.assertEqual(code, 1, out)
        self.assertIn("fe/me", out)

    def test_short_keys_accepted(self):
        payload = json.dumps({"d": datetime.date.today().isoformat(), "c": "Acme",
                              "r": "Инженер-конструктор", "u": "https://example.com/jobs/555",
                              "t": "me"}, ensure_ascii=False)
        code, out = run("row", payload)
        self.assertEqual(code, 0, out)


class FitChecks(unittest.TestCase):
    def test_senior_product_manager_fails(self):
        code, out = run("fit", "Senior Product Manager - Social Trading")
        self.assertEqual(code, 1, out)
        self.assertIn("rejected", out)
        self.assertIn("senior", out)

    def test_senior_ai_engineer_fails(self):
        code, out = run("fit", "Senior AI Engineer")
        self.assertEqual(code, 1, out)

    def test_senior_data_engineer_fails(self):
        code, out = run("fit", "Senior Data Engineer")
        self.assertEqual(code, 1, out)

    def test_junior_front_end_passes(self):
        code, out = run("fit", "Junior Front-End Software Engineer")
        self.assertEqual(code, 0, out)
        self.assertIn("frontend", out)

    def test_mechanical_designer_passes(self):
        code, out = run("fit", "Инженер-конструктор")
        self.assertEqual(code, 0, out)
        self.assertIn("mechanical", out)

    def test_fullstack_without_js_hint_still_passes(self):
        code, out = run("fit", "Full Stack Developer (Python/Django)")
        self.assertEqual(code, 0, out)

    def test_fullstack_with_js_passes(self):
        code, out = run("fit", "Fullstack-разработчик (React/Node)")
        self.assertEqual(code, 0, out)

    def test_qa_title_fails(self):
        code, out = run("fit", "Инженер по тестированию, команда фронтенда")
        self.assertEqual(code, 1, out)


class ScopeChecks(unittest.TestCase):
    """fit --scope any: core families plus adjacent junior work."""

    def test_support_fails_core_and_passes_any(self):
        code, out = run("fit", "Специалист технической поддержки")
        self.assertEqual(code, 1, out)
        self.assertIn("adjacent", out)
        code, out = run("fit", "--scope", "any", "Специалист технической поддержки")
        self.assertEqual(code, 0, out)
        self.assertIn("fit ok: adjacent", out)

    def test_manual_qa_passes_any(self):
        code, out = run("fit", "--scope", "any", "Manual QA Engineer")
        self.assertEqual(code, 0, out)
        self.assertIn("adjacent", out)

    def test_technical_writer_passes_any(self):
        code, out = run("fit", "--scope", "any", "Технический писатель (пользовательская документация)")
        self.assertEqual(code, 0, out)

    def test_senior_product_manager_fails_both(self):
        for args in (("fit", "Senior Product Manager - Social Trading"),
                     ("fit", "--scope", "any", "Senior Product Manager - Social Trading")):
            code, out = run(*args)
            self.assertEqual(code, 1, out)
            self.assertIn("rejected", out)

    def test_senior_ai_engineer_fails_both(self):
        for args in (("fit", "Senior AI Engineer"), ("fit", "--scope", "any", "Senior AI Engineer")):
            code, out = run(*args)
            self.assertEqual(code, 1, out)

    def test_senior_data_engineer_fails_both(self):
        for args in (("fit", "Senior Data Engineer"), ("fit", "--scope", "any", "Senior Data Engineer")):
            code, out = run(*args)
            self.assertEqual(code, 1, out)

    def test_data_engineer_fails_both(self):
        for args in (("fit", "Data Engineer"), ("fit", "--scope", "any", "Data Engineer")):
            code, out = run(*args)
            self.assertEqual(code, 1, out)

    def test_tutor_fails_both(self):
        for args in (("fit", "Репетитор по математике"), ("fit", "--scope", "any", "Репетитор по математике")):
            code, out = run(*args)
            self.assertEqual(code, 1, out)
            self.assertIn("rejected", out)

    def test_fullstack_passes_plain_fit_without_js_hint(self):
        code, out = run("fit", "Junior Full Stack Engineer, Merchant Tools")
        self.assertEqual(code, 0, out)
        self.assertIn("core", out)
        self.assertIn("full stack", out)

    def test_product_engineer_is_adjacent_not_core(self):
        code, out = run("fit", "Junior Product Engineer, Interactive Experiences")
        self.assertEqual(code, 1, out)
        self.assertIn("adjacent", out)
        code, out = run("fit", "--scope", "any", "Junior Product Engineer, Interactive Experiences")
        self.assertEqual(code, 0, out)
        self.assertIn("fit ok: adjacent", out)

    def test_senior_fullstack_fails(self):
        code, out = run("fit", "Senior Full Stack Engineer")
        self.assertEqual(code, 1, out)

    def test_bucket_printed_on_every_path(self):
        for args, bucket in ((("fit", "Junior Front-End Software Engineer"), "core"),
                             (("fit", "--scope", "any", "Manual QA Engineer"), "adjacent"),
                             (("fit", "Senior Data Engineer"), "rejected")):
            code, out = run(*args)
            self.assertIn(bucket, out)

    def test_data_analyst_passes_any(self):
        for title in ("Junior Data Analyst (SQL, Python)", "Data Analyst"):
            code, out = run("fit", "--scope", "any", title)
            self.assertEqual(code, 0, out)
            self.assertIn("adjacent", out)

    def test_operations_and_coordinator_titles_pass_any(self):
        for title in ("Operations Associate", "Data & Operations Specialist", "Project Coordinator"):
            code, out = run("fit", "--scope", "any", title)
            self.assertEqual(code, 0, out)
            self.assertIn("adjacent", out)

    def test_operations_titles_fail_plain_fit(self):
        code, out = run("fit", "Operations Associate")
        self.assertEqual(code, 1, out)
        self.assertIn("adjacent", out)

    def test_senior_data_analyst_fails_both(self):
        for args in (("fit", "Senior Data Analyst"), ("fit", "--scope", "any", "Senior Data Analyst")):
            code, out = run(*args)
            self.assertEqual(code, 1, out)
            self.assertIn("rejected", out)

    def test_product_manager_fails_both(self):
        for args in (("fit", "Product Manager"), ("fit", "--scope", "any", "Product Manager")):
            code, out = run(*args)
            self.assertEqual(code, 1, out)

    def test_junior_product_manager_is_adjacent(self):
        code, out = run("fit", "--scope", "any", "Junior Product Manager")
        self.assertEqual(code, 0, out)
        self.assertIn("adjacent", out)

    def test_bad_scope_is_usage_error(self):
        code, out = run("fit", "--scope", "sometimes", "Frontend Developer")
        self.assertEqual(code, 2, out)

    def test_scope_without_title_is_usage_error(self):
        code, out = run("fit", "--scope", "any")
        self.assertEqual(code, 2, out)


class EmailChecks(unittest.TestCase):
    def _write(self, text):
        handle = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
        handle.write(text)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_eskd_fails(self):
        path = self._write("Здравствуйте!\nРаботал по ЕСКД и выпускал чертежи.\nС уважением,\n")
        code, out = run("email", path)
        self.assertEqual(code, 1, out)
        self.assertIn("line 2", out)
        self.assertIn("ЕСКД", out)

    def test_gost_fails(self):
        path = self._write("Оформление по ГОСТ 2.104.\n")
        code, out = run("email", path)
        self.assertEqual(code, 1, out)
        self.assertIn("ГОСТ", out)

    def test_foreign_url_fails(self):
        path = self._write("Портфолио: https://marwanshahata.is-a.dev/\n")
        code, out = run("email", path)
        self.assertEqual(code, 1, out)
        self.assertIn("line 1", out)

    def test_clean_letter_passes(self):
        path = self._write("Здравствуйте!\nПортфолио: https://marwanshehata.is-a.dev/\nGitHub: https://github.com/MarwanShehata\n")
        code, out = run("email", path)
        self.assertEqual(code, 0, out)
        self.assertIn("email ok", out)


class Usage(unittest.TestCase):
    def test_no_subcommand_is_usage_error(self):
        code, out = run()
        self.assertEqual(code, 2, out)
        self.assertIn("usage", out)

    def test_unknown_subcommand_is_usage_error(self):
        code, out = run("nope", "x")
        self.assertEqual(code, 2, out)

    def test_url_with_extra_args_is_usage_error(self):
        code, out = run("url", "https://github.com/MarwanShehata", "extra")
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
