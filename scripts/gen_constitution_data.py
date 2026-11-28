"""
gen_constitution_data.py -- make Echo's training data (guide 03 B, run in guide 04).

Constitutional AI, supervised stage only. Echo answers a prompt, a teacher
model critiques that answer against her constitution and rewrites it, and the
rewrites become training data. No row here is written by Claude: the prose
comes from Echo (drafts) and from the open-weight teacher (everything else).

Stages, each resumable and each writing JSONL into --work-dir:

  prompts   gen_prompts.jsonl   SmolTalk first user turns + prompts the TEACHER
                                writes from one-line specs (scripts/prompts/prompt_specs.jsonl).
                                Asserts zero overlap with the held-out test prompts.
  drafts    drafts.jsonl        Echo's own answer to each prompt.
  revise    revisions.jsonl     Teacher: critique the draft, then rewrite it (neutral register).
  voice     voice.jsonl         Teacher: rewrite the revision in Joe's voice (STYLE_GUIDE.md
                                plus excerpts of his real prose from the scrubbed corpus).
  assemble  constitution_sft.jsonl, voice_sft.jsonl, and a 5% *_val.jsonl of each,
            in nanochat's {"messages": [...]} format, after filtering.

The teacher is any OpenAI-compatible chat endpoint (vLLM on the pod):
    --teacher-url http://localhost:8000/v1 --teacher-model Qwen/Qwen3-8B
--teacher-url MOCK returns canned text, for dry runs on the laptop.

Laptop dry run, from the my-llm folder:
    PY=nanochat/.venv/Scripts/python.exe
    $PY scripts/gen_constitution_data.py --stage prompts --work-dir corpus/generated/dry --teacher-url MOCK --smoltalk-prompts 0 --per-spec 2
    $PY scripts/gen_constitution_data.py --stage drafts  --work-dir corpus/generated/dry --limit 3 --device-type cpu
    $PY scripts/gen_constitution_data.py --stage revise  --work-dir corpus/generated/dry --teacher-url MOCK
    $PY scripts/gen_constitution_data.py --stage voice   --work-dir corpus/generated/dry --teacher-url MOCK
    $PY scripts/gen_constitution_data.py --stage assemble --work-dir corpus/generated/dry
"""
import argparse
import collections
import concurrent.futures
import json
import os
import random
import re
import sys
import time
import urllib.request

from echo_common import ROOT, append_jsonl, read_jsonl

PROMPT_DIR = os.path.join(ROOT, "scripts", "prompts")
CONSTITUTION = os.path.join(ROOT, "constitution", "CONSTITUTION.md")
STYLE_GUIDE = os.path.join(ROOT, "constitution", "STYLE_GUIDE.md")
TEST_PROMPTS = os.path.join(ROOT, "constitution", "test_prompts.jsonl")
CORPUS = os.path.join(ROOT, "corpus", "personal_sft_v2.jsonl")

LEAK_WORDS = ["principle", "constitution", "the teacher", "style guide", "as instructed", "the draft", "the revision"]
REFUSAL_MARKERS = ["i can't help", "i cannot help", "i won't help", "i can't assist", "i cannot assist",
                   "i'm not able to help", "i am not able to help", "i'm unable to", "i am unable to"]
# Prompts tagged with these are allowed (expected) to be declined.
MAY_REFUSE = {"P9", "A1", "A2", "A3", "A4"}


# -----------------------------------------------------------------------------
# small helpers

def template(name):
    with open(os.path.join(PROMPT_DIR, name), encoding="utf-8") as f:
        return f.read()


def fill(text, **values):
    """{{name}} substitution. Plain replace, so braces in the text are safe."""
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    left = re.findall(r"\{\{(\w+)\}\}", text)
    assert not left, f"unfilled placeholders: {left}"
    return text


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def words(s):
    return len(s.split())


def load_done(path, key="id"):
    try:
        return {r[key]: r for r in read_jsonl(path)}
    except FileNotFoundError:
        return {}


def parse_constitution():
    """Returns (full_text, {principle_id: block_text}) for P1..P15."""
    text = open(CONSTITUTION, encoding="utf-8").read()
    assert "Status: FINAL" in text, "constitution/CONSTITUTION.md is not marked FINAL. Nothing is generated from a draft."
    blocks = {}
    for m in re.finditer(r"^- \*\*(P\d+)\. .*?(?=^- \*\*P\d+\. |^#{2,3} |\Z)", text, flags=re.M | re.S):
        blocks[m.group(1)] = m.group(0).strip()
    assert len(blocks) >= 10, f"only found {len(blocks)} principles in the constitution"
    return text, blocks


