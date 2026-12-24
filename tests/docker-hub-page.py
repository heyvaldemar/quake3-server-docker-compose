#!/usr/bin/env python3
"""Would Docker Hub show the whole README, with links that lead somewhere?

    python3 -I tests/docker-hub-page.py

Docker Hub keeps 25,000 bytes of a description and drops the rest without a
word, and it does not know this repository: a link to LICENSE is a 404 there.
The publish workflow sends README.md with enable-url-completion, which writes
every relative link out in full. This counts the README at that length and
fails when

  - it is over the limit, so the page would lose its end;
  - a relative link names a file this repository does not have;
  - a link inside the page names a heading it does not have;
  - the workflow no longer asks for the links to be completed.

It then plants each of the four and fails if one gets through.

Kept the same in every image repository of heyvaldemar.
"""
import os
import re
import sys

LIMIT = 25000
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPOSITORY = os.environ.get("GITHUB_REPOSITORY") or "heyvaldemar/" + os.path.basename(ROOT)
PREFIX = "https://github.com/%s/blob/main/" % REPOSITORY
# What the action takes for a relative link: anything without a colon.
LINK = re.compile(r"\]\(([^:)\s]+)(?: +\"[^\"]+\")?\)")
ASKS = "enable-url-completion: true"


def anchor(heading):
    """The name GitHub gives a heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def problems(readme, workflows):
    found = []
    prose = re.sub(r"(?ms)^```.*?^```", "", readme)
    headings = {anchor(h) for h in re.findall(r"(?m)^#{1,6} +(.+?) *#*$", prose)}
    size = len(readme.encode())
    for link in LINK.findall(readme):
        size += len(PREFIX) + (len("README.md") if link.startswith("#") else 0)
        path, _, name = link.partition("#")
        if path and not os.path.exists(os.path.join(ROOT, path)):
            found.append("a link to %s, which is not in this repository" % path)
        if not path and name not in headings:
            found.append("a link to #%s, and no heading has that name" % name)
    if size > LIMIT:
        found.append("%d bytes with the links written out; Docker Hub keeps %d" % (size, LIMIT))
    for name, text in workflows.items():
        if "peter-evans/dockerhub-description@" in text and ASKS not in text:
            found.append("%s sends the README without %s" % (name, ASKS))
    return found, size


def main():
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    folder = os.path.join(ROOT, ".github", "workflows")
    workflows = {}
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            workflows[name] = f.read()
    if not any("peter-evans/dockerhub-description@" in t for t in workflows.values()):
        sys.exit("no workflow sends the README to Docker Hub: this test is reading the wrong files")

    found, size = problems(readme, workflows)
    if found:
        sys.exit("\n".join("README.md: " + p for p in found))
    print("Docker Hub shows the whole README: %d of %d bytes, every link leads somewhere." % (size, LIMIT))

    plants = {
        "a README over the limit": (readme + "x" * LIMIT, workflows),
        "a link to a file that is not here": (readme + "\n[a](no/such/file)\n", workflows),
        "a link to a heading that is not here": (readme + "\n[a](#no-such-heading)\n", workflows),
        "a workflow that leaves the links as they are": (readme, {n: t.replace(ASKS, "") for n, t in workflows.items()}),
    }
    for what, planted in plants.items():
        if len(problems(*planted)[0]) != 1:
            sys.exit("this test did not notice " + what)
    print("Each of the %d planted faults is noticed." % len(plants))


if __name__ == "__main__":
    main()
