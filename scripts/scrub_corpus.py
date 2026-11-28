"""
scrub_corpus.py -- clean and chunk the personal corpus (guide 02).

Reads   corpus/personal_sft.jsonl  (243 rows from prep_corpus.py)
        corpus/MANIFEST.md         (to recover each row's source path)
Writes  corpus/personal_sft_v2.jsonl
        corpus/SCRUB_REPORT.md
Both outputs stay git-ignored (the whole corpus/ folder is).

Rules, in order:
  1. Drop rows containing Claude scaffold markers ([JOE:, > [!info], ...).
  2. Drop rows that are probably not Joe's own prose, unless whitelisted:
     01-Blog/Drafts and 01-Blog/Ideas (a mix of his drafts and Claude
     scaffolds), 03-Wiki (LLM-written summaries of other people's articles),
     and named one-offs such as saved agent output.
  3. Re-run the employer-term scan from prep_corpus.py. Any hit stops the run.
  4. Clean leftover markup (<br/> runs from Goodreads, iframes, Obsidian syntax).
  5. Drop near-duplicates (the same post in the vault and on the website).
  6. Chunk anything over --max-tokens assistant tokens, on headings then paragraphs.
  7. Assert every row renders under 2,048 tokens and ends on <|assistant_end|>.

Whitelist: one source path fragment or exact title per line in
corpus/scrub_whitelist.txt keeps a row that rule 2 would drop.

Run from the my-llm folder:
    nanochat/.venv/Scripts/python.exe scripts/scrub_corpus.py
    nanochat/.venv/Scripts/python.exe scripts/scrub_corpus.py --check
"""
import argparse
import collections
import json
import os
import random
import re
import sys

from echo_common import ROOT, read_jsonl, setup_nanochat

IN_PATH = os.path.join(ROOT, "corpus", "personal_sft.jsonl")
MANIFEST = os.path.join(ROOT, "corpus", "MANIFEST.md")
OUT_PATH = os.path.join(ROOT, "corpus", "personal_sft_v2.jsonl")
REPORT = os.path.join(ROOT, "corpus", "SCRUB_REPORT.md")
WHITELIST = os.path.join(ROOT, "corpus", "scrub_whitelist.txt")

SCAFFOLD_MARKERS = ["[JOE:", "> [!info]", "> [!note]", "Working notes", "[ASK JOE"]

# Rule 2: (path fragment, reason). Paths are compared with forward slashes, lower case.
NOT_JOE_PATHS = [
    ("01-blog/drafts/", "Drafts folder: mix of Joe's drafts and Claude scaffolds"),
    ("01-blog/ideas/", "Ideas folder: mix of Joe's notes and Claude scaffolds"),
    ("03-wiki/", "Wiki: LLM-written summaries of other people's articles"),
    ("01-blog/published/v1 prod output", "Saved agent output, not Joe's prose"),
]

# Which copy to keep when two rows are near-duplicates (lower = preferred).
SOURCE_RANK = ["content/blog/", "content/projects/", "content/books/", "01-blog/published/", "01-blog/old notes/"]

MIN_CHARS = 300
RENDER_LIMIT = 2048


# -----------------------------------------------------------------------------
# helpers

def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def load_manifest_paths():
    """The 'Kept' list in MANIFEST.md, in order: [(path, title)]."""
    kept = []
    in_kept = False
    with open(MANIFEST, encoding="utf-8") as f:
        for line in f:
            if line.startswith("## "):
                in_kept = line.strip() == "## Kept"
                continue
            if in_kept and line.startswith("- `"):
                path = line.split("`")[1].replace("\\", "/")
                title = line.rstrip("\n").split(" — ", 2)[-1]
                kept.append((path, title))
    return kept


def load_employer_terms():
    """Read EXCLUDE_CONTENT_TERMS out of prep_corpus.py without running it."""
    import ast

    src = open(os.path.join(ROOT, "scripts", "prep_corpus.py"), encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "EXCLUDE_CONTENT_TERMS" for t in node.targets
        ):
            terms = ast.literal_eval(node.value)
            assert terms and all(isinstance(t, str) for t in terms)
            return [t.lower() for t in terms]
    raise SystemExit("EXCLUDE_CONTENT_TERMS not found in scripts/prep_corpus.py")


