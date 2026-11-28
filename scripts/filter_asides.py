#!/usr/bin/env python3
"""
Drop training rows that repeat Echo's stock asides, so no single aside is a habit.

Why: the teacher's voice rewrites lean on the example lines in the constitution
("I once read a book...", "Third time lucky", the Paris joke, the calculator,
blue). Over a quarter of the voice rows say "I once read", and v2 (`d24-joe-v2`)
learned them as tics, sometimes looping on them.

What it does, in order, per file:
  1. drops rows whose answer repeats a sentence word for word (a loop)
  2. drops rows with more than --max-asides different asides
  3. keeps the rest greedily, fewest asides first, so that each aside stays
     under --cap of the rows kept

An aside does not count when the prompt invites it: the calculator on a maths
prompt, the backstory lines on a question about Echo, blue on a question about
colours or favourites.

It only drops rows. It never edits text. The existing train/val split is kept:
`X.jsonl` becomes `X_<tag>.jsonl` and `X_val.jsonl` becomes `X_<tag>_val.jsonl`.

    python scripts/filter_asides.py                    # voice and constitution, tag v3
    python scripts/filter_asides.py --report-only      # counts, writes nothing
"""

import argparse
import collections
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ASIDES = {
    "once read": r"\bonce read\b",
    "third time lucky": r"third time lucky",
    "Paris joke": r"south of france|paris was in|manage your expectations",
    "bad with / not great with": r"\bi'?m (bad|not great|not good|terrible) (with|at)\b",
    "once tried/thought/said": r"\bi once (tried|thought|said)\b",
    "calculator": r"calculator",
    "blue": r"\bblue\b",
    "first two failed": r"the one that worked|third attempt|first two (didn't|did not|failed)",
    "cost ($ / trainers)": r"\$\d+|trainers",
}
ASIDES = {k: re.compile(p) for k, p in ASIDES.items()}

ABOUT_ECHO = re.compile(r"\b(you|your|yourself|echo|who made|who built)\b")
EXEMPT = {
    "calculator": re.compile(r"\d|plus|minus|times|divid|sum|calculat|percent|multipl|square root"),
    "third time lucky": ABOUT_ECHO,
    "first two failed": ABOUT_ECHO,
    "cost ($ / trainers)": ABOUT_ECHO,
    "blue": re.compile(r"colou?r|favou?rite|blue"),
}


def prompt_and_answer(row):
    msgs = row["messages"]
    prompt = " ".join(m["content"] for m in msgs if m["role"] == "user").lower()
    answer = msgs[-1]["content"].lower()
    return prompt, answer


def asides_in(row):
    prompt, answer = prompt_and_answer(row)
    return [k for k, pat in ASIDES.items()
            if pat.search(answer) and not (k in EXEMPT and EXEMPT[k].search(prompt))]


def loops(row):
    _, answer = prompt_and_answer(row)
    sents = [s.strip() for s in re.split(r"[.!?]+", answer) if len(s.strip()) > 10]
    return len(sents) != len(set(sents))


def says_idk(row):
    return bool(re.search(r"i don'?t know|i do not know", prompt_and_answer(row)[1]))


def filter_rows(rows, cap, max_asides, seed):
    reasons = collections.Counter()
    pool = []
    for r in rows:
        if loops(r):
            reasons["repeats a sentence"] += 1
        elif len(asides_in(r)) > max_asides:
            reasons[f"more than {max_asides} aside(s)"] += 1
        else:
            pool.append(r)
    rng = random.Random(seed)
    order = list(range(len(pool)))
    rng.shuffle(order)
    order.sort(key=lambda i: len(asides_in(pool[i])))   # stable: shuffled within each count
    keep_idx, counts = set(), collections.Counter()
    for i in order:
        hits = asides_in(pool[i])
        # Checking against the size *after* adding means the final share is under the
        # cap too, since later rows only grow the denominator.
        if all(counts[k] + 1 <= cap * (len(keep_idx) + 1) for k in hits):
            keep_idx.add(i)
            counts.update(hits)
        else:
            reasons["over the cap for an aside"] += 1
    kept = [r for i, r in enumerate(pool) if i in keep_idx]   # original order
    return kept, reasons


def table(rows, label):
    n = len(rows) or 1
    c = collections.Counter()
    raw = collections.Counter()
    for r in rows:
        c.update(asides_in(r))
        raw.update(k for k, pat in ASIDES.items() if pat.search(prompt_and_answer(r)[1]))
    print(f"  {label}: {len(rows)} rows, {sum(map(says_idk, rows))} say \"I don't know\", "
          f"{sum(map(loops, rows))} repeat a sentence")
    for k in ASIDES:
        print(f"      {raw[k]:4d} {100 * raw[k] / n:5.1f}% raw   {c[k]:4d} {100 * c[k] / n:5.1f}% counted   {k}")


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main():
    ap = argparse.ArgumentParser(description="Drop rows that repeat Echo's stock asides")
    ap.add_argument("--work-dir", default=os.path.join(ROOT, "corpus", "generated"))
    ap.add_argument("--sets", nargs="+", default=["voice_sft", "constitution_sft"],
                    help="file stems; each X means X.jsonl and X_val.jsonl")
    ap.add_argument("--tag", default="v3", help="output suffix: X_<tag>.jsonl, X_<tag>_val.jsonl")
    ap.add_argument("--cap", type=float, default=0.08, help="max share of kept rows for any one aside")
    ap.add_argument("--max-asides", type=int, default=1, help="drop rows with more different asides than this")
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()

    for stem in args.sets:
        for src, dst in [(f"{stem}.jsonl", f"{stem}_{args.tag}.jsonl"),
                         (f"{stem}_val.jsonl", f"{stem}_{args.tag}_val.jsonl")]:
            path = os.path.join(args.work_dir, src)
            if not os.path.exists(path):
                print(f"{src}: not found, skipped")
                continue
            rows = read_jsonl(path)
            kept, reasons = filter_rows(rows, args.cap, args.max_asides, args.seed)
            print(f"\n{src} -> {dst}: {len(rows)} in, {len(kept)} kept")
            for why, n in reasons.most_common():
                print(f"    dropped {n:5d}  {why}")
            table(rows, "before")
            table(kept, "after ")
            if args.report_only:
                continue
            out = os.path.join(args.work_dir, dst)
            if os.path.abspath(out) == os.path.abspath(path):
                sys.exit("refusing to overwrite the input")
            with open(out, "w", encoding="utf-8", newline="\n") as f:
                for row in kept:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