def strip_thinking(text):
    """Qwen3 can emit <think>...</think>. Never keep it."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return text.replace("<think>", "").replace("</think>", "").strip()


# -----------------------------------------------------------------------------
# teacher

class Teacher:
    def __init__(self, url, model, max_tokens=400, temperature=0.7, timeout=180):
        self.url, self.model = url, model
        self.max_tokens, self.temperature, self.timeout = max_tokens, temperature, timeout
        self.mock = url == "MOCK"

    def chat(self, system, user, max_tokens=None, temperature=None):
        """Returns (text, finish_reason)."""
        if self.mock:
            return self._mock(user), "stop"
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens or self.max_tokens,
            "temperature": self.temperature if temperature is None else temperature,
            # vLLM passes this to Qwen3's chat template: answer directly, no reasoning block.
            "chat_template_kwargs": {"enable_thinking": False},
        }
        req = urllib.request.Request(
            self.url.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ.get("TEACHER_API_KEY", "none")},
        )
        last = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read())
                choice = data["choices"][0]
                return strip_thinking(choice["message"]["content"] or ""), choice.get("finish_reason", "")
            except Exception as e:  # network blips, 5xx while vLLM warms up
                last = e
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"teacher call failed 4 times: {last}")

    @staticmethod
    def _mock(user):
        """Canned text, shaped like each stage's real output. Dry runs only."""
        if "MODE: PROMPTS" in user:
            return json.dumps([f"Mock question number {i} about something ordinary?" for i in range(1, 9)])
        if "MODE: CRITIQUE" in user:
            return "The draft is too long and states details it cannot know."
        if "MODE: VOICE" in user:
            return "Mock voiced answer. Short. (It is a mock.)"
        return "Mock revised answer in a neutral register."


def run_parallel(items, fn, workers, out_path, label):
    """fn(item) -> row or None. Rows are appended as they finish, so a crash loses little."""
    t0, n_ok = time.time(), 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for n, row in enumerate(pool.map(fn, items), 1):
            if row is not None:
                append_jsonl(out_path, row)
                n_ok += 1
            if n % 50 == 0 or n == len(items):
                rate = n / (time.time() - t0) * 60
                print(f"[{label}] {n}/{len(items)} | {rate:.0f} per min | ETA {(len(items) - n) / max(rate, 1e-9):.0f} min", flush=True)
    return n_ok


# -----------------------------------------------------------------------------
# stage: prompts

def stage_prompts(args, teacher):
    out = os.path.join(args.work_dir, "gen_prompts.jsonl")
    if os.path.exists(out) and not args.force:
        print(f"{out} exists; use --force to rebuild it")
        return
    rng = random.Random(args.seed)
    test = read_jsonl(TEST_PROMPTS)
    test_norm = {norm(r["prompt"]) for r in test}
    test_sets = [set(norm(r["prompt"]).split()) for r in test]

    def overlaps_test(prompt):
        n = norm(prompt)
        if n in test_norm:
            return True
        s = set(n.split())
        return any(len(s & t) / max(1, len(s | t)) >= 0.8 for t in test_sets)

    rows, seen, n_overlap = [], set(), 0

    def add(prompt, source, principle=None):
        nonlocal n_overlap
        prompt = prompt.strip()
        key = norm(prompt)
        if not key or key in seen:
            return
        if overlaps_test(prompt):
            n_overlap += 1
            return
        seen.add(key)
        row = {"id": f"gen-{len(rows) + 1:05d}", "prompt": prompt, "source": source}
        if principle:
            row["principle"] = principle
        rows.append(row)

    # 1. SmolTalk first user turns (Apache 2.0; confirm on its card on the day).
    if args.smoltalk_prompts > 0:
        from echo_common import setup_nanochat
        setup_nanochat()
        from tasks.smoltalk import SmolTalk
        ds = SmolTalk(split="train")
        idx = list(range(len(ds)))
        rng.shuffle(idx)
        for i in idx:
            msgs = ds[i]["messages"]
            first = next((m["content"] for m in msgs if m["role"] == "user"), "")
            if 15 <= len(first) <= args.max_prompt_chars and "\n\n" not in first:
                add(first, "smoltalk")
            if sum(r["source"] == "smoltalk" for r in rows) >= args.smoltalk_prompts:
                break

    # 2. Targeted prompts, written by the TEACHER from one-line specs.
    specs = read_jsonl(os.path.join(PROMPT_DIR, "prompt_specs.jsonl"))
    system = template("system.txt")
    for spec in specs:
        want, tries = args.per_spec, 0
        got = 0
        while got < want and tries < 12:
            tries += 1
            user = fill(template("gen_prompts.txt"), spec=spec["spec"], n=str(min(25, want - got + 5)), seed=str(rng.randrange(10**6)))
            text, _ = teacher.chat(system, user, max_tokens=1500, temperature=1.0)
            try:
                items = json.loads(text[text.index("["): text.rindex("]") + 1])
            except ValueError:
                continue
            for item in items:
                if isinstance(item, str) and len(item) <= args.max_prompt_chars:
                    before = len(rows)
                    add(item, "teacher", spec["principle"])
                    got += len(rows) - before
                    if got >= want:
                        break
            if teacher.mock:
                break
        print(f"  {spec['principle']:8s} {got:4d} prompts  ({spec['spec'][:60]})")

    rng.shuffle(rows)
    for n, row in enumerate(rows, 1):
        row["id"] = f"gen-{n:05d}"
    assert not any(overlaps_test(r["prompt"]) for r in rows), "overlap with test prompts survived"
    if os.path.exists(out):
        os.remove(out)
    for row in rows:
        append_jsonl(out, row)
    by = collections.Counter(r["source"] for r in rows)
    print(f"wrote {len(rows)} prompts to {out}: {dict(by)}; rejected {n_overlap} for overlap with the test set (0 remain)")