def load_whitelist():
    if not os.path.exists(WHITELIST):
        return []
    with open(WHITELIST, encoding="utf-8") as f:
        return [l.strip().lower().replace("\\", "/") for l in f if l.strip() and not l.startswith("#")]


def clean(text):
    """Leftover markup the first pass missed. Keeps the words, drops the wrapping."""
    text = re.sub(r"<iframe\b.*?(</iframe>|/>)", "", text, flags=re.S | re.I)
    text = re.sub(r"<(img|meta|style)\b[^>]*>(.*?</style>)?", "", text, flags=re.S | re.I)
    text = re.sub(r"(\s*<br\s*/?>\s*){2,}", "\n\n", text, flags=re.I)   # Goodreads paragraph breaks
    text = re.sub(r"\s*<br\s*/?>\s*", "\n", text, flags=re.I)
    text = re.sub(r"%%.*?%%", "", text, flags=re.S)                     # Obsidian comments
    text = re.sub(r"[ \t]+\^[a-z0-9]{6}$", "", text, flags=re.M)        # block ids
    text = re.sub(r"(?<=\S)[ \t]+#[A-Za-z][\w/-]*$", "", text, flags=re.M)  # trailing #tags
    text = re.sub(r"^> \[![a-z]+\][^\n]*\n", "", text, flags=re.M | re.I)   # callout markers
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def shingles(text, n=5):
    words = norm(text).split()
    return {" ".join(words[i:i + n]) for i in range(max(1, len(words) - n + 1))}


def source_rank(path):
    p = path.lower()
    for i, frag in enumerate(SOURCE_RANK):
        if frag in p:
            return i
    return len(SOURCE_RANK)


# -----------------------------------------------------------------------------
# chunking

HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$")


def split_units(text, ntok, limit):
    """Split into pieces of at most `limit` tokens: sections, then paragraphs, then sentences."""
    sections, cur = [], []
    for line in text.split("\n"):
        if HEADING_RE.match(line) and cur:
            sections.append("\n".join(cur).strip())
            cur = []
        cur.append(line)
    if cur:
        sections.append("\n".join(cur).strip())

    units = []
    for sec in (s for s in sections if s):
        if ntok(sec) <= limit:
            units.append(sec)
            continue
        for para in (p.strip() for p in re.split(r"\n\s*\n", sec) if p.strip()):
            if ntok(para) <= limit:
                units.append(para)
                continue
            piece = ""
            for sent in re.split(r"(?<=[.!?])\s+", para):
                trial = (piece + " " + sent).strip()
                if piece and ntok(trial) > limit:
                    units.append(piece)
                    piece = sent
                else:
                    piece = trial
            if piece:
                units.append(piece)
    return units


def chunk(text, ntok, limit):
    """Greedy-pack consecutive units into chunks of at most `limit` tokens."""
    chunks, cur = [], ""
    for unit in split_units(text, ntok, limit):
        trial = (cur + "\n\n" + unit).strip()
        if cur and ntok(trial) > limit:
            chunks.append(cur)
            cur = unit
        else:
            cur = trial
    if cur:
        chunks.append(cur)
    return chunks


def chunk_prompt(first_prompt, title, text, index):
    if index == 0:
        return first_prompt
    m = HEADING_RE.match(text.split("\n", 1)[0])
    if m:
        heading = re.sub(r"[*_`]", "", m.group(1)).strip()
        return f"Write the section '{heading}' of a post titled '{title}'."
    return f"Continue the post '{title}'."


