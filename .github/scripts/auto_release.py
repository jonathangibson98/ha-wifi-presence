#!/usr/bin/env python3
"""Cut a new release of a Home Assistant integration when a merge changed its code.

Runs after every push to main, for each custom_components/<name>/manifest.json:
  * only docs, tests or workflows changed -> no new version
  * code changed and `version` changed    -> nothing to bump, you already did
  * code changed, same `version`          -> patch bump in manifest.json (+ CHANGELOG line)
Then, if there is no GitHub release for the manifest's version yet, the workflow creates it.
Prints `versions=<v1.2.3 ...>` (the manifest versions) and `bumped=yes|no`.
"""
import datetime
import glob
import json
import os
import re
import subprocess
import sys


def git(*a):
    return subprocess.run(["git", *a], check=True, capture_output=True, text=True).stdout


def show(rev, path):
    r = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


VER = re.compile(r'("version"\s*:\s*")(\d+)\.(\d+)\.(\d+)(")')


def main():
    before = os.environ.get("BEFORE", "").strip()
    if not before or set(before) == {"0"}:
        before = "HEAD~1"
    try:
        changed = git("diff", "--name-only", before, "HEAD").split()
        subjects = [s for s in git("log", "--format=%s", f"{before}..HEAD").splitlines() if s][:5]
    except subprocess.CalledProcessError:
        changed, subjects = [], []
    versions, bumped = [], []
    for mf in sorted(glob.glob("custom_components/*/manifest.json")):
        folder = os.path.dirname(mf)
        text = open(mf, encoding="utf-8").read()
        m = VER.search(text)
        if not m:
            continue
        cur = m.group(2, 3, 4)
        code = [f for f in changed if f.startswith(folder + "/") and not f.endswith(".md")]
        old = VER.search(show(before, mf) or "")
        if code and old and old.group(2, 3, 4) == cur:
            new = f"{cur[0]}.{cur[1]}.{int(cur[2]) + 1}"
            text = VER.sub(lambda x: f"{x.group(1)}{new}{x.group(5)}", text, count=1)
            open(mf, "w", encoding="utf-8").write(text)
            cur = tuple(new.split("."))
            if os.path.exists("CHANGELOG.md"):
                lines = [f"- {re.sub(r'[\r\n]+', ' ', s)}" for s in subjects] or ["- Updated files."]
                entry = f"## {new} - {datetime.date.today().isoformat()}\n\n" + "\n".join(lines) + "\n\n"
                body = open("CHANGELOG.md", encoding="utf-8").read()
                h = re.search(r"^## ", body, re.M)
                body = body[:h.start()] + entry + body[h.start():] if h else body.rstrip("\n") + "\n\n" + entry
                open("CHANGELOG.md", "w", encoding="utf-8").write(body)
            bumped.append(f"{os.path.basename(folder)} {new}")
            print(f"{folder}: -> {new}", file=sys.stderr)
        versions.append("v" + ".".join(cur))
    if bumped:
        git("add", "-A")
        git("-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit", "-m", "chore(release): " + ", ".join(bumped) + " [automatic]")
    print("bumped=" + ("yes" if bumped else "no"))
    print("versions=" + " ".join(versions))


main()