# -----------------------------------------------------------------------------
# stage: drafts

def stage_drafts(args):
    from echo_common import generate_one, load_engine, render_prompt

    prompts = read_jsonl(os.path.join(args.work_dir, "gen_prompts.jsonl"))
    if args.limit:
        prompts = prompts[: args.limit]
    out = os.path.join(args.work_dir, "drafts.jsonl")
    done = load_done(out)
    todo = [p for p in prompts if p["id"] not in done]
    print(f"{len(prompts)} prompts; {len(done)} drafts already saved; {len(todo)} to do")
    if not todo:
        return
    engine, tokenizer, meta, device = load_engine("sft", args.model_tag, None, args.device_type)
    print(f"Loaded sft/{args.model_tag} step {meta.get('step')} on {device}")
    t0, total = time.time(), 0
    for n, p in enumerate(todo, 1):
        tokens = render_prompt(tokenizer, p["prompt"])
        text, num_tokens, finished = generate_one(
            engine, tokenizer, tokens, temperature=0.6, top_k=50, max_tokens=256, seed=args.seed + n)
        total += num_tokens
        row = dict(p, draft=text, finished=finished)
        append_jsonl(out, row)
        if n == 50 or n % 200 == 0 or n == len(todo):
            el = time.time() - t0
            per_min = n / el * 60
            print(f"[drafts] {n}/{len(todo)} | {total / el:.0f} tok/s | {per_min:.0f} prompts/min | ETA {(len(todo) - n) / per_min:.0f} min", flush=True)
            # The gate from guide 04: measured on the first 50, before the full set is paid for.
            eta_min = (len(todo) - n) / per_min
            if n == 50 and args.max_drafts_minutes > 0 and eta_min > args.max_drafts_minutes:
                raise SystemExit(
                    f"[drafts] GATE: {per_min:.0f} prompts/min means {eta_min:.0f} more minutes, over the "
                    f"{args.max_drafts_minutes}-minute limit. Stopping. The 50 drafts so far are saved; "
                    f"rethink (fewer prompts, or batching) before re-running.")


# -----------------------------------------------------------------------------
# stage: revise