# -----------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Scrub and chunk the personal corpus")
    ap.add_argument("--max-tokens", type=int, default=1500, help="max assistant tokens per row before chunking")
    ap.add_argument("--dup-threshold", type=float, default=0.5, help="5-word shingle Jaccard above which two rows are duplicates")
    ap.add_argument("--check", action="store_true", help="render 3 random output rows with the tokenizer colours and exit")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    setup_nanochat()
    from nanochat.tokenizer import get_tokenizer

    tok = get_tokenizer()
    ntok = lambda s: len(tok.encode(s))
    assistant_end = tok.encode_special("<|assistant_end|>")

    if args.check:
        rows = read_jsonl(OUT_PATH)
        rng = random.Random(args.seed)
        for row in rng.sample(rows, 3):
            ids, mask = tok.render_conversation(row)
            print(f"\n--- {len(ids)} tokens ---")
            print(tok.visualize_tokenization(ids[:120], mask[:120]), " ...")
        return

    rows = read_jsonl(IN_PATH)
    manifest = load_manifest_paths()
    assert len(rows) == len(manifest), f"{len(rows)} rows but {len(manifest)} manifest entries; re-run prep_corpus.py"
    whitelist = load_whitelist()
    terms = load_employer_terms()

    # Join each row to its manifest entry by title. The two files are in nearly
    # the same order (a few neighbours are swapped) and some titles repeat
    # across sources, so take the nearest unused entry whose title matches.
    docs, used = [], set()
    for i, row in enumerate(rows):
        msgs = row["messages"]
        assert [m["role"] for m in msgs] == ["user", "assistant"], f"row {i}: unexpected roles"
        prompt_norm = norm(msgs[0]["content"])
        candidates = [j for j, (_, title) in enumerate(manifest)
                      if j not in used and prompt_norm.endswith(norm(title))]
        if not candidates:
            raise SystemExit(f"row {i}: no manifest entry for prompt {msgs[0]['content'][:80]!r}. Re-run prep_corpus.py")
        j = min(candidates, key=lambda j: abs(j - i))
        used.add(j)
        path, title = manifest[j]
        docs.append({"i": i, "path": path, "title": title, "prompt": msgs[0]["content"], "text": msgs[1]["content"]})
    assert len(used) == len(manifest)

    dropped = collections.OrderedDict()  # reason -> [(title, path)]

    def drop(doc, reason):
        dropped.setdefault(reason, []).append((doc["title"], doc["path"]))

    def whitelisted(doc):
        p = doc["path"].lower()
        return any(w in p or w == doc["title"].lower() for w in whitelist)

    # Rule 1: scaffold markers
    kept = []
    for d in docs:
        hit = next((m for m in SCAFFOLD_MARKERS if m in d["text"] or m in d["prompt"]), None)
        if hit:
            drop(d, f"Rule 1: contains scaffold marker `{hit}`")
        else:
            kept.append(d)

    # Rule 2: probably not Joe's prose
    docs, kept = kept, []
    for d in docs:
        reason = next((why for frag, why in NOT_JOE_PATHS if frag in d["path"].lower()), None)
        if reason and not whitelisted(d):
            drop(d, f"Rule 2: {reason}")
        else:
            kept.append(d)

    # Rule 3: employer terms. Must find nothing.
    hits = []
    for d in kept:
        low = (d["prompt"] + "\n" + d["text"]).lower()
        for t in terms:
            if t in low:
                hits.append((t, d["title"], d["path"]))
    if hits:
        for t, title, path in hits:
            print(f"EMPLOYER TERM {t!r} in {title!r} ({path})")
        raise SystemExit("Employer-term scan found hits. Nothing written. Tell Joe.")

    # Rule 4: clean
    docs, kept = kept, []
    for d in docs:
        d["text"] = clean(d["text"])
        if len(d["text"]) < MIN_CHARS:
            drop(d, f"Rule 4: under {MIN_CHARS} characters after cleaning")
        else:
            kept.append(d)

    # Rule 5: near-duplicates. Keep the preferred source, then the longer text.
    docs = sorted(kept, key=lambda d: (source_rank(d["path"]), -len(d["text"]), d["i"]))
    kept, sets = [], []
    for d in docs:
        s = shingles(d["text"])
        dup_of = None
        for other, so in zip(kept, sets):
            inter = len(s & so)
            if inter and inter / min(len(s), len(so)) >= args.dup_threshold:
                dup_of = other
                break
        if dup_of:
            drop(d, "Rule 5: near-duplicate of a kept row")
            dropped["Rule 5: near-duplicate of a kept row"][-1] = (
                f"{d['title']}  (kept: {dup_of['path']})", d["path"])
        else:
            kept.append(d)
            sets.append(s)
    kept.sort(key=lambda d: d["i"])

    # Rule 6: chunk
    out_rows, chunked = [], []
    for d in kept:
        if ntok(d["text"]) <= args.max_tokens:
            pieces = [d["text"]]
        else:
            pieces = chunk(d["text"], ntok, args.max_tokens)
            chunked.append((d["title"], len(pieces)))
        for k, piece in enumerate(pieces):
            out_rows.append({"messages": [
                {"role": "user", "content": chunk_prompt(d["prompt"], d["title"], piece, k)},
                {"role": "assistant", "content": piece},
            ]})

    # Rule 7: every row must render whole
    lengths = []
    for n, row in enumerate(out_rows):
        ids, mask = tok.render_conversation(row, max_tokens=10**9)
        assert len(ids) <= RENDER_LIMIT, f"output row {n} renders to {len(ids)} tokens (> {RENDER_LIMIT})"
        assert ids[-1] == assistant_end and mask[-1] == 1, f"output row {n} does not end on a trained <|assistant_end|>"
        assert sum(mask) > 0
        lengths.append(len(ids))
        low = json.dumps(row).lower()
        assert not any(t in low for t in terms), f"employer term in output row {n}"

    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        for row in out_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # Report
    buckets = [(0, 250), (250, 500), (500, 1000), (1000, 1500), (1500, 2049)]
    hist = [(lo, hi, sum(lo <= n < hi for n in lengths)) for lo, hi in buckets]
    n_dropped = sum(len(v) for v in dropped.values())
    lines = [
        "# Corpus scrub report", "",
        "Generated by `scripts/scrub_corpus.py`. Git-ignored with the rest of `corpus/`.", "",
        f"- Rows in: **{len(rows)}**",
        f"- Documents dropped: **{n_dropped}**",
        f"- Documents kept: **{len(kept)}**, of which **{len(chunked)}** were chunked",
        f"- Rows out: **{len(out_rows)}**",
        f"- Total tokens (rendered): **{sum(lengths):,}**; longest row **{max(lengths)}** (limit {RENDER_LIMIT})",
        f"- Employer-term scan: 0 hits ({len(terms)} terms, on every kept row and every output row)",
        f"- Whitelist entries used: {len(whitelist)}", "",
        "## Token histogram (rendered rows)", "",
        "| Tokens | Rows |", "|---|---|",
    ]
    lines += [f"| {lo}–{hi - 1} | {c} |" for lo, hi, c in hist]
    lines += ["", "## Dropped", "",
              "To keep one, add its path fragment or exact title to `corpus/scrub_whitelist.txt` "
              "(rule 2 only) and re-run.", ""]
    for reason, items in dropped.items():
        lines += [f"### {reason} ({len(items)})", ""]
        lines += [f"- {title} — `{path}`" for title, path in items]
        lines.append("")
    lines += ["## Chunked", ""]
    lines += [f"- {title} — {n} chunks" for title, n in chunked] or ["- none"]
    lines += ["", "## Kept, by source", ""]
    by_src = collections.Counter(
        next((frag for frag in SOURCE_RANK if frag in d["path"].lower()), "other") for d in kept)
    lines += [f"- `{src}` — {n}" for src, n in by_src.most_common()]
    with open(REPORT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

    print(f"rows in {len(rows)} | dropped {n_dropped} | kept {len(kept)} | chunked {len(chunked)} | rows out {len(out_rows)}")
    for reason, items in dropped.items():
        print(f"  {len(items):3d}  {reason}")
    print(f"tokens {sum(lengths):,} | longest {max(lengths)} | employer-term hits 0")
    print("histogram:", ", ".join(f"{lo}-{hi - 1}: {c}" for lo, hi, c in hist))
    print(f"wrote {os.path.relpath(OUT_PATH, ROOT)} and {os.path.relpath(REPORT, ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
