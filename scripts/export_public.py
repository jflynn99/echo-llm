#!/usr/bin/env python3
"""
export_public.py -- build the public snapshot of this repo (github.com/jflynn99/echo-llm).

This repo stays private and is the master copy. The public one is a clean
snapshot with no history, made from an allowlist of *committed* files at a git
ref, so nothing git-ignored (Joe's writing, generated training data, the
private scrub terms) can get in, and neither can uncommitted edits.

Before writing anything it runs a leak check over every exported file: the
terms in scripts/private_terms.txt, Joe's git email (from git config), his Windows user
folder, and token patterns. Any hit stops the export.

    python scripts/export_public.py --out ../echo-llm              # from HEAD
    python scripts/export_public.py --out ../echo-llm --ref main
    python scripts/export_public.py --list                         # just print the file list

It only writes files into --out. Committing and pushing the public repo is a
separate, deliberate step.
"""
import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# Top-level files and folders that go public. Everything else stays private.
INCLUDE = [
    "README.md", "ASSISTANT_PLAN.md", "RUNDAY.md", "POSTMORTEM.md",
    ".gitignore", ".gitattributes",
    "constitution/", "guides/", "scripts/", "results/",
]
# Joe's working drafts, and anything else that should never go out.
EXCLUDE = ["STORY.md", "WRITEUP_OUTLINE.md", "WRITEUP2_OUTLINE.md", "scripts/private_terms.txt"]

LICENSE = """MIT License (code)

Copyright (c) 2026 Joe Flynn

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

---

The MIT licence covers the code (scripts/). The written material in
constitution/ (Echo's constitution, style guide, and test prompts) is
Copyright (c) 2026 Joe Flynn, all rights reserved.
"""

README_NOTE = """> **Public snapshot.** This is a cleaned copy of a private working repo, with
> no history. Joe's personal writing, the generated training data, and the
> model weights are not included; the Hugging Face repos the scripts mention
> are private. The code is MIT; the constitution is all rights reserved (see
> `LICENSE`).

"""


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def file_list(ref):
    files = git("ls-tree", "-r", "--name-only", ref).decode("utf-8").splitlines()
    keep = [f for f in files
            if any(f == i or (i.endswith("/") and f.startswith(i)) for i in INCLUDE)
            and f not in EXCLUDE]
    return sorted(keep)


def leak_patterns():
    # The email comes from git config, so it is never written into this file.
    email = git("config", "user.email").decode().strip()
    pats = [re.escape(email), re.escape(email.split("@")[0]), r"@gmail\.com", r"[\\/]users[\\/]jflyn\b", r"\bhf_[A-Za-z0-9]{20,}",
            r"sk-ant-[A-Za-z0-9-]{10,}", r"\brpa_[A-Za-z0-9]{10,}"]
    terms_path = os.path.join(ROOT, "scripts", "private_terms.txt")
    if not os.path.isfile(terms_path):
        sys.exit(f"{terms_path} is missing; cannot run the leak check without it")
    for line in open(terms_path, encoding="utf-8"):
        t = line.strip()
        if t and not t.startswith("#"):
            pats.append(r"\b" + re.escape(t.lower()) + r"\b")
    return [re.compile(p, re.I) for p in pats]


def main():
    ap = argparse.ArgumentParser(description="Build the public snapshot")
    ap.add_argument("--ref", default="HEAD", help="git ref to export (committed files only)")
    ap.add_argument("--out", help="output folder (created; existing files are overwritten, others kept)")
    ap.add_argument("--list", action="store_true", help="print the file list and stop")
    args = ap.parse_args()

    files = file_list(args.ref)
    if args.list or not args.out:
        print("\n".join(files))
        print(f"\n{len(files)} files from {args.ref}")
        return

    pats = leak_patterns()
    contents, hits = {}, []
    for f in files:
        data = git("show", f"{args.ref}:{f}")
        contents[f] = data
        text = data.decode("utf-8", errors="replace")
        for p in pats:
            for m in p.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{f}:{line}: matches {p.pattern!r}")
    if hits:
        print("LEAK CHECK FAILED -- nothing written:")
        print("\n".join(hits[:50]))
        sys.exit(1)

    out = os.path.abspath(args.out)
    if out == ROOT or out.startswith(ROOT + os.sep):
        sys.exit("--out must be outside this repo")
    for f, data in contents.items():
        if f == "README.md":
            data = README_NOTE.encode("utf-8") + data
        path = os.path.join(out, f)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    with open(os.path.join(out, "LICENSE"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(LICENSE)
    print(f"Leak check clean. Wrote {len(files) + 1} files from {args.ref} to {out}")


if __name__ == "__main__":
    main()