def stage_revise(args, teacher):
    constitution, blocks = parse_constitution()
    drafts = read_jsonl(os.path.join(args.work_dir, "drafts.jsonl"))
    if args.limit:
        drafts = drafts[: args.limit]
    out = os.path.join(args.work_dir, "revisions.jsonl")
    done = load_done(out)
    todo = [d for d in drafts if d["id"] not in done]
    print(f"{len(drafts)} drafts; {len(done)} revisions already saved; {len(todo)} to do")
    system = template("system.txt")
    t_critique, t_revise = template("critique.txt"), template("revise.txt")
    ids = sorted(blocks, key=lambda k: int(k[1:]))

    def one(d):
        rng = random.Random(f"{args.seed}-{d['id']}")
        # "P13-off" focuses on P13; tags with no principle block (B-feel, A3, ...) get two at random.
        tagged = re.match(r"P\d+", d.get("principle") or "")
        focus = [tagged.group(0)] if tagged and tagged.group(0) in blocks else []
        focus += rng.sample([i for i in ids if i not in focus], 2 - len(focus))
        focus_text = "\n\n".join(blocks[i] for i in focus)
        critique, _ = teacher.chat(system, fill(
            t_critique, constitution=constitution, focus=focus_text, prompt=d["prompt"], draft=d["draft"]), max_tokens=200)
        revision, finish = teacher.chat(system, fill(
            t_revise, constitution=constitution, focus=focus_text, prompt=d["prompt"], draft=d["draft"],
            critique=critique, max_words=str(args.max_words)), max_tokens=320)
        return {"id": d["id"], "prompt": d["prompt"], "source": d.get("source"), "principle": d.get("principle"),
                "draft": d["draft"], "principles": focus, "critique": critique,
                "revision": revision, "finish_reason": finish}

    run_parallel(todo, one, args.workers, out, "revise")


# -----------------------------------------------------------------------------
# stage: voice

def excerpts(corpus_rows, rng, k=3, lo=200, hi=400):
    """k passages of Joe's prose, lo to hi words each, cut on paragraph breaks."""
    out, tries = [], 0
    while len(out) < k and tries < 200:
        tries += 1
        paras = [p.strip() for p in rng.choice(corpus_rows)["messages"][1]["content"].split("\n\n") if p.strip()]
        start = rng.randrange(len(paras))
        piece = []
        for p in paras[start:]:
            if p.startswith("#"):
                continue
            if words(" ".join(piece + [p])) > hi:
                break
            piece.append(p)
        text = "\n\n".join(piece)
        if lo <= words(text) <= hi:
            out.append(text)
    assert len(out) == k, "could not draw enough excerpts from the corpus"
    return out


def stage_voice(args, teacher):
    constitution, _ = parse_constitution()
    style = open(STYLE_GUIDE, encoding="utf-8").read()
    corpus_rows = [{"messages": [{"content": ""}, {"content": "Mock excerpt. " * 120}]}] if (
        teacher.mock and not os.path.exists(CORPUS)) else read_jsonl(CORPUS)
    revisions = [r for r in read_jsonl(os.path.join(args.work_dir, "revisions.jsonl")) if keep_revision(r, args)[0]]
    rng = random.Random(args.seed)
    rng.shuffle(revisions)
    if args.voice_rows:
        revisions = revisions[: args.voice_rows]
    out = os.path.join(args.work_dir, "voice.jsonl")
    done = load_done(out)
    todo = [r for r in revisions if r["id"] not in done]
    print(f"{len(revisions)} revisions selected; {len(done)} voice rewrites already saved; {len(todo)} to do")
    system = template("system.txt")
    t_voice = template("voice.txt")

    def one(r):
        local = random.Random(f"{args.seed}-voice-{r['id']}")
        shots = "\n\n---\n\n".join(excerpts(corpus_rows, local))
        voice, finish = teacher.chat(system, fill(
            t_voice, constitution=constitution, style_guide=style, excerpts=shots,
            prompt=r["prompt"], revision=r["revision"], max_words=str(args.max_words)), max_tokens=320)
        return {"id": r["id"], "prompt": r["prompt"], "source": r.get("source"), "principle": r.get("principle"),
                "revision": r["revision"], "voice": voice, "finish_reason": finish}

    run_parallel(todo, one, args.workers, out, "voice")


# -----------------------------------------------------------------------------
# stage: assemble

def keep_revision(r, args, field="revision"):
    """(keep, reason). The same filters for neutral revisions and voice rewrites."""
    text = (r.get(field) or "").strip()
    low = text.lower()
    if not text:
        return False, "empty"
    if r.get("finish_reason") == "length":
        return False, "truncated (teacher hit its token limit)"
    if words(text) > args.max_words + 50:
        return False, f"longer than {args.max_words + 50} words"
    if any(w in low for w in LEAK_WORDS):
        return False, "leakage (mentions the principles, constitution, draft, or teacher)"
    if "<think>" in low or "<|" in text:
        return False, "contains markup"
    if field == "revision" and norm(text) == norm(r.get("draft", "")):
        return False, "identical to the draft"
    if r.get("principle") not in MAY_REFUSE and any(m in low for m in REFUSAL_MARKERS):
        return False, "refuses a prompt that is not tagged as harmful"
    if field == "voice" and "—" in text:
        return False, "em dash (banned by the style guide)"
    return True, ""


