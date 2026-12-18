> **Public snapshot.** This is a cleaned copy of a private working repo, with
> no history. Joe's personal writing, the generated training data, and the
> model weights are not included; the Hugging Face repos the scripts mention
> are private. The code is MIT; the constitution is all rights reserved (see
> `LICENSE`).

# Echo: my own small LLM

Echo is a GPT-style model I trained from scratch with
[nanochat](https://github.com/karpathy/nanochat) for $69 (1.38B parameters in
the file, about 730M of them doing the computing), then post-trained with a
constitution so she knows who she is and can say "I don't know".

- **Talk to her:** https://joeflynnpm.com/echo
- **Write-up 1, training her:** https://joeflynnpm.com/projects/how-many-rs-in-strawberry-training-echo-my-own-llm
- **Write-up 2, giving her a personality:** https://joeflynnpm.com/projects/post-training-echo-my-own-llm

## Status

- **Done, 2026-09-13: pretraining.** Depth-24 model trained on the third
  attempt. CORE 0.2672, beating GPT-2's 0.2565. See `STORY.md` and `RUNDAY.md`
- **Done, 2026-11-17: post-training.** A constitution
  (`constitution/CONSTITUTION.md`) and style guide, turned into training data by
  a Qwen3-8B teacher (critique, revise, rewrite in my voice), then four
  fine-tunes (v1 to v4) on one rented H100, about $30 in all. Results are in
  `results/assistant-after-d24-joe-v*/SUMMARY.md`. v4 is the Echo on the site
- **Done, 2026-11-28: anti-loop guard.** `scripts/no_repeat.py` stops her
  repeating herself at sampling time, with no retraining
- **Not started:** a preference (DPO) stage. nanochat has none, so it means new code

| Where | What |
|---|---|
| `constitution/` | The constitution, style guide, judge rubric, and the 81 test prompts |
| `scripts/gen_constitution_data.py` | Draft, critique, revise, and voice rewrite with the teacher |
| `scripts/assistant_sft.py`, `scripts/assistant_pod.sh` | The fine-tune and the pod that runs it |
| `scripts/chat_local.py` | Chat with her on a Windows laptop CPU (see "Step 4") |
| `results/` | Every run's summary, eval log, and generations |
| `ASSISTANT_PLAN.md` | The post-training plan |

---

*Everything below is the original July 2026 plan for the pretraining, kept as
the reasoning behind the project.*

> **⚠️ This is the original July 2026 plan and parts of it are out of date.**
> See "Corrections" at the bottom. The cost and time estimates below were also
> wrong: attempt #1 (2026-08-02) spent $87.98 and produced no model (`POSTMORTEM.md`).
> Attempt #2 is depth 24, ~3 to 3.6 hours, ~$84 to $101 at September 2026
> prices, with a $105 gate.
> **`RUNDAY.md` is the source of truth for the actual run.** This file remains
> the reasoning behind the project.

## The bet

Spend ~$20–80 once to train a model I actually own, then run it for free forever.

(This plan originally said $50–100. The nanochat speedrun has got dramatically faster since October 2025 — it now hits GPT-2 capability in ~2 hours instead of a weaker model in ~4. Same idea, better deal.)

## Why this route

Language Model Builder (languagemodelbuilder.com) is Apple-Silicon only — built on MLX, so it won't run on my Windows machine. But it's really just *textbook + training workbench*, and both halves exist cross-platform. I'd rather build it than click through a GUI: more learning, and I own the result.

## The key thing: training and inference are separate bills

- **Training** = a short rented burst (8×H100, ~2 hrs). Meter stops the moment I shut it down.
- **Weights** = what I download. A ~1–2 GB file. Mine forever, no expiry, no phone-home.
- **Inference** = free, on my own laptop CPU. A GPT-2-scale model fits in 16 GB RAM fine (bf16 weights are ~1–2 GB); expect a few tokens/sec, which is fine for chatting with it.
- I only pay again if I want it fast + always-on for other people (a public API). For me chatting with my own thing: £0.

## The tool

