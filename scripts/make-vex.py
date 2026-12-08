#!/usr/bin/env python3
"""Turns scanner findings and reviewed decisions into an OpenVEX document.

    make-vex.py --decisions vex/decisions.json --claims vex/claims.json \
        --id <iri> --timestamp <iso8601> --product <purl of the index> \
        --scan '<purl of an image>|<grype json>,<elf facts json>' [--scan ...] \
        --out vex.openvex.json [--summary summary.md]

What goes in:
  * one grype JSON report per image (`grype <image> -o json`) and the ELF
    facts of the same image (scripts/elf-facts.py);
  * vex/decisions.json, written by a person: for a CVE (and optionally one
    package) a status, the reason, and when and how it was checked;
  * vex/claims.json: checks over the ELF facts. A not_affected decision may
    rest on a claim ("nothing under /app links OpenSSL"); the claim is
    evaluated against every image it is used for, and one that does not hold
    stops the document: a sentence that has become false is never published.

What comes out: one statement per finding, with the status a person decided,
or `under_investigation` when nobody has. A finding is never given a better
status than a decision says, and a decision is never invented for it.

Two kinds of decision:
  * a decision about a CVE, or about every CVE of one package, that rests on a
    claim: `not_affected` only ever comes from one of these, with evidence;
  * a standing rule: `"vulnerability": "*"`, no package, `"status": "affected"`,
    and a `fix` (available | not_available) it applies to, optionally a
    `purl_prefix` (pkg:deb/, pkg:golang/, ...). It says what is true of every
    finding nothing better covers: the scanner matched a package that is in
    the image, and what is done about it. It can never say not_affected.
    {package}, {version}, {severity} and {fix_versions} in its texts are
    filled in per finding.

Exit status 1 when a finding of critical or high severity has a fixed version
available and no decision (a rebuild can remove it, so nothing is published
until it is rebuilt or somebody has written down why it does not apply), or
when a decision rests on a claim that does not hold for an image.
Exit status 2 on a bad decisions file or a bad report.

Standard library only; run it as `python3 -I`.
"""
import argparse
import json
import re
import sys

STATUSES = ("not_affected", "affected", "fixed", "under_investigation")
JUSTIFICATIONS = (
    "component_not_present",
    "vulnerable_code_not_present",
    "vulnerable_code_not_in_execute_path",
    "vulnerable_code_cannot_be_controlled_by_adversary",
    "inline_mitigations_already_exist",
)
BLOCKING = ("critical", "high")


def die(msg):
    print(f"make-vex: {msg}", file=sys.stderr)
    sys.exit(2)


def load_decisions(path):
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as err:
        die(f"cannot read {path}: {err}")
    out = []
    for i, d in enumerate(doc.get("decisions", [])):
        where = f"{path}: decision {i + 1} ({d.get('vulnerability', '?')})"
        for key in ("vulnerability", "status", "reviewed", "evidence"):
            if not d.get(key):
                die(f"{where}: `{key}` is missing")
        rule = d["vulnerability"] == "*" and not d.get("claim")
        if rule:
            if d["status"] != "affected" or d.get("fix") not in ("available", "not_available"):
                die(f"{where}: a decision for every CVE needs a claim that is checked; "
                    "without one it can only be an `affected` rule that names the fix state it applies to")
            if d.get("package") or d.get("packages"):
                die(f"{where}: a standing rule covers every package; a decision for one package needs a claim")
        if d.get("fix") not in (None, "available", "not_available"):
            die(f"{where}: `fix` is available or not_available")
        if d["status"] not in STATUSES:
            die(f"{where}: status `{d['status']}` is not one of {', '.join(STATUSES)}")
        if d["status"] == "not_affected":
            if d.get("justification") not in JUSTIFICATIONS:
                die(f"{where}: not_affected needs a justification from the OpenVEX list")
            if not d.get("impact_statement"):
                die(f"{where}: not_affected needs an impact_statement")
        if d["status"] == "affected" and not d.get("action_statement"):
            die(f"{where}: affected needs an action_statement")
        out.append(d)
    return out


