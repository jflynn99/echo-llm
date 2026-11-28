"""
save_generations.py -- run a prompt file through a chat checkpoint and save
every answer as JSONL.

nanochat's evals score answers but do not save them, and `chat_cli -p` prints
one at a time with log noise. This loads the model once and writes one row
per (prompt, temperature).

Input rows:  {"id", "prompt"} plus optional "principle", "answerable",
             "context" (earlier turns, see guides/03_code.md section C).
             Any other field is an error.
Output rows: {"id", "prompt", "response", "model_tag", "step", "temperature",
              "top_k", "max_tokens", "seed", "num_tokens", "finished"} plus
             the optional input fields copied through unchanged.

Resumable: rows already in --out (same id and temperature) are skipped.

Run from the my-llm folder:
    nanochat/.venv/Scripts/python.exe scripts/save_generations.py \
        --prompts constitution/test_prompts.jsonl \
        --out results/assistant-before/generations.jsonl --device-type cpu
"""
import argparse
import time

from echo_common import append_jsonl, generate_one, load_engine, read_jsonl, render_prompt

ALLOWED = {"id", "prompt", "principle", "answerable", "context"}
PASSTHROUGH = ("principle", "answerable", "context")


def main():
    p = argparse.ArgumentParser(description="Save a checkpoint's answers to a prompt file")
    p.add_argument("--prompts", required=True, help="input JSONL")
    p.add_argument("--out", required=True, help="output JSONL (appended to; resumable)")
    p.add_argument("-i", "--source", default="sft", help="sft|rl|base")
    p.add_argument("-g", "--model-tag", default="d24", help="checkpoint tag, e.g. d24 or d24-joe")
    p.add_argument("-s", "--step", type=int, default=None, help="checkpoint step (default: latest)")
    p.add_argument("--temperatures", default="0.0,0.6", help="comma-separated; one row per prompt per value")
    p.add_argument("-k", "--top-k", type=int, default=50)
    p.add_argument("--max-tokens", type=int, default=256)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--limit", type=int, default=0, help="only the first N prompts (0 = all)")
    p.add_argument("--device-type", default="", choices=["", "cuda", "cpu", "mps"])
    p.add_argument("--no-repeat", type=int, default=0, help="block repeated N-token runs within an answer (scripts/no_repeat.py); 0 = off")
    args = p.parse_args()

    rows = read_jsonl(args.prompts)
    ids = [r.get("id") for r in rows]
    assert all(ids), "every row needs an id"
    assert len(ids) == len(set(ids)), "duplicate ids in the prompt file"
    for r in rows:
        unknown = set(r) - ALLOWED
        assert not unknown, f"{r['id']}: unknown field(s) {sorted(unknown)}"
        assert isinstance(r.get("prompt"), str) and r["prompt"].strip(), f"{r['id']}: empty prompt"
    if args.limit:
        rows = rows[: args.limit]
    temperatures = [float(t) for t in args.temperatures.split(",") if t.strip() != ""]

    done = set()
    try:
        for r in read_jsonl(args.out):
            done.add((r["id"], float(r["temperature"])))
    except FileNotFoundError:
        pass
    todo = [(r, t) for r in rows for t in temperatures if (r["id"], t) not in done]
    print(f"{len(rows)} prompts x {len(temperatures)} temperatures; {len(done)} already saved; {len(todo)} to do")
    if not todo:
        return

    if args.no_repeat:
        from echo_common import setup_nanochat
        import no_repeat
        setup_nanochat()
        no_repeat.install(args.no_repeat)
    engine, tokenizer, meta, device = load_engine(args.source, args.model_tag, args.step, args.device_type)
    step = meta.get("step", args.step)
    print(f"Loaded {args.source}/{args.model_tag} step {step} on {device}")

    t_start = time.time()
    total_tokens = 0
    for n, (r, temperature) in enumerate(todo, 1):
        tokens = render_prompt(tokenizer, r["prompt"], r.get("context"))
        text, num_tokens, finished = generate_one(
            engine, tokenizer, tokens, temperature=temperature, top_k=args.top_k,
            max_tokens=args.max_tokens, seed=args.seed,
        )
        total_tokens += num_tokens
        out = {
            "id": r["id"], "prompt": r["prompt"], "response": text,
            "model_tag": args.model_tag, "step": step, "temperature": temperature,
            "top_k": args.top_k, "max_tokens": args.max_tokens, "seed": args.seed, "no_repeat": args.no_repeat,
            "num_tokens": num_tokens, "finished": finished,
        }
        for key in PASSTHROUGH:
            if key in r:
                out[key] = r[key]
        append_jsonl(args.out, out)
        elapsed = time.time() - t_start
        rate = total_tokens / elapsed if elapsed > 0 else 0.0
        eta_min = (len(todo) - n) * (elapsed / n) / 60
        print(f"[{n}/{len(todo)}] {r['id']} t={temperature} {num_tokens} tok "
              f"{'done' if finished else 'CUT OFF'} | {rate:.1f} tok/s | ETA {eta_min:.0f} min", flush=True)

    print(f"Finished: {len(todo)} answers, {total_tokens} tokens, {(time.time() - t_start) / 60:.1f} min")


if __name__ == "__main__":
    main()
