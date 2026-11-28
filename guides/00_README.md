# Guides for Opus: the assistant fine-tune

These guides turn `../ASSISTANT_PLAN.md` into work a Claude Code session on
Opus can do. Read the plan first, then the guide for the phase you are on.
Do the phases in order; each one's output is the next one's input.

## How to work

- **Joe is a senior PM, not a developer.** Explain what you are doing and why
  in plain English as you go. Assume PM-level context
- **ASK JOE** markers are decisions only Joe can make. Stop at them, ask the
  question in one or two sentences with a recommendation, and wait. Do not
  guess and carry on. Everything else in a guide you may do without asking
- **Never edit the pinned nanochat clone** (`nanochat/`, commit 92d63d4). New
  code goes in `scripts/`, imports nanochat via `sys.path` the way
  `scripts/chat_local.py` does
- **No Claude-authored training data.** You may write code, tests, docs, and
  help Joe edit the constitution. You must not write example conversations,
  critiques, or revisions that go into the training set. If you are unsure
  whether something counts, ASK JOE
- **Nothing containing Joe's writing goes to GitHub.** `corpus/` is
  git-ignored; check `.gitignore` before adding any new data path. Training
  data goes to a private Hugging Face dataset repo only
- **Check the corpus filter before any upload.** `corpus/MANIFEST.md`,
  "Dropped" section, must show employer-term hits and the "Kept" list must
  show none. `scripts/prep_corpus.py:70` has the term list
- **Verify before reporting.** `py_compile` every script, run every CPU dry
  run, and paste the actual output. Do not say a step worked because it
  should have
- **Pod rules** are in `../ASSISTANT_PLAN.md`, "Rules carried over from run
  day", and in `04_generate_data.md`. They were paid for

## Phase order

| Guide | Phase | Machine |
|---|---|---|
| `01_constitution.md` | Constitution, style guide, held-out test prompts | Laptop |
| `02_corpus_scrub.md` | Clean and chunk the personal corpus | Laptop |
| `03_code.md` | `assistant_sft.py`, `gen_constitution_data.py`, dry runs | Laptop |
| `04_generate_data.md` | Drafts, critiques, revisions on one H100 | Pod |
| `05_sft_and_eval.md` | Stage-2 SFT, evals, before/after, upload | Pod, then laptop |
| `../WRITEUP2_OUTLINE.md` | Post 2 | Laptop |

## Files this project will produce

```
constitution/CONSTITUTION.md          Joe's one page (Joe writes, Opus edits)
constitution/STYLE_GUIDE.md           how Joe writes, for the teacher's rewrite step
constitution/test_prompts.jsonl       held-out prompts, written before training
constitution/gen_prompts.jsonl        prompts used for data generation (disjoint)
corpus/personal_sft_v2.jsonl          scrubbed, chunked corpus (git-ignored)
scripts/scrub_corpus.py               the scrub pass
scripts/assistant_sft.py              chat_sft.py with a custom mix and --source sft
scripts/gen_constitution_data.py      draft -> critique -> revise
scripts/save_generations.py           answers to a prompt file, saved as JSONL
scripts/assistant_pod.sh              the pod driver (tmux, gate, upload, terminate)
results/assistant-before/             "before" answers to test_prompts
results/assistant-after-<variant>/    "after" answers and eval numbers
```

## Local environment facts

- Windows 11, 16 GB RAM, MX450 (2 GB, useless for this). CPU-only locally
- Python for nanochat: `nanochat/.venv/Scripts/python.exe` (torch 2.9.1+cpu)
- The chat checkpoint and tokenizer are already in `~/.cache/nanochat`
  (`chatsft_checkpoints/d24/model_000466.pt`, `tokenizer/`)
- Local generation runs at ~2 tokens a second. Fine for a 5-prompt smoke test,
  not for 50 prompts
- Windows consoles default to cp1252. Set `PYTHONIOENCODING=utf-8` or
  `sys.stdout.reconfigure(encoding="utf-8")` in anything that prints prose