def load_findings(path):
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as err:
        die(f"cannot read {path}: {err}")
    if "matches" not in doc:
        die(f"{path} is not a grype report: no `matches`")
    found = []
    for m in doc["matches"]:
        vuln = m["vulnerability"]
        art = m["artifact"]
        fix = vuln.get("fix") or {}
        found.append({
            "id": vuln["id"],
            "severity": (vuln.get("severity") or "unknown").lower(),
            "fixed": fix.get("state") == "fixed",
            "fix_versions": ", ".join(fix.get("versions") or []),
            "package": art["name"],
            "version": art.get("version", ""),
            "purl": art.get("purl", ""),
        })
    return found


def decide(finding, decisions):
    """The most specific decision for this finding, or None."""
    best = None
    for d in decisions:
        if d["vulnerability"] not in ("*", finding["id"]):
            continue
        pkgs = d.get("packages") or ([d["package"]] if d.get("package") else [])
        if pkgs and finding["package"] not in pkgs:
            continue
        if d.get("fix") and (d["fix"] == "available") != finding["fixed"]:
            continue
        if d.get("purl_prefix") and not finding["purl"].startswith(d["purl_prefix"]):
            continue
        # A decision for this very CVE beats one for every CVE of a package,
        # and that beats a standing rule.
        rank = (d["vulnerability"] != "*", bool(pkgs))
        if best is None or rank > best[0]:
            best = (rank, d)
    return best[1] if best else None


def fill(text, finding):
    """{package}, {version}, {severity} and {fix_versions} of one finding."""
    for key in ("package", "version", "severity", "fix_versions"):
        text = text.replace("{" + key + "}", finding.get(key) or "none")
    return text


def load_claims(path):
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as err:
        die(f"cannot read {path}: {err}")
    return {c["id"]: c for c in doc.get("claims", [])}


