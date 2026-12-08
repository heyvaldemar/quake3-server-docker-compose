#!/usr/bin/env python3
"""Tests for scripts/make-vex.py and scripts/elf-facts.py, each failure planted.

    python3 -I tests/test_vex.py

A check that has never failed is a check nobody knows works, so every rule has
a case that breaks it: a finding nobody reviewed, a decision missing its
reason, a claim that stopped being true, a review of another upstream commit, a
standing rule that tries to say more than it can.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return json.load(fh)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()
MAKE_VEX = os.path.join(ROOT, "scripts", "make-vex.py")
COMMIT = "a" * 40


def grype(*matches):
    return {"matches": [{
        "vulnerability": {"id": cve, "severity": sev, "fix": {"state": fix}},
        "artifact": {"name": pkg, "version": "1.0", "purl": f"pkg:deb/debian/{pkg}@1.0"},
    } for cve, sev, fix, pkg in matches]}


def facts(**files):
    return {"files": {path: {"needed": f.get("needed", []), "undefined": f.get("undefined", []),
                              "defined": [], "mentions": f.get("mentions", [])}
                      for path, f in files.items()}, "unparsed": []}


CLAIMS = {"claims": [
    {"id": "no-tls", "scope": "/app/", "needed_absent": ["libssl.so.3"], "mentions_absent": ["libssl"]},
    {"id": "no-glob", "scope": "/", "imports_absent": ["^glob$"]},
]}


class MakeVex(unittest.TestCase):
    def run_vex(self, decisions, findings, image_facts=None, claims=CLAIMS, source_commit=COMMIT, extra=()):
        with tempfile.TemporaryDirectory() as tmp:
            def put(name, doc):
                path = os.path.join(tmp, name)
                with open(path, "w") as fh:
                    json.dump(doc, fh)
                return path
            scan = "pkg:oci/x?arch=amd64|" + put("grype.json", findings)
            if image_facts is not None:
                scan += "," + put("facts.json", image_facts)
            out = os.path.join(tmp, "vex.json")
            cmd = [sys.executable, "-I", MAKE_VEX, "--decisions", put("decisions.json", {"decisions": decisions}),
                   "--claims", put("claims.json", claims), "--source-commit", source_commit,
                   "--id", "https://example.test/vex", "--timestamp", "2026-12-01T00:00:00Z",
                   "--product", "pkg:oci/x@sha256%3Aindex", "--scan", scan, "--out", out, *extra]
            r = subprocess.run(cmd, capture_output=True, text=True)
            doc = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else None
            return r, doc

    def decision(self, **kw):
        d = {"vulnerability": "CVE-1", "status": "not_affected", "justification": "vulnerable_code_not_in_execute_path",
             "impact_statement": "not called", "reviewed": "2026-12-01", "evidence": "read the code"}
        d.update(kw)
        return d

    def test_an_unreviewed_finding_is_under_investigation(self):
        r, doc = self.run_vex([], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(doc["statements"][0]["status"], "under_investigation")

    def test_a_decision_gives_its_status_and_reason(self):
        r, doc = self.run_vex([self.decision()], grype(("CVE-1", "High", "wont-fix", "libc6")))
        st = doc["statements"][0]
        self.assertEqual((r.returncode, st["status"], st["justification"]), (0, "not_affected", "vulnerable_code_not_in_execute_path"))

    def test_a_high_finding_with_a_fix_and_no_decision_blocks(self):
        r, _ = self.run_vex([], grype(("CVE-1", "High", "fixed", "libc6")))
        self.assertEqual(r.returncode, 1)
        self.assertIn("BLOCKED", r.stdout)

    def test_warn_only_reports_an_unreviewed_high_finding_and_does_not_stop(self):
        r, doc = self.run_vex([], grype(("CVE-1", "High", "fixed", "libc6")), extra=["--warn-only"])
        self.assertEqual(r.returncode, 0)
        self.assertIn("WARNING (does not stop the release): CVE-1", r.stdout)
        self.assertEqual(doc["statements"][0]["status"], "under_investigation")

    def test_warn_only_never_lets_a_claim_that_stopped_holding_through(self):
        d = self.decision(vulnerability="*", package="libssl3t64", claim="no-tls")
        f = facts(**{"/app/server": {"needed": ["libssl.so.3"]}})
        r, _ = self.run_vex([d], grype(("CVE-9", "High", "wont-fix", "libssl3t64")), f, extra=["--warn-only"])
        self.assertEqual(r.returncode, 1)

    def test_a_high_finding_with_a_fix_and_a_decision_does_not_block(self):
        r, _ = self.run_vex([self.decision()], grype(("CVE-1", "High", "fixed", "libc6")))
        self.assertEqual(r.returncode, 0)

    def test_a_decision_without_its_evidence_is_refused(self):
        d = self.decision()
        del d["evidence"]
        r, _ = self.run_vex([d], grype(("CVE-1", "Low", "fixed", "libc6")))
        self.assertEqual(r.returncode, 2)

    def test_not_affected_needs_a_justification_from_the_list(self):
        r, _ = self.run_vex([self.decision(justification="because")], grype(("CVE-1", "Low", "fixed", "libc6")))
        self.assertEqual(r.returncode, 2)

    def test_affected_needs_an_action(self):
        r, _ = self.run_vex([self.decision(status="affected")], grype(("CVE-1", "Low", "fixed", "libc6")))
        self.assertEqual(r.returncode, 2)

    def test_a_decision_for_every_cve_needs_a_claim(self):
        r, _ = self.run_vex([self.decision(vulnerability="*", package="libssl3t64")], grype(("CVE-1", "Low", "fixed", "libssl3t64")))
        self.assertEqual(r.returncode, 2)

    def test_a_package_decision_applies_only_to_that_package(self):
        d = self.decision(package="libssl3t64")
        r, doc = self.run_vex([d], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        self.assertEqual(doc["statements"][0]["status"], "under_investigation")

    def test_a_claim_that_holds_lets_the_decision_stand(self):
        d = self.decision(vulnerability="*", package="libssl3t64", claim="no-tls")
        f = facts(**{"/app/server": {"needed": ["libc.so.6"]}})
        r, doc = self.run_vex([d], grype(("CVE-9", "High", "wont-fix", "libssl3t64")), f)
        self.assertEqual((r.returncode, doc["statements"][0]["status"]), (0, "not_affected"))

    def test_a_claim_that_stopped_holding_stops_the_document(self):
        d = self.decision(vulnerability="*", package="libssl3t64", claim="no-tls")
        f = facts(**{"/app/server": {"needed": ["libssl.so.3"]}})
        r, _ = self.run_vex([d], grype(("CVE-9", "High", "wont-fix", "libssl3t64")), f)
        self.assertEqual(r.returncode, 1)
        self.assertIn("claim `no-tls` does not hold", r.stdout)

    def test_a_claim_over_an_import_is_checked_too(self):
        d = self.decision(claim="no-glob")
        f = facts(**{"/usr/lib/libx.so": {"undefined": ["glob"]}})
        r, _ = self.run_vex([d], grype(("CVE-1", "Low", "fixed", "libc6")), f)
        self.assertEqual(r.returncode, 1)

    def test_a_claim_with_nothing_to_check_does_not_hold(self):
        d = self.decision(claim="no-tls")
        r, _ = self.run_vex([d], grype(("CVE-1", "Low", "fixed", "libc6")), facts(**{"/usr/lib/other.so": {}}))
        self.assertEqual(r.returncode, 1)

    def test_a_claim_without_the_facts_to_check_it_is_refused(self):
        d = self.decision(claim="no-tls")
        r, _ = self.run_vex([d], grype(("CVE-1", "Low", "fixed", "libc6")), None)
        self.assertEqual(r.returncode, 2)

    def test_a_decision_naming_a_claim_nobody_defined_is_refused(self):
        d = self.decision(claim="made-up")
        r, _ = self.run_vex([d], grype(("CVE-1", "Low", "fixed", "libc6")), facts(**{"/app/x": {}}))
        self.assertEqual(r.returncode, 2)

    def test_a_source_review_of_another_commit_stops_the_document(self):
        d = self.decision(source_commit="b" * 40)
        r, _ = self.run_vex([d], grype(("CVE-1", "Low", "fixed", "libc6")))
        self.assertEqual(r.returncode, 1)
        self.assertIn("review it again", r.stdout)

    def test_a_source_review_of_this_commit_stands(self):
        d = self.decision(source_commit=COMMIT)
        r, doc = self.run_vex([d], grype(("CVE-1", "Low", "fixed", "libc6")))
        self.assertEqual((r.returncode, doc["statements"][0]["status"]), (0, "not_affected"))

    def test_a_decision_matching_nothing_is_reported(self):
        r, _ = self.run_vex([self.decision(vulnerability="CVE-404")], grype(("CVE-1", "Low", "fixed", "libc6")))
        self.assertIn("matches no finding", r.stdout)

    def test_every_statement_names_the_index_and_the_image(self):
        r, doc = self.run_vex([], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        ids = [p["@id"] for p in doc["statements"][0]["products"]]
        self.assertEqual(ids, ["pkg:oci/x@sha256%3Aindex", "pkg:oci/x?arch=amd64"])

    def test_the_index_names_the_packages_of_every_image(self):
        r, doc = self.run_vex([], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        subs = {p["@id"]: [s["@id"] for s in p.get("subcomponents", [])] for p in doc["statements"][0]["products"]}
        self.assertEqual(subs["pkg:oci/x@sha256%3Aindex"], ["pkg:deb/debian/libc6@1.0"])
        self.assertEqual(subs["pkg:oci/x?arch=amd64"], ["pkg:deb/debian/libc6@1.0"])

    def rule(self, **kw):
        d = {"vulnerability": "*", "status": "affected", "fix": "not_available",
             "action_statement": "{package} {version} ({severity}): rebuilt every week; fixed versions: {fix_versions}",
             "reviewed": "2026-12-08", "evidence": "the scanner matched {package} {version}, which is in the image"}
        d.update(kw)
        return d

    def test_a_standing_rule_gives_affected_with_its_action_filled_in_per_finding(self):
        r, doc = self.run_vex([self.rule()], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        st = doc["statements"][0]
        self.assertEqual((r.returncode, st["status"]), (0, "affected"))
        self.assertEqual(st["action_statement"], "libc6 1.0 (low): rebuilt every week; fixed versions: none")
        self.assertIn("libc6 1.0", st["status_notes"])

    def test_a_standing_rule_names_the_fix_state_it_applies_to(self):
        r, doc = self.run_vex([self.rule()], grype(("CVE-1", "Low", "fixed", "libc6")))
        self.assertEqual(doc["statements"][0]["status"], "under_investigation")

    def test_a_standing_rule_does_not_cover_a_fix_that_exists_unless_it_says_so(self):
        r, doc = self.run_vex([self.rule()], grype(("CVE-1", "High", "fixed", "libc6")))
        self.assertEqual((r.returncode, doc["statements"][0]["status"]), (1, "under_investigation"))

    def test_a_standing_rule_for_a_fix_that_exists_still_reports_a_high_finding(self):
        rule = self.rule(fix="available")
        r, doc = self.run_vex([rule], grype(("CVE-1", "High", "fixed", "libc6")), extra=["--warn-only"])
        self.assertEqual((r.returncode, doc["statements"][0]["status"]), (0, "affected"))
        self.assertIn("WARNING (does not stop the release): CVE-1", r.stdout)
        r, _ = self.run_vex([rule], grype(("CVE-1", "High", "fixed", "libc6")))
        self.assertEqual(r.returncode, 1)

    def test_a_standing_rule_that_matches_nothing_this_week_is_not_called_stale(self):
        r, _ = self.run_vex([self.rule()], grype(("CVE-1", "Low", "fixed", "libc6")), extra=["--warn-only"])
        self.assertNotIn("matches no finding", r.stdout)

    def test_a_standing_rule_can_never_say_not_affected(self):
        r, _ = self.run_vex([self.rule(status="not_affected", justification="component_not_present", impact_statement="x")],
                            grype(("CVE-1", "Low", "not-fixed", "libc6")))
        self.assertEqual(r.returncode, 2)

    def test_a_standing_rule_needs_the_fix_state_it_applies_to(self):
        d = self.rule()
        del d["fix"]
        r, _ = self.run_vex([d], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        self.assertEqual(r.returncode, 2)

    def test_a_standing_rule_does_not_name_a_package(self):
        r, _ = self.run_vex([self.rule(package="libc6")], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        self.assertEqual(r.returncode, 2)

    def test_a_standing_rule_can_be_limited_to_a_package_type(self):
        r, doc = self.run_vex([self.rule(purl_prefix="pkg:golang/")], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        self.assertEqual(doc["statements"][0]["status"], "under_investigation")

    def test_a_reviewed_decision_beats_a_standing_rule(self):
        d = self.decision(package="libc6")
        r, doc = self.run_vex([self.rule(), d], grype(("CVE-1", "Low", "not-fixed", "libc6")))
        self.assertEqual(doc["statements"][0]["status"], "not_affected")

    def test_a_report_that_is_not_grype_output_is_refused(self):
        r, _ = self.run_vex([], {"nothing": []})
        self.assertEqual(r.returncode, 2)


class RealDecisions(unittest.TestCase):
    """The decisions and claims this repository publishes with are well formed."""

    def test_the_shipped_files_load(self):
        r = subprocess.run([sys.executable, "-I", MAKE_VEX, "--decisions", os.path.join(ROOT, "vex", "decisions.json"),
                            "--source-commit", COMMIT,
                            "--id", "x", "--timestamp", "2026-12-01T00:00:00Z", "--scan", "p|/dev/null", "--out", os.devnull],
                           capture_output=True, text=True)
        # /dev/null is not a grype report: it must fail on that, not on the decisions.
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot read /dev/null", r.stderr)

    def test_the_shipped_decisions_leave_no_finding_under_investigation(self):
        """Every severity, with and without a fix, and every kind of package gets a status."""
        decisions = load("vex", "decisions.json")["decisions"]
        for sev in ("Critical", "High", "Medium", "Low", "Negligible", "Unknown"):
            for fix in ("fixed", "not-fixed", "wont-fix"):
                for purl_kind in ("deb", "npm", "golang", "pypi", "maven", "apk"):
                    f = {"matches": [{"vulnerability": {"id": "CVE-X", "severity": sev, "fix": {"state": fix, "versions": ["9"] if fix == "fixed" else []}},
                                      "artifact": {"name": "p", "version": "1", "purl": f"pkg:{purl_kind}/x/p@1"}}]}
                    with tempfile.TemporaryDirectory() as tmp:
                        g = os.path.join(tmp, "g.json")
                        d = os.path.join(tmp, "d.json")
                        out = os.path.join(tmp, "o.json")
                        json.dump(f, open(g, "w"))
                        json.dump({"decisions": decisions}, open(d, "w"))
                        r = subprocess.run([sys.executable, "-I", MAKE_VEX, "--warn-only", "--decisions", d, "--id", "x",
                                            "--timestamp", "2026-12-01T00:00:00Z", "--scan", "p|" + g, "--out", out],
                                           capture_output=True, text=True)
                        self.assertEqual(r.returncode, 0, r.stderr)
                        st = json.load(open(out))["statements"][0]["status"]
                        self.assertNotEqual(st, "under_investigation", (sev, fix, purl_kind))

    def test_every_shipped_claim_a_decision_names_exists(self):
        decisions = load("vex", "decisions.json")["decisions"]
        claims = {c["id"] for c in (load("vex", "claims.json")["claims"] if os.path.exists(os.path.join(ROOT, "vex", "claims.json")) else [])}
        for d in decisions:
            if d.get("claim"):
                self.assertIn(d["claim"], claims)


if __name__ == "__main__":
    unittest.main(verbosity=1)
