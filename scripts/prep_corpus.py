#!/usr/bin/env python
"""
prep_corpus.py -- Build a training corpus from Joe's own writing.

Collects personal prose (Obsidian vault + personal-website posts), strips
frontmatter, and emits BOTH formats so either training route stays open:

  corpus/personal.parquet    single 'text' column -- the pretraining shard
                             format nanochat expects (nanochat/dataset.py:80)
  corpus/personal_sft.jsonl  {"messages":[{"role","content"},...]} -- the SFT
                             conversation format (tasks/smoltalk.py:41-46)
  corpus/MANIFEST.md         audit trail: every file taken, every file dropped,
                             and why. READ THIS before you train on the output.

INTENDED USE: a post-hoc fine-tune of an already-trained base model, not a
pretraining mix. At ~1.2M tokens against ClimbMix's ~10B, personal writing is
~0.01% of the pretraining corpus and would have no measurable effect; making it
matter would mean duplicating it hundreds of times, which produces verbatim
memorisation rather than style.

CONFIDENTIALITY -- why the exclusions are aggressive:
Trained weights are pushed to Hugging Face, a third party. Models memorise
repeated text, and a fine-tune repeats a small corpus many times. So anything
employer-related must never enter this corpus. Two independent filters run:
  1. PATH exclusion  -- directories that are known-bad or not Joe's own words
  2. CONTENT scan    -- any file mentioning employer terms is dropped whole,
                        wherever it lives, in case something was misfiled
There is deliberately NO command-line flag to disable these. If you truly need
to change them, edit the constants below, so it is a considered act.

Usage:
    python prep_corpus.py --dry-run     # stats + manifest only, writes no corpus
    python prep_corpus.py               # write corpus/ for real
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

# -----------------------------------------------------------------------------
# Configuration

DEFAULT_SOURCES = [
    # (label, path, glob)
    ("vault", Path.home() / "OneDrive/Documents/Obsidian-Vault", "**/*.md"),
    ("website", Path.home() / "Code/personal-website", "**/*.mdx"),
]

# 1. PATH EXCLUSION -- any path containing one of these segments is skipped.
#    Two reasons things appear here: employer content, or text that simply
#    isn't Joe's own writing (clipped articles, downloaded newsletters), which
#    would both dilute the voice and drag in other people's copyrighted prose.
EXCLUDE_PATH_PARTS = {
    "04-work",        # employer content -- the whole point of this filter
    "clippings",      # saved third-party articles, not his words
    "02-sources",     # newsletter/reading inbox, not his words
    "templates",      # empty scaffolding
    "node_modules",
    ".git",
    ".obsidian",
    ".next",
    "archive",
}

# 2. CONTENT SCAN -- if any of these appear (case-insensitive) the file is
#    dropped entirely, regardless of where it sits. Catches misfiled notes.
# The terms themselves name real employers and colleagues, so they live in a
# git-ignored file next to this script, one per line. The script refuses to run
# without it, so the scan can never be skipped by accident.
PRIVATE_TERMS = Path(__file__).with_name("private_terms.txt")


def load_private_terms(path=PRIVATE_TERMS):
    if not path.is_file():
        sys.exit(f"{path} is missing. It lists the employer terms to scrub (one per line); "
                 "the corpus must not be built without it.")
    terms = [t.strip().lower() for t in path.read_text(encoding="utf-8").splitlines()
             if t.strip() and not t.lstrip().startswith("#")]
    if not terms:
        sys.exit(f"{path} has no terms in it; refusing to build the corpus without the content scan.")
    return terms


EXCLUDE_CONTENT_TERMS = load_private_terms()

MIN_CHARS = 400          # below this a note is a stub, not writing
FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
CODEFENCE_RE = re.compile(r"```.*?```", re.DOTALL)


# -----------------------------------------------------------------------------

def clean_text(raw: str) -> str:
    """Strip frontmatter and Obsidian-isms, leaving readable prose."""
    text = FRONTMATTER_RE.sub("", raw)
    text = IMAGE_RE.sub("", text)
    # [[Page|shown]] -> shown ; [[Page]] -> Page
    text = WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_title(raw: str, path: Path) -> str:
    """Prefer frontmatter title, then first H1, then the filename."""
    fm = FRONTMATTER_RE.match(raw)
    if fm:
        m = re.search(r"^title:\s*['\"]?(.+?)['\"]?\s*$", fm.group(0), re.MULTILINE)
        if m:
            return m.group(1).strip()
    m = re.search(r"^#\s+(.+)$", raw, re.MULTILINE)
    if m:
        return m.group(1).strip()
    return path.stem.replace("-", " ").replace("_", " ").strip()


def path_excluded(path: Path) -> str | None:
    """Return the offending path segment, or None if the path is acceptable."""
    parts = {p.lower() for p in path.parts}
    hit = parts & EXCLUDE_PATH_PARTS
    return sorted(hit)[0] if hit else None


def content_excluded(text: str) -> str | None:
    """Return the first employer term found, or None if the file looks clean."""
    lowered = text.lower()
    for term in EXCLUDE_CONTENT_TERMS:
        if term in lowered:
            return term
    return None


def collect(sources):
    """Walk the sources, returning (kept, dropped) records."""
    kept, dropped = [], []
    for label, root, pattern in sources:
        if not root.is_dir():
            print(f"  WARNING: source not found, skipping: {root}", file=sys.stderr)
            continue
        for path in sorted(root.glob(pattern)):
            if not path.is_file():
                continue
            rel = path.relative_to(root)

            seg = path_excluded(path)
            if seg:
                dropped.append((label, rel, f"path contains '{seg}'"))
                continue
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                dropped.append((label, rel, f"unreadable: {e}"))
                continue

            term = content_excluded(raw)
            if term:
                dropped.append((label, rel, f"CONTENT match '{term}'"))
                continue

            text = clean_text(raw)
            if len(text) < MIN_CHARS:
                dropped.append((label, rel, f"too short ({len(text)} chars)"))
                continue

            kept.append({
                "label": label,
                "rel": rel,
                "title": extract_title(raw, path),
                "text": text,
            })
    return kept, dropped


def build_sft_rows(kept):
    """Turn each document into a single user/assistant exchange.

    This is a heuristic: the title becomes a prompt and the body becomes the
    reply, which teaches voice rather than knowledge. Roles must alternate
    starting with 'user' or nanochat's loader asserts (tasks/smoltalk.py:35-38).
    """
    rows = []
    for doc in kept:
        prompt = (
            f"Write something in your own voice about: {doc['title']}"
            if doc["label"] == "vault"
            else f"Write a blog post titled '{doc['title']}'."
        )
        rows.append({"messages": [
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": doc["text"]},
        ]})
    return rows


def write_manifest(path: Path, kept, dropped, total_chars):
    lines = [
        "# Corpus manifest",
        "",
        "Generated by `scripts/prep_corpus.py`. This is the audit trail for what",
        "was and was not fed into training. Employer content must never appear in",
        "the KEPT list -- if it does, stop and fix the filters before training.",
        "",
        f"- Documents kept: **{len(kept)}**",
        f"- Documents dropped: **{len(dropped)}**",
        f"- Total characters kept: **{total_chars:,}** (~{total_chars // 4:,} tokens)",
        "",
        "## Kept",
        "",
    ]
    for d in sorted(kept, key=lambda d: (d["label"], str(d["rel"]))):
        lines.append(f"- `{d['label']}/{d['rel']}` — {len(d['text']):,} chars — {d['title']}")
    lines += ["", "## Dropped", ""]
    for label, rel, reason in sorted(dropped, key=lambda r: (r[2], str(r[1]))):
        lines.append(f"- `{label}/{rel}` — {reason}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default=str(Path(__file__).resolve().parent.parent / "corpus"))
    ap.add_argument("--dry-run", action="store_true", help="Report and write MANIFEST.md only; no corpus files.")
    args = ap.parse_args()

    # The Windows console defaults to cp1252, which cannot encode characters
    # that appear in real filenames here (subscripts, dashes, emoji). Without
    # this, merely *printing* a filename crashes the run.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("Scanning sources...")
    for label, root, pattern in DEFAULT_SOURCES:
        print(f"  [{label}] {root}  ({pattern})")

    kept, dropped = collect(DEFAULT_SOURCES)
    total_chars = sum(len(d["text"]) for d in kept)

    # Loud, explicit accounting of the safety filters.
    content_hits = [r for r in dropped if r[2].startswith("CONTENT")]
    path_hits = [r for r in dropped if r[2].startswith("path contains")]

    print()
    print("=" * 68)
    print(f"  kept    : {len(kept):>5} documents, {total_chars:>9,} chars (~{total_chars // 4:,} tokens)")
    print(f"  dropped : {len(dropped):>5} documents")
    print(f"     - excluded by path    : {len(path_hits)}")
    print(f"     - excluded by content : {len(content_hits)}   <-- employer-term safety net")
    print(f"     - too short / unreadable: {len(dropped) - len(path_hits) - len(content_hits)}")
    print("=" * 68)

    # Write the manifest BEFORE any further console output. The manifest is the
    # durable audit record; cosmetic printing must never be able to lose it.
    manifest_path = out_dir / "MANIFEST.md"
    write_manifest(manifest_path, kept, dropped, total_chars)
    print(f"\nManifest written: {manifest_path}")

    if content_hits:
        print("\nFiles dropped by the employer-term scan (first 10):")
        for label, rel, reason in content_hits[:10]:
            print(f"  - {label}/{rel}  [{reason}]")
        if len(content_hits) > 10:
            print(f"  ... and {len(content_hits) - 10} more (see MANIFEST.md)")

    if not kept:
        print("\nERROR: nothing survived the filters. Check the source paths.", file=sys.stderr)
        raise SystemExit(1)

    if args.dry_run:
        print("\nDry run -- no corpus files written. Review MANIFEST.md, then re-run without --dry-run.")
        return

    # --- SFT jsonl ---
    sft_path = out_dir / "personal_sft.jsonl"
    rows = build_sft_rows(kept)
    with open(sft_path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"Wrote {len(rows):,} SFT conversations: {sft_path}")

    # --- parquet shard ---
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        print(
            "\nNOTE: pyarrow not installed, skipped the .parquet shard "
            "(the .jsonl above is the one you need for a fine-tune).\n"
            "      pip install pyarrow  -- then re-run to get it.",
            file=sys.stderr,
        )
        return

    parquet_path = out_dir / "personal.parquet"
    table = pa.table({"text": [d["text"] for d in kept]})
    pq.write_table(table, parquet_path, row_group_size=100)
    print(f"Wrote parquet shard ({len(kept):,} rows): {parquet_path}")

    print("\nDone. Read corpus/MANIFEST.md before training on any of this.")


if __name__ == "__main__":
    main()