def claim_holds(claim, facts):
    """(True, "") or (False, why) for one claim against one image's ELF facts."""
    scope = claim.get("scope", "/app/")
    files = {p: x for p, x in facts["files"].items() if p.startswith(scope)}
    if not files:
        return False, f"no ELF file under {scope} to check"
    if facts.get("unparsed"):
        return False, "some ELF files could not be read: " + ", ".join(facts["unparsed"][:3])
    for p, x in sorted(files.items()):
        for lib in claim.get("needed_absent", []):
            if lib in x["needed"]:
                return False, f"{p} needs {lib}"
        for word in claim.get("mentions_absent", []):
            if word in x["mentions"]:
                return False, f"{p} names {word}"
        for rx in claim.get("imports_absent", []):
            for sym in x["undefined"]:
                if re.search(rx, sym):
                    return False, f"{p} imports {sym}"
    return True, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--claims")
    ap.add_argument("--source-commit", help="the upstream commit the images were built from, for decisions that rest on a source review")
    ap.add_argument("--id", required=True, dest="doc_id")
    ap.add_argument("--author", default="Vladimir Mikhalev (heyvaldemar)")
    ap.add_argument("--timestamp", required=True)
    ap.add_argument("--product", action="append", default=[], help="a purl every statement also names (the index)")
    ap.add_argument("--scan", action="append", required=True, help="<image purl>|<grype json>[,<elf facts json>]")
    ap.add_argument("--out", required=True)
    ap.add_argument("--summary")
    ap.add_argument("--warn-only", action="store_true",
                    help="a critical or high finding with a fix and no decision is reported, and does not stop the run; "
                         "a claim that does not hold always stops it")
    args = ap.parse_args()

    decisions = load_decisions(args.decisions)
    claims = load_claims(args.claims)
    used = set()
    bad_claims = []
    for d in decisions:
        if d.get("source_commit") and d["source_commit"] != args.source_commit:
            bad_claims.append((f"source review of {d['vulnerability']}", "this build", f"reviewed at upstream commit {d['source_commit'][:12]}, built from {(args.source_commit or 'an unknown commit')[:12]}: review it again"))
        if d.get("claim") and d["claim"] not in claims:
            die(f"decision for {d['vulnerability']} rests on claim `{d['claim']}`, which {args.claims or 'no claims file'} does not define")

    # (vulnerability, package, version) -> {"finding", "decision", "products": [purl]}
    rows = {}
    for scan in args.scan:
        purl, _, rest = scan.partition("|")
        path, _, facts_path = rest.partition(",")
        if not purl or not path:
            die(f"--scan wants <purl>|<grype json>[,<elf facts json>], got {scan!r}")
        if facts_path:
            try:
                with open(facts_path, encoding="utf-8") as fh:
                    facts = json.load(fh)
            except (OSError, ValueError) as err:
                die(f"cannot read {facts_path}: {err}")
            for cid in sorted({d["claim"] for d in decisions if d.get("claim")}):
                ok, why = claim_holds(claims[cid], facts)
                if not ok:
                    bad_claims.append((cid, purl, why))
        elif any(d.get("claim") for d in decisions):
            die(f"--scan {purl} has no ELF facts, and decisions rest on claims")
        for f in load_findings(path):
            key = (f["id"], f["package"], f["version"])
            row = rows.setdefault(key, {"finding": f, "products": [], "purls": []})
            if purl not in row["products"]:
                row["products"].append(purl)
            if f["purl"] and f["purl"] not in row["purls"]:
                row["purls"].append(f["purl"])

    blocked = []
    statements = []
    for key in sorted(rows):
        row = rows[key]
        f = row["finding"]
        d = decide(f, decisions)
        if d is not None:
            used.add(id(d))
        products = []
        for p in args.product + row["products"]:
            if p not in [x["@id"] for x in products]:
                products.append({"@id": p})
        # A product that is an image names the package inside it. The index
        # names the packages of every architecture it holds.
        for p in products:
            if p["@id"] in row["products"]:
                purls = [f["purl"]] if f["purl"] else []
            else:
                purls = row["purls"]
            if purls:
                p["subcomponents"] = [{"@id": x} for x in purls]
        st = {
            "vulnerability": {"name": f["id"]},
            "products": products,
            "timestamp": args.timestamp,
        }
        if d is None:
            st["status"] = "under_investigation"
            st["status_notes"] = (
                f"Reported by the scanner in {f['package']} {f['version']} "
                f"(severity {f['severity']}, fix {'available' if f['fixed'] else 'not available'}); "
                "nobody has reviewed it yet."
            )
            if f["fixed"] and f["severity"] in BLOCKING:
                blocked.append(f)
        else:
            st["status"] = d["status"]
            # A fix that exists is not a decision that makes the finding go away:
            # a standing rule says what happens, and the finding is still listed.
            if f["fixed"] and f["severity"] in BLOCKING and d["status"] == "affected" and d.get("fix") == "available":
                blocked.append(f)
            st["status_notes"] = fill(d["evidence"], f) + f" (reviewed {d['reviewed']})"
            if d["status"] == "not_affected":
                st["justification"] = d["justification"]
                st["impact_statement"] = fill(d["impact_statement"], f)
            if d["status"] == "affected":
                st["action_statement"] = fill(d["action_statement"], f)
                st["action_statement_timestamp"] = args.timestamp
        statements.append(st)

    doc = {
        "@context": "https://openvex.dev/ns/v0.2.0",
        "@id": args.doc_id,
        "author": args.author,
        "role": "Document Creator",
        "timestamp": args.timestamp,
        "version": 1,
        "tooling": "scripts/make-vex.py",
        "statements": statements,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2, sort_keys=False)
        fh.write("\n")

    # A standing rule matches nothing in a week with no such finding, which is fine.
    stale = [d for d in decisions if id(d) not in used and d.get("claim") or id(d) not in used and d["vulnerability"] != "*"]
    counts = {}
    for s in statements:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    lines = [f"{len(statements)} statements: " + (", ".join(f"{n} {k}" for k, n in sorted(counts.items())) or "no findings")]
    for d in stale:
        lines.append(f"decision for {d['vulnerability']}{' in ' + d['package'] if d.get('package') else ''} matches no finding in these images; remove it if the finding is gone")
    for cid, purl, why in bad_claims:
        lines.append(f"BLOCKED: claim `{cid}` does not hold for {purl}: {why}")
    for f in blocked:
        lines.append(f"{'WARNING (does not stop the release)' if args.warn_only else 'BLOCKED'}: {f['id']} ({f['severity']}) in {f['package']} {f['version']} has a fix and no decision that makes it go away")
    text = "\n".join(lines)
    print(text)
    if args.summary:
        with open(args.summary, "w", encoding="utf-8") as fh:
            fh.write("### VEX\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")
    sys.exit(1 if ((blocked and not args.warn_only) or bad_claims) else 0)


if __name__ == "__main__":
    main()