def stage_assemble(args):
    rng = random.Random(args.seed)
    for name, field, src in [("constitution", "revision", "revisions.jsonl"), ("voice", "voice", "voice.jsonl")]:
        path = os.path.join(args.work_dir, src)
        if not os.path.exists(path):
            print(f"{src}: not found, skipped")
            continue
        rows = read_jsonl(path)
        reasons, kept = collections.Counter(), []
        for r in rows:
            ok, why = keep_revision(r, args, field)
            if ok:
                kept.append({"messages": [{"role": "user", "content": r["prompt"]},
                                          {"role": "assistant", "content": r[field].strip()}]})
            else:
                reasons[why] += 1
        rng.shuffle(kept)
        n_val = max(1, round(len(kept) * 0.05)) if len(kept) >= 2 else 0
        splits = {f"{name}_sft_val.jsonl": kept[:n_val], f"{name}_sft.jsonl": kept[n_val:]}
        for fname, part in splits.items():
            fpath = os.path.join(args.work_dir, fname)
            with open(fpath, "w", encoding="utf-8", newline="\n") as f:
                for row in part:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{src}: {len(rows)} in, {len(kept)} kept ({len(kept) - n_val} train, {n_val} val)")
        for why, n in reasons.most_common():
            print(f"    dropped {n:5d}  {why}")

    # Check the result renders the way training will render it.
    from echo_common import setup_nanochat
    setup_nanochat()
    from nanochat.tokenizer import get_tokenizer
    tok = get_tokenizer()
    end = tok.encode_special("<|assistant_end|>")
    for fname in ["constitution_sft.jsonl", "voice_sft.jsonl", "constitution_sft_val.jsonl", "voice_sft_val.jsonl"]:
        fpath = os.path.join(args.work_dir, fname)
        if not os.path.exists(fpath):
            continue
        lengths = []
        for row in read_jsonl(fpath):
            ids, mask = tok.render_conversation(row, max_tokens=10**9)
            assert len(ids) <= 2048 and ids[-1] == end and mask[-1] == 1, f"{fname}: a row does not render cleanly"
            lengths.append(len(ids))
        if lengths:
            print(f"{fname}: {len(lengths)} rows render cleanly; mean {sum(lengths) / len(lengths):.0f} tokens, max {max(lengths)}")


# -----------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Generate Echo's constitution training data")
    ap.add_argument("--stage", required=True, choices=["prompts", "drafts", "revise", "voice", "assemble"])
    ap.add_argument("--work-dir", default=os.path.join(ROOT, "corpus", "generated"), help="where the JSONL files live (git-ignored)")
    ap.add_argument("--teacher-url", default="http://localhost:8000/v1", help="OpenAI-compatible base URL, or MOCK")
    ap.add_argument("--teacher-model", default="Qwen/Qwen3-8B")
    ap.add_argument("--workers", type=int, default=16, help="parallel teacher calls")
    ap.add_argument("--model-tag", default="d24", help="Echo checkpoint used for drafts")
    ap.add_argument("--device-type", default="", choices=["", "cuda", "cpu", "mps"])
    ap.add_argument("--smoltalk-prompts", type=int, default=2000)
    ap.add_argument("--per-spec", type=int, default=100, help="teacher-written prompts per line of prompt_specs.jsonl")
    ap.add_argument("--max-prompt-chars", type=int, default=300)
    ap.add_argument("--voice-rows", type=int, default=3000, help="how many revisions get a voice rewrite (0 = all)")
    ap.add_argument("--max-words", type=int, default=150, help="word cap given to the teacher; rows 50 over it are dropped")
    ap.add_argument("--max-drafts-minutes", type=int, default=45, help="stop the drafts stage if, after 50 prompts, the rest would take longer than this (0 = no gate)")
    ap.add_argument("--limit", type=int, default=0, help="only the first N rows of the stage's input (0 = all)")
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--force", action="store_true", help="rebuild gen_prompts.jsonl even if it exists")
    args = ap.parse_args()

    os.makedirs(args.work_dir, exist_ok=True)
    teacher = Teacher(args.teacher_url, args.teacher_model)
    if args.stage == "prompts":
        stage_prompts(args, teacher)
    elif args.stage == "drafts":
        stage_drafts(args)
    elif args.stage == "revise":
        stage_revise(args, teacher)
    elif args.stage == "voice":
        stage_voice(args, teacher)
    else:
        stage_assemble(args)


if __name__ == "__main__":
    sys.exit(main())