[nanochat](https://github.com/karpathy/nanochat) — Karpathy's full pipeline: tokenise → pretrain → fine-tune → eval → chat UI. Actively developed, with a public speedrun leaderboard.

Current state (July 2026):

- `speedrun.sh` trains a **GPT-2-capability model (~depth 26)** in **~2 hrs on an 8×H100 node**, beating GPT-2's CORE score of 0.2565. Leaderboard record is 1.65 hrs.
- Karpathy's cost quote: *"you can train your own GPT-2 capability LLM (which cost ~$43,000 to train in 2019) for only $48"*. On a **spot instance ~$15**. Node pricing in practice: $24–32/hr, so budget $60–80 on-demand including setup/download overhead.
- Runs on a single GPU too (auto gradient accumulation), just 8× slower — not worth it, rent the node.
- `runs/runcpu.sh` exists for CPU inference after training.

**Caveat on the Trelis walkthrough:** it's from October 2025 and the repo has changed a lot since (new dataset, much faster run). Read it for the *shape* of the process, but follow the current repo README as the source of truth.

## Where things live

- **Code** → GitHub
- **Weights** → Hugging Face (free, proper home for model files — GitHub chokes on big ones)
- **Optional public demo** → HF Spaces free tier (CPU, slow, fine)

## Plan

1. **Warm-up (free):** tiny nanoGPT run locally, just to see text come out.
2. **Pre-flight (free):** get all accounts/keys sorted *before* renting anything.
3. **The real run:** nanochat speedrun on a rented 8×H100 node.
4. **Keep it:** download weights → push to Hugging Face → chat with it on my laptop.
5. **Optional:** write it up for joeflynnpm.com.
6. **Added 2026-09-13:** give it a constitution and some of my voice. Plan in `ASSISTANT_PLAN.md`.

### Step 1 — Warm-up: nanoGPT locally

Goal: watch a transformer train and produce text on my own machine. Shakespeare char-level, "baby GPT" config.

Windows gotchas to handle:
- `pip install torch` on Windows gives the **CPU-only build** — need the CUDA wheel (`--index-url https://download.pytorch.org/whl/cu126` or whatever's current) for the MX450 to be used at all. CPU-only also works for the baby config, just slower.
- Run with `--compile=False` — `torch.compile` is unreliable on Windows.
- 2 GB VRAM is enough for the baby config, nothing bigger.

### Step 2 — Pre-flight checklist (do all of this before renting)

- [ ] GPU provider account created (Lambda first choice — it's what Karpathy uses and documents), payment method added, **quota/limits confirmed for an 8×H100 node**
- [ ] SSH key generated and added to the provider
- [ ] Hugging Face account + **write token** created and tested
- [ ] Know the download plan: `scp`/`rsync` the checkpoint + tokenizer + `report.md` off the node, or push straight to HF from the node (better — their network is faster than mine)
- [ ] Read `speedrun.sh` top to bottom and understand roughly what each stage does — the whole point is learning, not just running a script

### Step 3 — Run-day playbook

1. Boot the 8×H100 node. **The meter starts now** — everything below happens with the clock running.
2. Clone nanochat, start a `tmux` session (so a dropped Wi-Fi connection doesn't kill the run), launch `bash speedrun.sh`.
3. Watch the stages go by; while the model trains, poke around the code.
4. When done: check `report.md` (the model's report card — CORE score should be ≥ 0.2565, the GPT-2 baseline).
5. Talk to it via the web UI **while the node is still up** — this is the fun bit, do it before shutting down.
6. Push weights + tokenizer to Hugging Face from the node, and pull a copy down locally as backup.
7. **Terminate the instance AND delete any attached storage volume.** Then check the billing page actually shows it stopped.

Cost guardrails:
- First run: **on-demand, not spot**. Spot is ~$15 but can be preempted mid-run; for a 2-hour job the ~$40 saving isn't worth the restart risk while I'm still learning the ropes. Spot is for run #2 if there is one.
- Hard cap: if the bill would pass **$100**, something's gone wrong — stop, terminate, regroup.
- Never leave the node up "to come back to later". Weights are downloaded or they don't exist.

### Step 4 — Keep it: local inference

**Works natively on Windows, CPU only (set up and tested 2026-09-13).**

One-time setup, from this folder:

```bash
.venv/Scripts/python.exe -m pip install uv          # uv lives in the project venv, nothing system-wide
cd nanochat && ../.venv/Scripts/uv.exe sync --extra cpu --frozen && cd ..   # torch 2.9.1+cpu, exactly as locked
```

Then put the chat model and tokenizer in `~/.cache/nanochat` (where nanochat looks by default):
`chatsft_checkpoints/d24/model_000466.pt` + `meta_000466.json`, and
`tokenizer/tokenizer.pkl` + `token_bytes.pt`, all from the HF repo `joeflynn99/nanochat-d24`.

Chat (PowerShell, not inside Claude Code, because it waits for typing):

```powershell
nanochat\.venv\Scripts\python.exe scripts\chat_local.py              # interactive; 'clear' resets, 'quit' exits
nanochat\.venv\Scripts\python.exe scripts\chat_local.py -p "Why is the sky blue?"   # one question
```

`scripts/chat_local.py` wraps nanochat's `chat_cli` without editing the pinned clone. It forces
CPU (autodetect picks the MX450, which is pre-Ampere, so nanochat loads fp32 weights: ~4.2 GB
into 2 GB of VRAM) and stubs the calculator's `SIGALRM` timeout, which Windows does not have
(`nanochat/engine.py:30,42`). Expect ~10 s to load, ~5 GB of RAM, and roughly 2 tokens a second.

For chatting from a phone, the next step is a private HF Space running the same loading code.

## Expectations

Even at GPT-2 capability it'll be basic — Karpathy describes talking to it as like talking to a kindergartener: rough, repetitive, confidently wrong. That's fine. The point is I built and understand every step, and own the artifact.

## My machine

- NVIDIA GeForce MX450, 2 GB VRAM (fine for tiny local runs / inference; too small to train anything real)
- 16 GB RAM (the bottleneck)
- Python 3.13 on PATH (fine — recent PyTorch supports it)
- No WSL/Docker (removed June 2026) — everything here runs native Windows or on the rented Linux node

## How we'll run this (Claude Code sessions)

- **Plan/orchestrate on Fable** (this doc, decisions, reviewing results)
- **Execute on Opus or Sonnet** (env setup, warm-up run, babysitting the speedrun, HF upload) — it's mechanical work with a clear spec, no need to pay Fable rates for it

## Links

- nanochat: https://github.com/karpathy/nanochat
- Trelis walkthrough (dated, background only): https://trelis.substack.com/p/train-an-llm-from-scratch-with-karpathys
- Raschka, *Build an LLM from Scratch* (the textbook route, good parallel reading): https://github.com/rasbt/LLMs-from-scratch
- nanoGPT (warm-up): https://github.com/karpathy/nanoGPT

## Corrections

Found by reading the current repo, 2026-07-26:

| README said | Actually |
|---|---|
| depth ~26 | `--depth=24` is the speedrun default (`runs/speedrun.sh:67`) |
| Check `report.md` | **No longer generated.** Only a stale `.gitignore` entry. CORE score is in stdout (`scripts/base_eval.py:237`) and `base_eval/*.csv` (`:227`) |
| Push to HF from the node | No such script existed. We wrote `scripts/push_to_hf.py` |
| Lambda first choice | RunPod ~$24/hr vs Lambda ~$32/hr, and Lambda H100 stock is reportedly thin |
| Rust tokenizer may need building | `rustbpe` ships prebuilt wheels for Linux *and* Windows. Non-issue |
| FineWeb-Edu era dataset | Now NVIDIA **ClimbMix**, ~17 GB for the default 170 shards |
| `runs/runcpu.sh` for Windows inference | Rough. Hardcoded `.venv/bin/activate`, a POSIX-only `resource` import that only excludes macOS (`nanochat/execution.py:50`), and unconditional `torch.compile` needing MSVC. **Update 2026-09-13:** `runcpu.sh` is still rough, but `chat_cli` itself works on Windows CPU via `scripts/chat_local.py` (no `torch.compile`, no `execution.py` import; only the calculator's `SIGALRM` needed stubbing). See Step 4 |
| "Talk to it via the web UI" | **`chat_web.py` no longer exists** — deleted from the repo, referenced only in `dev/LOG.md:90`. Use `python -m scripts.chat_cli` |
