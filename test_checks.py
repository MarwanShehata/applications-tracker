#!/usr/bin/env python3
"""Tests for checks.py. Run with: python test_checks.py

Needs data.js next to checks.py (the repo copy), because the duplicate-URL
check reads it.
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, "checks.py")
DATA = os.path.join(HERE, "data.js")

PARTISIA_URL = "https://jobs.ashbyhq.com/partisiablockchain/7fc355e5-6020-4386-bd3c-d95d66149b08"

# The real addresses, and one-letter variants built here on purpose: the gate has to
# reject a near miss, but the repo must never hold a wrong address anyone can copy.
PORTFOLIO_HOST = "marwanshehata.is-a.dev"
GITHUB_HANDLE = "MarwanShehata"
MISSPELT_PORTFOLIO = "https://" + PORTFOLIO_HOST.replace("shehata", "shahata") + "/"
MISSPELT_GITHUB = "https://github.com/" + GITHUB_HANDLE.lower().replace("shehata", "shahata")
MISSPELT_LINKEDIN = "https://www.linkedin.com/in/" + GITHUB_HANDLE.replace("Shehata", "Shahata")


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
        code, out = run("url", MISSPELT_PORTFOLIO)
        self.assertEqual(code, 1, out)
        self.assertIn(PORTFOLIO_HOST, out)

    def test_misspelt_linkedin_fails_with_character_diff(self):
        code, out = run("url", MISSPELT_LINKEDIN)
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
        code, out = run("row", row_json(track="xx"))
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


class AiTrainingFamilyChecks(unittest.TestCase):
    """AI-training and annotation contracts are an adjacent family for that lane."""

    def test_arabic_stem_ai_trainer_passes_with_any(self):
        code, out = run("fit", "--scope", "any", "Arabic STEM AI Trainer")
        self.assertEqual(code, 0, out)
        self.assertIn("AI training", out)

    def test_ai_trainer_fails_core_scope_and_passes_any(self):
        code, out = run("fit", "AI Trainer")
        self.assertEqual(code, 1, out)
        self.assertIn("adjacent", out)
        code, out = run("fit", "--scope", "any", "AI Trainer")
        self.assertEqual(code, 0, out)

    def test_subject_matter_expert_is_not_rejected_as_senior(self):
        code, out = run("fit", "--scope", "any", "Subject Matter Expert - Arabic")
        self.assertEqual(code, 0, out)

    def test_annotator_and_data_quality_pass_with_any(self):
        for title in ("AI Annotator (Arabic)", "Data Quality Analyst",
                      "Evaluator, AI models"):
            code, out = run("fit", "--scope", "any", title)
            self.assertEqual(code, 0, out)

    def test_ai_evaluation_specialist_passes_with_any(self):
        code, out = run("fit", "--scope", "any",
                        "AI Evaluation Specialist (Arabic, Egypt) - remote")
        self.assertEqual(code, 0, out)
        self.assertIn("adjacent", out)

    def test_evaluation_specialist_without_ai_context_still_fails(self):
        code, out = run("fit", "--scope", "any", "Sales Evaluation Specialist")
        self.assertEqual(code, 1, out)

    def test_senior_ai_engineer_still_fails(self):
        code, out = run("fit", "--scope", "any", "Senior AI Engineer")
        self.assertEqual(code, 1, out)
        self.assertIn("rejected", out)

    def test_teacher_stays_rejected(self):
        code, out = run("fit", "--scope", "any", "Arabic teacher")
        self.assertEqual(code, 1, out)
        self.assertIn("tutoring", out)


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

    def test_senior_fullstack_is_allowed_with_warning(self):
        code, out = run("fit", "Senior Full Stack Engineer")
        self.assertEqual(code, 0, out)
        self.assertIn("allowed with warning", out)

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
        path = self._write("Портфолио: " + MISSPELT_PORTFOLIO + "\n")
        code, out = run("email", path)
        self.assertEqual(code, 1, out)
        self.assertIn("line 1", out)

    def test_clean_letter_passes(self):
        path = self._write("Здравствуйте!\nПортфолио: https://marwanshehata.is-a.dev/\nGitHub: https://github.com/MarwanShehata\n")
        code, out = run("email", path)
        self.assertEqual(code, 0, out)
        self.assertIn("email ok", out)


def git_env():
    """A clean git environment: no inherited GIT_* overrides, hooks enabled."""
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def g(repo, *args):
    result = subprocess.run(["git", "-C", repo] + list(args), capture_output=True,
                            text=True, env=git_env())
    if result.returncode != 0:
        raise AssertionError("git %s failed in %s: %s" % (" ".join(args), repo, result.stderr.strip()))
    return result


def seed_tracker_files(seed):
    """data.js and submissions.log trimmed to the backfilled rows.

    A fresh clone carries no claim files, and a "gate" row is only valid with the
    claim that recorded its send, so the fixture keeps just the rows the log marks
    "backfill" (those need no claim). Rows are matched to log lines by their URL.
    """
    log_source = os.path.join(HERE, "submissions.log")
    backfill_urls = set()
    kept_lines = []
    with open(log_source, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 8 and parts[7] == "backfill":
                kept_lines.append(line if line.endswith("\n") else line + "\n")
                backfill_urls.add(parts[3])
    with open(os.path.join(seed, "submissions.log"), "w", encoding="utf-8") as handle:
        handle.writelines(kept_lines)
    with open(DATA, encoding="utf-8") as handle:
        lines = handle.readlines()
    kept_rows = []
    for line in lines:
        if not line.strip().startswith("{d:"):
            kept_rows.append(line)
            continue
        match = re.search(r'u:"([^"]*)"', line)
        if match and match.group(1) in backfill_urls:
            kept_rows.append(line)
    with open(os.path.join(seed, "data.js"), "w", encoding="utf-8") as handle:
        handle.writelines(kept_rows)
    status_source = os.path.join(HERE, "status.log")
    if os.path.exists(status_source):
        kept_status = []
        with open(status_source, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip() or line.startswith("#"):
                    kept_status.append(line)
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 4 and parts[2] in backfill_urls:
                    kept_status.append(line if line.endswith("\n") else line + "\n")
        with open(os.path.join(seed, "status.log"), "w", encoding="utf-8") as handle:
            handle.writelines(kept_status)


def make_repo(testcase, rejecting=False):
    """A clone of a throwaway bare remote holding the gate files."""
    root = tempfile.mkdtemp()
    testcase.addCleanup(shutil.rmtree, root, True)
    remote = os.path.join(root, "remote.git")
    g(root, "init", "--bare", "-q", remote)
    seed = os.path.join(root, "seed")
    os.makedirs(os.path.join(seed, "claims"), exist_ok=True)
    with open(os.path.join(seed, "claims", ".gitkeep"), "w", encoding="utf-8") as handle:
        handle.write("")
    for name in ("checks.py", "apply.py", "removals.log"):
        source = os.path.join(HERE, name)
        if os.path.exists(source):
            shutil.copy(source, os.path.join(seed, name))
    seed_tracker_files(seed)
    g(seed, "init", "-q")
    g(seed, "config", "user.email", "checks@example.invalid")
    g(seed, "config", "user.name", "checks")
    g(seed, "add", "-A")
    g(seed, "commit", "-qm", "base")
    g(seed, "branch", "-M", "main")
    g(seed, "push", "-q", remote, "main")
    g(remote, "symbolic-ref", "HEAD", "refs/heads/main")
    if rejecting:
        hook = os.path.join(remote, "hooks", "pre-receive")
        with open(hook, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
    clone = os.path.join(root, "clone")
    g(root, "clone", "-q", remote, clone)
    g(clone, "config", "user.email", "checks@example.invalid")
    g(clone, "config", "user.name", "checks")
    return clone


def clone_b(clone_a):
    """A second clone of the same bare remote."""
    root = os.path.dirname(clone_a)
    remote = os.path.join(root, "remote.git")
    second = os.path.join(root, "cloneB")
    g(root, "clone", "-q", remote, second)
    g(second, "config", "user.email", "checks@example.invalid")
    g(second, "config", "user.name", "checks")
    return second


def run_in(root, *args):
    proc = subprocess.run([sys.executable, os.path.join(root, "checks.py")] + list(args),
                          capture_output=True, text=True, cwd=root)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def run_apply(root, *args):
    proc = subprocess.run([sys.executable, os.path.join(root, "apply.py")] + list(args),
                          capture_output=True, text=True, cwd=root)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def claim_files(root):
    directory = os.path.join(root, "claims")
    if not os.path.isdir(directory):
        return []
    return [name for name in os.listdir(directory) if name.endswith(".json")]


def rows_in(root):
    with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip().startswith("{d:"))


def log_lines_in(root):
    path = os.path.join(root, "submissions.log")
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip() and not line.startswith("#"))


class SubmitChecks(unittest.TestCase):
    def test_submit_writes_row_log_and_commit(self):
        root = make_repo(self)
        before_rows, before_log = rows_in(root), log_lines_in(root)
        code, out = run_in(root, "submit", "--title", "Junior Front-End Developer",
                           "--company", "Acme Robotics", "--url", "https://example.com/jobs/424242",
                           "--track", "fe", "--description", "وظيفة اختبار", "--link", "https://github.com/MarwanShehata")
        self.assertEqual(code, 0, out)
        self.assertIn("submit ok", out)
        self.assertEqual(rows_in(root), before_rows + 1)
        self.assertEqual(log_lines_in(root), before_log + 1)
        subject = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=root,
                                 capture_output=True, text=True).stdout.strip()
        self.assertTrue(subject.startswith("submit: Acme Robotics"), subject)
        with open(os.path.join(root, "submissions.log"), encoding="utf-8") as handle:
            self.assertIn("example.com/jobs/424242", handle.read())

    def test_submit_rejects_out_of_scope_title_without_writing(self):
        root = make_repo(self)
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            before = handle.read()
        code, out = run_in(root, "submit", "--title", "Senior Product Manager",
                           "--company", "Acme", "--url", "https://example.com/jobs/1", "--track", "fe")
        self.assertEqual(code, 1, out)
        self.assertIn("nothing written", out)
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_submit_rejects_duplicate_url(self):
        root = make_repo(self)
        before_rows = rows_in(root)
        code, out = run_in(root, "submit", "--title", "Front End Developer",
                           "--company", "Partisia Blockchain Applications",
                           "--url", PARTISIA_URL, "--track", "fe", "--description", "وظيفة اختبار")
        self.assertEqual(code, 1, out)
        self.assertIn("already in data.js", out)
        self.assertEqual(rows_in(root), before_rows)

    def test_submit_rejects_letter_with_eskd(self):
        root = make_repo(self)
        letter = os.path.join(root, "letter.txt")
        with open(letter, "w", encoding="utf-8") as handle:
            handle.write("Здравствуйте!\nРаботал по ЕСКД.\n")
        before_rows = rows_in(root)
        code, out = run_in(root, "submit", "--title", "Инженер-конструктор", "--company", "Acme",
                           "--url", "https://example.com/jobs/2", "--track", "me", "--description", "وظيفة اختبار", "--letter", letter)
        self.assertEqual(code, 1, out)
        self.assertIn("ЕСКД", out)
        self.assertEqual(rows_in(root), before_rows)

    def test_submit_rejects_bad_link(self):
        root = make_repo(self)
        code, out = run_in(root, "submit", "--title", "Frontend Developer", "--company", "Acme",
                           "--url", "https://example.com/jobs/3", "--track", "fe",
                           "--link", MISSPELT_GITHUB)
        self.assertEqual(code, 1, out)
        self.assertIn("canonical", out)

    def test_submit_records_letter_hash(self):
        root = make_repo(self)
        letter = os.path.join(root, "letter.txt")
        with open(letter, "w", encoding="utf-8") as handle:
            handle.write("Здравствуйте!\nПортфолио: https://marwanshehata.is-a.dev/\n")
        code, out = run_in(root, "submit", "--title", "Инженер-конструктор", "--company", "Acme Design",
                           "--url", "https://example.com/jobs/9", "--track", "me", "--description", "وظيفة اختبار", "--letter", letter)
        self.assertEqual(code, 0, out)
        with open(os.path.join(root, "submissions.log"), encoding="utf-8") as handle:
            last = [line for line in handle if line.strip() and not line.startswith("#")][-1]
        fields = last.rstrip("\n").split("\t")
        self.assertEqual(len(fields), 8, last)
        self.assertEqual(len(fields[6]), 64, fields[6])

    def test_submit_missing_flags_is_usage_error(self):
        root = make_repo(self)
        code, out = run_in(root, "submit", "--title", "Frontend Developer")
        self.assertEqual(code, 2, out)


class ApplyChecks(unittest.TestCase):
    ROW = json.dumps({"date": datetime.date.today().isoformat(), "company": "Acme Robotics",
                      "title": "Junior Front-End Developer",
                      "url": "https://example.com/jobs/777001", "track": "fe",
                      "description": "وظيفة فرونت إند مبتدئة للاختبار"}, ensure_ascii=False)

    def test_claim_then_second_claim_stops(self):
        root = make_repo(self)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        self.assertEqual(code, 0, out)
        self.assertIn("claimed, you may send", out)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        self.assertEqual(code, 1, out)
        self.assertIn("STOP", out)

    def test_claim_rejects_out_of_scope_title(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "Acme", "title": "Senior Product Manager",
                          "url": "https://example.com/jobs/777002", "track": "fe"})
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", row)
        self.assertEqual(code, 1, out)
        self.assertEqual(claim_files(root), [])

    def test_done_without_claim_fails(self):
        root = make_repo(self)
        code, out = run_apply(root, "done", "https://example.com/jobs/777003", "confirmation")
        self.assertEqual(code, 1, out)
        self.assertIn("no claim", out)

    def test_done_with_empty_proof_fails(self):
        root = make_repo(self)
        run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        code, out = run_apply(root, "done", "https://example.com/jobs/777001", "   ")
        self.assertEqual(code, 1, out)
        self.assertIn("proof", out)

    def test_pending_reports_and_clears(self):
        root = make_repo(self)
        code, out = run_apply(root, "pending")
        self.assertEqual(code, 0, out)
        self.assertIn("none", out)
        run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        code, out = run_apply(root, "pending")
        self.assertEqual(code, 1, out)
        self.assertIn("example.com/jobs/777001", out)
        code, out = run_apply(root, "done", "https://example.com/jobs/777001", "You have applied")
        self.assertEqual(code, 0, out)
        code, out = run_apply(root, "pending")
        self.assertEqual(code, 0, out)

    def test_done_refuses_a_row_without_a_description(self):
        root = make_repo(self)
        bare = json.dumps({"date": datetime.date.today().isoformat(), "company": "Bare Co",
                           "title": "Junior Front-End Developer",
                           "url": "https://example.com/jobs/bare-1", "track": "fe"}, ensure_ascii=False)
        run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", bare)
        before = rows_in(root)
        code, out = run_apply(root, "done", "https://example.com/jobs/bare-1", "You have applied")
        self.assertEqual(code, 1, out)
        self.assertIn("description (ar) is empty", out)
        self.assertEqual(rows_in(root), before, "nothing may be written")

    def test_done_accepts_a_description_flag(self):
        root = make_repo(self)
        bare = json.dumps({"date": datetime.date.today().isoformat(), "company": "Bare Co",
                           "title": "Junior Front-End Developer",
                           "url": "https://example.com/jobs/bare-2", "track": "fe"}, ensure_ascii=False)
        run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", bare)
        code, out = run_apply(root, "done", "--description", "وظيفة فرونت إند مبتدئة",
                              "https://example.com/jobs/bare-2", "You have applied")
        self.assertEqual(code, 0, out)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_done_writes_row_log_and_claim(self):
        root = make_repo(self)
        before = rows_in(root)
        run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        code, out = run_apply(root, "done", "https://example.com/jobs/777001", "You have applied")
        self.assertEqual(code, 0, out)
        self.assertEqual(rows_in(root), before + 1)
        claims = os.listdir(os.path.join(root, "claims"))
        self.assertEqual(len([name for name in claims if name.endswith(".json")]), 1)
        subject = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=root,
                                 capture_output=True, text=True).stdout.strip()
        self.assertTrue(subject.startswith("apply: Acme Robotics"), subject)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)


class OutsideOverrideChecks(unittest.TestCase):
    """An out-of-family claim needs a recorded reason, and validate enforces it."""

    ROW = json.dumps({"date": datetime.date.today().isoformat(), "company": "TJM Labs",
                      "title": "Software Engineer - Global, Remote",
                      "url": "https://example.com/jobs/outside-1", "track": "fe",
                      "description": "وظيفة هندسة برمجيات للاختبار"}, ensure_ascii=False)

    def test_outside_title_is_refused_without_the_flag(self):
        root = make_repo(self)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox", self.ROW)
        self.assertEqual(code, 1, out)
        self.assertIn("rejected", out)
        self.assertEqual(claim_files(root), [])

    def test_outside_claim_records_the_reason_and_validates(self):
        root = make_repo(self)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox",
                              "--allow-outside", "early-career role authorised on the posting body",
                              self.ROW)
        self.assertEqual(code, 0, out)
        name = claim_files(root)[0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertEqual(claim["override"]["kind"], "outside-family")
        self.assertIn("early-career", claim["override"]["reason"])
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_done_honours_the_recorded_outside_override(self):
        root = make_repo(self)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox",
                              "--allow-outside", "early-career role authorised on the posting body",
                              self.ROW)
        self.assertEqual(code, 0, out)
        before_rows = rows_in(root)
        code, out = run_apply(root, "done", "--description", "وظيفة هندسة برمجيات للاختبار",
                              "https://example.com/jobs/outside-1", "submitted on the site form")
        self.assertEqual(code, 0, out)
        self.assertEqual(rows_in(root), before_rows + 1, out)
        name = claim_files(root)[0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertEqual(claim["status"], "sent")

    def test_done_still_refuses_an_outside_title_without_an_override(self):
        root = make_repo(self)
        code, out = run_in(root, "submit", "--title", "Software Engineer - Global, Remote",
                           "--company", "TJM Labs", "--url", "https://example.com/jobs/outside-3",
                           "--track", "fe", "--description", "وظيفة هندسة برمجيات للاختبار")
        self.assertEqual(code, 1, out)
        self.assertIn("rejected", out)

    def test_validate_rejects_an_outside_override_without_a_reason(self):
        root = make_repo(self)
        path = os.path.join(root, "claims", "bad0outside0abc.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"url": "https://example.com/jobs/outside-2", "company": "TJM Labs",
                       "title": "Software Engineer - Global, Remote", "track": "fe",
                       "date": "Dec 29", "status": "abandoned", "reason": "test",
                       "override": {"kind": "outside-family"}}, handle)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("outside-family override without a reason", out)


class CorrectChecks(unittest.TestCase):
    """`correct` changes only the named fields, and the log line moves with the row."""

    def _row(self, root, url):
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            for line in handle:
                if line.strip().startswith("{d:") and url in line:
                    return line.strip()
        return ""

    def _log_line(self, root, url):
        with open(os.path.join(root, "submissions.log"), encoding="utf-8") as handle:
            for line in handle:
                if url in line:
                    return line.rstrip("\n").split("\t")
        return []

    def _first_backfill(self, root):
        with open(os.path.join(root, "submissions.log"), encoding="utf-8") as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 8 and parts[7] == "backfill":
                    return parts[3], parts[1], parts[5]
        return None, None, None

    def _iso(self, row_date):
        parsed = datetime.datetime.strptime(row_date, "%b %d")
        return "2026-%02d-%02d" % (parsed.month, parsed.day)

    def test_company_rename_moves_the_row_and_its_log_line(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--company", company + " Renamed")
        self.assertEqual(code, 0, out)
        self.assertIn(company + " Renamed", self._row(root, url))
        self.assertEqual(self._log_line(root, url)[1], company + " Renamed")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_track_change_moves_the_row_and_the_submissions_line(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        before = self._log_line(root, url)
        old_track = before[4]
        new_track = "fe" if old_track != "fe" else "me"
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--track", new_track)
        self.assertEqual(code, 0, out)
        self.assertIn('t:"%s"' % new_track, self._row(root, url))
        self.assertEqual(self._log_line(root, url)[4], new_track)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_track_change_refuses_a_value_outside_the_three(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        before = self._row(root, url)
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--track", "backend")
        self.assertEqual(code, 1, out)
        self.assertIn("is not one of", out)
        self.assertEqual(self._row(root, url), before)

    def test_track_change_refuses_the_track_the_row_already_has(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        same = self._log_line(root, url)[4]
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--track", same)
        self.assertEqual(code, 1, out)
        self.assertIn("already holds those values", out)

    def test_description_change_leaves_the_log_line_alone(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        before = self._log_line(root, url)
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--description", "وصف جديد للاختبار")
        self.assertEqual(code, 0, out)
        self.assertIn("وصف جديد للاختبار", self._row(root, url))
        self.assertEqual(self._log_line(root, url), before)

    def test_title_and_date_move_the_row_and_its_log_line(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "correct", url, self._iso(row_date),
                              "--title", "Инженер-конструктор R&D отдела",
                              "--date", "2026-12-16")
        self.assertEqual(code, 0, out)
        row = self._row(root, url)
        self.assertIn("Инженер-конструктор R&D отдела", row)
        self.assertIn('d:"Dec 16"', row)
        parts = self._log_line(root, url)
        self.assertEqual(parts[2], "Инженер-конструктор R&D отдела")
        self.assertEqual(parts[5], "Dec 16")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_bad_new_date_is_refused(self):
        root = make_repo(self)
        url, _company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--date", "16 Dec")
        self.assertEqual(code, 1, out)
        self.assertIn("new date", out)

    def test_unknown_url_is_refused(self):
        root = make_repo(self)
        code, out = run_apply(root, "correct", "https://example.com/jobs/not-here", "2026-12-26", "--company", "X")
        self.assertEqual(code, 1, out)
        self.assertIn("no row", out)

    def test_wrong_date_is_refused(self):
        root = make_repo(self)
        url, _company, _row_date = self._first_backfill(root)
        code, out = run_apply(root, "correct", url, "2026-01-01", "--company", "X")
        self.assertEqual(code, 1, out)
        self.assertIn("no row", out)

    def test_nothing_to_change_is_refused(self):
        root = make_repo(self)
        url, _company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "correct", url, self._iso(row_date))
        self.assertEqual(code, 1, out)
        self.assertIn("nothing to change", out)

    def test_non_iso_date_is_refused(self):
        root = make_repo(self)
        url, _company, _row_date = self._first_backfill(root)
        code, out = run_apply(root, "correct", url, "Dec 26", "--company", "X")
        self.assertEqual(code, 1, out)
        self.assertIn("YYYY-MM-DD", out)

    def test_ambiguous_rows_are_refused(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        path = os.path.join(root, "data.js")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        probe = ('  {d:"%s",p:"hh.ru",c:"%s",r:"Duplicate probe",ar:"وصف",cl:"x",u:"%s",s:"pending",t:"ot"},\n'
                 % (row_date, company, url))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("window.APPS = [\n", "window.APPS = [\n" + probe, 1))
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--company", "X")
        self.assertEqual(code, 1, out)
        self.assertIn("refusing to guess", out)

    def test_url_change_moves_the_row_the_log_line_and_the_claim(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "Move Co",
                          "title": "Junior Front-End Developer",
                          "url": "https://example.com/jobs/move-1", "track": "fe"}, ensure_ascii=False)
        run_apply(root, "claim", "--inbox-check", "searched inbox", row)
        code, out = run_apply(root, "done", "--description", "وظيفة للاختبار",
                              "https://example.com/jobs/move-1", "applied on the site")
        self.assertEqual(code, 0, out)
        iso = datetime.date.today().isoformat()
        code, out = run_apply(root, "correct", "https://example.com/jobs/move-1", iso,
                              "--url", "https://example.com/jobs/move-2")
        self.assertEqual(code, 0, out)
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("move-2", text)
        self.assertNotIn("move-1", text)
        with open(os.path.join(root, "submissions.log"), encoding="utf-8") as handle:
            log = handle.read()
        self.assertIn("move-2", log)
        self.assertNotIn("move-1", log)
        name = claim_files(root)[0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertEqual(claim["url"], "https://example.com/jobs/move-2")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_a_failed_validate_leaves_the_files_untouched(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        before = self._row(root, url)
        code, out = run_apply(root, "correct", url, self._iso(row_date), "--company", "  ")
        self.assertEqual(code, 1, out)
        self.assertEqual(self._row(root, url), before)


class StatusHistoryChecks(unittest.TestCase):
    """Every status change carries its timestamp, and validate holds the history honest."""

    def _first_backfill(self, root):
        with open(os.path.join(root, "submissions.log"), encoding="utf-8") as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 8 and parts[7] == "backfill":
                    return parts[3], parts[1], parts[5]
        return None, None, None

    def _iso(self, row_date):
        parsed = datetime.datetime.strptime(row_date, "%b %d")
        return "2026-%02d-%02d" % (parsed.month, parsed.day)

    def _status_lines(self, root, url=None):
        path = os.path.join(root, "status.log")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            lines = [line.rstrip("\n").split("\t") for line in handle
                     if line.strip() and not line.startswith("#")]
        if url is not None:
            lines = [parts for parts in lines if len(parts) > 2 and parts[2] == url]
        return lines

    def test_status_change_appends_a_timestamped_line_and_moves_the_row(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "status", url, self._iso(row_date), "replied",
                              "--source", "email", "--note", "acknowledgement from the recruiter")
        self.assertEqual(code, 0, out)
        lines = self._status_lines(root, url)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0][4], "replied")
        self.assertEqual(lines[0][5], "email")
        self.assertIn("acknowledgement", lines[0][6])
        self.assertRegex(lines[0][0], r"^\d{4}-\d{2}-\d{2}T")
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            row = [l for l in handle if l.strip().startswith("{d:") and url in l][0]
        self.assertIn('s:"replied"', row)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_status_change_keeps_the_row_indent(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        for step in ("replied", "interview"):
            code, out = run_apply(root, "status", url, self._iso(row_date), step,
                                  "--source", "email", "--note", "step " + step)
            self.assertEqual(code, 0, out)
            with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
                row = [l for l in handle if l.strip().startswith("{d:") and url in l][0]
            self.assertEqual(len(row) - len(row.lstrip(" ")), 2, row)

    def test_history_appends_without_changing_the_row_status(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            before_row = [l for l in handle if l.strip().startswith("{d:") and url in l][0]
        current = re.search(r's:"([^"]*)"', before_row).group(1)
        code, out = run_apply(root, "history", url, self._iso(row_date), current,
                              "--source", "email", "--at", "2026-12-20T09:00:00+03:00",
                              "--note", "backfilled from the employer message")
        self.assertEqual(code, 0, out)
        lines = self._status_lines(root)
        self.assertEqual(lines[-1][0], "2026-12-20T09:00:00+03:00")
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            after_row = [l for l in handle if l.strip().startswith("{d:") and url in l][0]
        self.assertEqual(before_row, after_row)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_history_refuses_a_status_the_row_does_not_have(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            before_row = [l for l in handle if l.strip().startswith("{d:") and url in l][0]
        current = re.search(r's:"([^"]*)"', before_row).group(1)
        other = "rejected" if current != "rejected" else "interview"
        code, out = run_apply(root, "history", url, self._iso(row_date), other,
                              "--source", "email", "--at", "2026-12-20T09:00:00+03:00")
        self.assertEqual(code, 1, out)
        self.assertIn("does not change a row's status", out)
        self.assertEqual(self._status_lines(root, url), [])

    def test_history_needs_a_timestamp(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "history", url, self._iso(row_date), "pending", "--source", "email")
        self.assertEqual(code, 1, out)
        self.assertIn("--at is required", out)

    def test_unknown_status_is_refused(self):
        root = make_repo(self)
        url, _company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "status", url, self._iso(row_date), "ghosted-forever",
                              "--source", "email")
        self.assertEqual(code, 1, out)
        self.assertIn("not one of", out)

    def test_missing_source_is_refused(self):
        root = make_repo(self)
        url, _company, row_date = self._first_backfill(root)
        code, out = run_apply(root, "status", url, self._iso(row_date), "replied")
        self.assertEqual(code, 1, out)
        self.assertIn("source", out)

    def test_setting_the_status_the_row_already_has_is_refused(self):
        root = make_repo(self)
        url, _company, row_date = self._first_backfill(root)
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            row = [l for l in handle if l.strip().startswith("{d:") and url in l][0]
        current = re.search(r's:"([^"]*)"', row).group(1)
        code, out = run_apply(root, "status", url, self._iso(row_date), current,
                              "--source", "email")
        self.assertEqual(code, 1, out)
        self.assertIn("already", out)

    def test_a_status_line_for_a_missing_row_fails_validate(self):
        root = make_repo(self)
        with open(os.path.join(root, "status.log"), "w", encoding="utf-8") as handle:
            handle.write("2026-12-29T10:00:00+03:00\tNobody Ltd\thttps://example.com/jobs/none\tDec 29\t"
                         "replied\temail\t\n")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("no row for", out)

    def test_a_removed_rows_history_does_not_fail_validate(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        with open(os.path.join(root, "status.log"), "w", encoding="utf-8") as handle:
            handle.write("2026-12-29T10:00:00+03:00\t%s\t%s\t%s\treplied\temail\t\n"
                         % (company, url, row_date))
        with open(os.path.join(root, "removals.log"), "a", encoding="utf-8") as handle:
            handle.write("2026-12-30T10:00:00+03:00\t%s\t%s\t%s\trow folded into another record\n"
                         % (company, url, row_date))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_a_row_whose_status_disagrees_with_the_history_fails_validate(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        with open(os.path.join(root, "status.log"), "w", encoding="utf-8") as handle:
            handle.write("2026-12-29T10:00:00+03:00\t%s\t%s\t%s\treplied\temail\t\n"
                         % (company, url, row_date))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("does not match the last status line", out)

    def test_out_of_order_timestamps_fail_validate(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        with open(os.path.join(root, "status.log"), "w", encoding="utf-8") as handle:
            handle.write("2026-12-29T12:00:00+03:00\t%s\t%s\t%s\treplied\temail\t\n"
                         % (company, url, row_date))
            handle.write("2026-12-29T09:00:00+03:00\t%s\t%s\t%s\tinterview\tcall\t\n"
                         % (company, url, row_date))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("earlier than the entry before it", out)

    def test_a_timestamp_without_an_offset_fails_validate(self):
        root = make_repo(self)
        url, company, row_date = self._first_backfill(root)
        with open(os.path.join(root, "status.log"), "w", encoding="utf-8") as handle:
            handle.write("2026-12-29T10:00:00\t%s\t%s\t%s\treplied\temail\t\n"
                         % (company, url, row_date))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("no timezone offset", out)

    def test_done_can_open_the_history_with_a_later_status(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "Found Co",
                          "title": "Junior Front-End Developer",
                          "url": "https://example.com/jobs/found-1", "track": "fe"}, ensure_ascii=False)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox", row)
        self.assertEqual(code, 0, out)
        code, out = run_apply(root, "done", "--description", "وظيفة للاختبار",
                              "--opening-status", "rejected", "--opening-source", "email",
                              "--applied-at", "2026-12-29T15:00:00+00:00",
                              "https://example.com/jobs/found-1", "rejection email, row added late")
        self.assertEqual(code, 0, out)
        lines = self._status_lines(root, "https://example.com/jobs/found-1")
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0][4], "rejected")
        self.assertEqual(lines[0][5], "email")
        with open(os.path.join(root, "data.js"), encoding="utf-8") as handle:
            rowline = [l for l in handle if l.strip().startswith("{d:") and "found-1" in l][0]
        self.assertIn('s:"rejected"', rowline)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_done_can_stamp_the_opening_entry_with_the_send_time(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "Late Co",
                          "title": "Junior Front-End Developer",
                          "url": "https://example.com/jobs/late-1", "track": "fe"}, ensure_ascii=False)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox", row)
        self.assertEqual(code, 0, out)
        code, out = run_apply(root, "done", "--description", "وظيفة للاختبار",
                              "--applied-at", "2026-12-29T18:02:00+03:00",
                              "https://example.com/jobs/late-1", "applied on the site")
        self.assertEqual(code, 0, out)
        lines = self._status_lines(root, "https://example.com/jobs/late-1")
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0][0], "2026-12-29T18:02:00+03:00")
        self.assertEqual(lines[0][5], "applied")

    def test_done_refuses_a_bad_applied_at(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "Late Co",
                          "title": "Junior Front-End Developer",
                          "url": "https://example.com/jobs/late-2", "track": "fe"}, ensure_ascii=False)
        run_apply(root, "claim", "--inbox-check", "searched inbox", row)
        code, out = run_apply(root, "done", "--description", "وظيفة للاختبار",
                              "--applied-at", "yesterday",
                              "https://example.com/jobs/late-2", "applied on the site")
        self.assertEqual(code, 1, out)
        self.assertIn("ISO 8601", out)

    def test_done_opens_the_history_with_the_applied_entry(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "History Co",
                          "title": "Junior Front-End Developer",
                          "url": "https://example.com/jobs/history-1", "track": "fe"}, ensure_ascii=False)
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox", row)
        self.assertEqual(code, 0, out)
        code, out = run_apply(root, "done", "--description", "وظيفة للاختبار",
                              "https://example.com/jobs/history-1", "applied on the site")
        self.assertEqual(code, 0, out)
        lines = self._status_lines(root, "https://example.com/jobs/history-1")
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0][4], "pending")
        self.assertEqual(lines[0][5], "applied")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)


class RaceAndPushChecks(unittest.TestCase):
    ROW = json.dumps({"date": datetime.date.today().isoformat(), "company": "Race Co",
                      "title": "Junior Front-End Developer",
                      "url": "https://example.com/jobs/race-1?utm_source=hh&utm_campaign=x&gh_jid=42",
                      "track": "fe"}, ensure_ascii=False)

    def test_two_clones_race_on_the_same_job(self):
        a = make_repo(self)
        b = clone_b(a)

        code_a, out_a = run_apply(a, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        self.assertEqual(code_a, 0, out_a)
        self.assertIn("claimed, you may send", out_a)

        code_b, out_b = run_apply(b, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        self.assertEqual(code_b, 1, out_b)
        self.assertIn("STOP", out_b)
        self.assertIn("Race Co", out_b)
        print("\n--- clone A ---\n" + out_a.strip() + "\n--- clone B ---\n" + out_b.strip())

    def test_claim_is_on_the_remote_after_push(self):
        a = make_repo(self)
        run_apply(a, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        remote = os.path.join(os.path.dirname(a), "remote.git")
        listing = subprocess.run(["git", "ls-tree", "-r", "--name-only", "main"], cwd=remote,
                                 capture_output=True, text=True).stdout
        self.assertIn("claims/", listing)

    def test_failed_push_leaves_no_claim(self):
        a = make_repo(self, rejecting=True)
        code, out = run_apply(a, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        self.assertEqual(code, 1, out)
        self.assertIn("STOP", out)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=a,
                                capture_output=True, text=True).stdout.strip()
        self.assertEqual([line for line in status.splitlines() if "__pycache__" not in line], [])
        log = subprocess.run(["git", "log", "--oneline"], cwd=a,
                             capture_output=True, text=True).stdout.strip().splitlines()
        self.assertEqual(len(log), 1, log)
        self.assertEqual(claim_files(a), [])

    def test_tracking_parameters_do_not_defeat_the_lock(self):
        a = make_repo(self)
        first = json.dumps({"date": datetime.date.today().isoformat(), "company": "Track Co", "title": "Frontend Developer",
                            "url": "https://example.com/jobs/77?utm_source=hh", "track": "fe"})
        second = json.dumps({"date": datetime.date.today().isoformat(), "company": "Track Co", "title": "Frontend Developer",
                             "url": "https://example.com/jobs/77?fbclid=abc", "track": "fe"})
        code, out = run_apply(a, "claim", "--inbox-check", "searched inbox for company and url", first)
        self.assertEqual(code, 0, out)
        code, out = run_apply(a, "claim", "--inbox-check", "searched inbox for company and url", second)
        self.assertEqual(code, 1, out)
        self.assertIn("STOP", out)

    def test_existing_raw_hash_claim_still_resolves(self):
        a = make_repo(self)
        url = "https://example.com/jobs/88?utm_source=x"
        raw_name = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16] + ".json"
        path = os.path.join(a, "claims", raw_name)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"url": url, "company": "Old Co", "title": "Frontend Developer",
                       "track": "fe", "date": datetime.date.today().isoformat(), "status": "sending",
                       "opened": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()},
                      handle)
        code, out = run_apply(a, "claim", "--inbox-check", "searched inbox for company and url", json.dumps({"date": datetime.date.today().isoformat(), "company": "Old Co",
                                                      "title": "Frontend Developer", "url": url,
                                                      "track": "fe"}))
        self.assertEqual(code, 1, out)
        self.assertIn("STOP", out)


class TrackAndDateChecks(unittest.TestCase):
    def test_row_accepts_ot_track(self):
        code, out = run("row", json.dumps({
            "date": datetime.date.today().isoformat(), "company": "Acme Support",
            "title": "Специалист технической поддержки", "url": "https://example.com/jobs/ot1",
            "track": "ot"}, ensure_ascii=False))
        self.assertEqual(code, 0, out)
        self.assertIn("ot", out)

    def test_claim_with_iso_date_completes(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "Iso Co",
                          "title": "Junior Front-End Developer",
                          "url": "https://example.com/jobs/iso-1", "track": "fe",
                          "description": "وظيفة فرونت إند مبتدئة للاختبار"})
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", row)
        self.assertEqual(code, 0, out)
        name = os.listdir(os.path.join(root, "claims"))[0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertRegex(claim["date"], r"^[A-Z][a-z]{2} \d{1,2}$")
        code, out = run_apply(root, "done", "https://example.com/jobs/iso-1", "You have applied")
        self.assertEqual(code, 0, out)

    def test_claim_with_tracker_date_is_rejected(self):
        root = make_repo(self)
        row = json.dumps({"date": "Dec 28", "company": "Tracker Co",
                          "title": "Junior Front-End Developer",
                          "url": "https://example.com/jobs/td-1", "track": "fe"})
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", row)
        self.assertEqual(code, 1, out)
        self.assertIn("YYYY-MM-DD", out)
        self.assertEqual(claim_files(root), [])


class SeniorAndOverrideChecks(unittest.TestCase):
    def test_senior_mechanical_in_family_passes_with_warning(self):
        code, out = run("fit", "Ведущий инженер-конструктор")
        self.assertEqual(code, 0, out)
        self.assertIn("allowed with warning", out)

    def test_row_rejects_tracker_date(self):
        code, out = run("row", json.dumps({"date": "Dec 28", "company": "Acme",
                                           "title": "Frontend Developer",
                                           "url": "https://example.com/jobs/x1", "track": "fe"}))
        self.assertEqual(code, 1, out)
        self.assertIn("YYYY-MM-DD", out)

    def test_allow_senior_records_the_override(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "КОНСОРТ",
                          "title": "Ведущий инженер-конструктор",
                          "url": "https://example.com/jobs/konsort-1", "track": "me"})
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", "--allow-senior", row)
        self.assertEqual(code, 0, out)
        name = [n for n in os.listdir(os.path.join(root, "claims")) if n.endswith(".json")][0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertEqual(claim["override"]["kind"], "senior-in-family")
        self.assertEqual(claim["override"]["title_as_posted"], "Ведущий инженер-конструктор")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)

    def test_allow_senior_refused_outside_family(self):
        root = make_repo(self)
        row = json.dumps({"date": datetime.date.today().isoformat(), "company": "Acme",
                          "title": "Senior Product Manager",
                          "url": "https://example.com/jobs/pm-1", "track": "fe"})
        code, out = run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", "--allow-senior", row)
        self.assertEqual(code, 1, out)
        self.assertEqual(claim_files(root), [])

    def test_validate_fails_an_override_outside_family(self):
        root = make_repo(self)
        path = os.path.join(root, "claims", "bad0override0abc.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"url": "https://example.com/jobs/pm-2", "company": "Acme",
                       "title": "Senior Product Manager", "track": "fe", "date": datetime.date.today().isoformat(),
                       "status": "sent", "proof": "x",
                       "override": {"kind": "senior-in-family", "title_as_posted": "Senior Product Manager"},
                       "opened": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()},
                      handle)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("senior override on a title outside both families", out)


class InboxGuardChecks(unittest.TestCase):
    ROW = json.dumps({"date": datetime.date.today().isoformat(), "company": "Guard Co",
                      "title": "Junior Front-End Developer",
                      "url": "https://example.com/jobs/guard-1", "track": "fe"}, ensure_ascii=False)

    def test_claim_without_inbox_check_fails(self):
        root = make_repo(self)
        code, out = run_apply(root, "claim", self.ROW)
        self.assertEqual(code, 1, out)
        self.assertIn("inbox", out)
        self.assertEqual(claim_files(root), [])

    def test_claim_records_the_inbox_check(self):
        root = make_repo(self)
        code, out = run_apply(root, "claim", "--inbox-check",
                              "outlook search for Guard Co and the url: no confirmation", self.ROW)
        self.assertEqual(code, 0, out)
        name = claim_files(root)[0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertIn("no confirmation", claim["inbox_check"])


class AbandonChecks(unittest.TestCase):
    ROW = json.dumps({"date": datetime.date.today().isoformat(), "company": "Система Геткурс",
                      "title": "Junior Front-End Developer",
                      "url": "https://example.com/jobs/getcourse-1", "track": "fe"}, ensure_ascii=False)

    def test_abandoned_claim_can_be_claimed_again(self):
        root = make_repo(self)
        code, out = run_apply(root, "claim", "--inbox-check",
                              "searched inbox for company and url", self.ROW)
        self.assertEqual(code, 0, out)
        code, out = run_apply(root, "abandon", "https://example.com/jobs/getcourse-1",
                              "parked on the user until the account is unblocked")
        self.assertEqual(code, 0, out)
        code, out = run_apply(root, "claim", "--inbox-check",
                              "searched again before re-claiming", self.ROW)
        self.assertEqual(code, 0, out)
        name = claim_files(root)[0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertEqual(claim["status"], "sending")
        self.assertIn("searched again", claim["inbox_check"])
        self.assertNotIn("reason", claim)

    def test_abandon_without_a_claim_fails(self):
        root = make_repo(self)
        code, out = run_apply(root, "abandon", "https://example.com/jobs/none", "no form")
        self.assertEqual(code, 1, out)
        self.assertIn("no claim", out)

    def test_abandon_with_empty_reason_fails(self):
        root = make_repo(self)
        run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        code, out = run_apply(root, "abandon", "https://example.com/jobs/getcourse-1", "  ")
        self.assertEqual(code, 1, out)
        self.assertIn("reason", out)

    def test_abandoned_claim_clears_pending_and_validates(self):
        root = make_repo(self)
        run_apply(root, "claim", "--inbox-check", "searched inbox for company and url", self.ROW)
        code, out = run_apply(root, "pending")
        self.assertEqual(code, 1, out)
        code, out = run_apply(root, "abandon", "https://example.com/jobs/getcourse-1",
                              "form demands a timed practical task of up to two hours")
        self.assertEqual(code, 0, out)
        self.assertIn("abandoned", out)
        code, out = run_apply(root, "pending")
        self.assertEqual(code, 0, out)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)
        name = [n for n in os.listdir(os.path.join(root, "claims")) if n.endswith(".json")][0]
        with open(os.path.join(root, "claims", name), encoding="utf-8") as handle:
            claim = json.load(handle)
        self.assertEqual(claim["status"], "abandoned")
        self.assertIn("timed practical task", claim["reason"])


class RemovalChecks(unittest.TestCase):
    def test_deleting_a_row_without_a_marker_fails(self):
        root = make_repo(self)
        path = os.path.join(root, "data.js")
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().split("\n")
        victim = next(line for line in lines if line.strip().startswith("{d:") and "https://" in line)
        fields = {key: value for key, value in
                  __import__("re").findall(r'(?:^|[{,])\s*([a-z]+):"((?:[^"\\]|\\.)*)"', victim.strip())}
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(line for line in lines if line != victim))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("log line without a row", out)

        with open(os.path.join(root, "removals.log"), "a", encoding="utf-8") as handle:
            handle.write("%s\t%s\t%s\t%s\tduplicate posting removed\n"
                         % (datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(),
                            fields["c"], fields["u"], fields["d"]))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)
        self.assertIn("removal markers", out)


class ClaimValidationChecks(unittest.TestCase):
    def _claim(self, root, name, payload):
        path = os.path.join(root, "claims", name)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)

    def test_sent_claim_without_row_fails(self):
        root = make_repo(self)
        self._claim(root, "abcdef0123456789.json", {
            "url": "https://example.com/ghost", "company": "Ghost Co", "title": "Frontend",
            "track": "fe", "date": datetime.date.today().isoformat(), "status": "sent", "proof": "ok",
            "opened": "2026-12-28T09:00:00+00:00", "closed": "2026-12-28T09:05:00+00:00"})
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("sent but no matching row", out)

    def test_row_without_claim_fails(self):
        root = make_repo(self)
        path = os.path.join(root, "data.js")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace("window.APPS = [\n",
                            'window.APPS = [\n  {d:"Dec 28",p:"hh.ru",c:"No Claim Co",r:"Frontend Developer",'
                            'ar:"x",cl:"x",u:"https://example.com/noclaim",s:"pending",t:"fe"},\n', 1)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("row without a claim", out)

    def test_stale_sending_claim_fails(self):
        root = make_repo(self)
        opened = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=90))
        self._claim(root, "stale0000000000.json", {
            "url": "https://example.com/stale", "company": "Stale Co", "title": "Frontend",
            "track": "fe", "date": datetime.date.today().isoformat(), "status": "sending",
            "opened": opened.replace(microsecond=0).isoformat()})
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("still 'sending'", out)
        self.assertIn("stale0000000000.json", out)

    def test_fresh_sending_claim_is_allowed(self):
        root = make_repo(self)
        self._claim(root, "fresh0000000000.json", {
            "url": "https://example.com/fresh", "company": "Fresh Co", "title": "Frontend",
            "track": "fe", "date": datetime.date.today().isoformat(), "status": "sending",
            "opened": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()})
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)


class ValidateChecks(unittest.TestCase):
    def test_clean_file_passes(self):
        root = make_repo(self)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 0, out)
        self.assertIn("validate ok", out)

    def _append_row(self, root, line):
        path = os.path.join(root, "data.js")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace("window.APPS = [\n", "window.APPS = [\n" + line + "\n", 1)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_duplicate_posting_fails(self):
        root = make_repo(self)
        self._append_row(root, '  {d:"Dec 28",p:"Ashby",c:"Partisia Blockchain Applications",'
                               'r:"Front End Developer",ar:"x",cl:"x",u:"%s",s:"pending",t:"fe"},' % PARTISIA_URL)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("duplicate posting", out)

    def test_malformed_row_fails(self):
        root = make_repo(self)
        self._append_row(root, '  {d:"Dec 32",p:"hh.ru",c:"Acme",r:"Frontend",ar:"x",cl:"x",'
                               'u:"https://example.com/x1",s:"pending",t:"xx"},')
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("track", out)
        self.assertIn("date", out)

    def test_row_with_an_empty_description_fails(self):
        root = make_repo(self)
        self._append_row(root, '  {d:"Dec 28",p:"hh.ru",c:"Acme",r:"Frontend Developer",ar:"",'
                               'cl:"x",u:"https://example.com/noar1",s:"pending",t:"fe"},')
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("description (ar) is empty", out)

    def test_row_with_a_whitespace_description_fails(self):
        root = make_repo(self)
        self._append_row(root, '  {d:"Dec 28",p:"hh.ru",c:"Acme",r:"Frontend Developer",ar:"   ",'
                               'cl:"x",u:"https://example.com/noar2",s:"pending",t:"fe"},')
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("description (ar) is empty", out)

    def test_missing_status_log_fails(self):
        root = make_repo(self)
        os.remove(os.path.join(root, "status.log"))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("status.log is missing", out)

    def test_empty_status_log_fails(self):
        root = make_repo(self)
        path = os.path.join(root, "status.log")
        with open(path, encoding="utf-8") as handle:
            header = [line for line in handle if line.startswith("#")]
        with open(path, "w", encoding="utf-8") as handle:
            handle.writelines(header)
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("status.log has no entries", out)

    def test_status_log_losing_entries_fails(self):
        root = make_repo(self)
        path = os.path.join(root, "status.log")
        with open(path, encoding="utf-8") as handle:
            lines = handle.readlines()
        entries = [i for i, line in enumerate(lines)
                   if line.strip() and not line.startswith("#")]
        self.assertGreaterEqual(len(entries), 2, "the fixture needs two status entries")
        dropped = lines.pop(entries[-1])
        with open(path, "w", encoding="utf-8") as handle:
            handle.writelines(lines)
        g(root, "commit", "-qam", "drop one status entry")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("history was lost", out)
        self.assertIn("previous commit had", out)

    def test_stray_status_log_file_fails(self):
        root = make_repo(self)
        shutil.copy(os.path.join(root, "status.log"), os.path.join(root, "status (2).log"))
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("stray status log file", out)
        self.assertIn("status (2).log", out)

    def test_row_with_an_email_fails(self):
        root = make_repo(self)
        self._append_row(root, '  {d:"Dec 28",p:"Email",c:"Acme",r:"Frontend Developer",'
                               'ar:"Applied by email to careers@acme.example",cl:"x",'
                               'u:"https://example.com/email1",s:"pending",t:"fe"},')
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("contains an email address", out)
        self.assertNotIn("careers@acme.example", out)

    def test_a_row_that_is_not_javascript_fails(self):
        root = make_repo(self)
        self._append_row(root, '  {d:"Dec 28",p:"hh.ru",c:"Acme",r:"Frontend Developer",ar:"x",'
                               'cl:"A" if 1 else "B",u:"https://example.com/js1",s:"pending",t:"fe"},')
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("does not parse as JavaScript", out)

    def test_row_without_log_line_fails(self):
        root = make_repo(self)
        self._append_row(root, '  {d:"Dec 28",p:"hh.ru",c:"No Log Co",r:"Frontend Developer",ar:"x",'
                               'cl:"x",u:"https://example.com/nolog",s:"pending",t:"fe"},')
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("row without a log line", out)

    def test_log_line_without_row_fails(self):
        root = make_repo(self)
        with open(os.path.join(root, "submissions.log"), "a", encoding="utf-8") as handle:
            handle.write("2026-12-28T10:00:00+00:00\tGhost Co\tFrontend\thttps://example.com/ghost\tfe\tDec 28\t-\tgate\n")
        code, out = run_in(root, "validate")
        self.assertEqual(code, 1, out)
        self.assertIn("log line without a row", out)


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
