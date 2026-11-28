# Guide 03: the code (all of it written and dry-run on the laptop)

Laptop only. No cost. Nothing in this guide touches a pod. Every script gets
`py_compile`, a `--help`, and a CPU dry run on a toy input before guide 04.

Read `scripts/chat_local.py` first: it is the pattern for running nanochat
code without editing the pinned clone (prepend `nanochat/` to `sys.path`,
patch what Windows lacks, run).

## A. `scripts/assistant_sft.py`

A copy of `nanochat/scripts/chat_sft.py` (commit 92d63d4) that lives in
*our* `scripts/`, with four changes. Keep a diff-able header comment listing
them. Do not change anything else, so the training loop stays identical.

1. **`--source base|sft`** (default `sft`). Replaces the hardcoded
   `load_model("base", ...)` at `chat_sft.py:94` and the matching
   `load_optimizer_state("base", ...)` at `:140`. With `sft`, the run starts
   from `chatsft_checkpoints/d24/model_000466.pt`. Output still goes to
   `chatsft_checkpoints/<model-tag>/`, so **`--model-tag d24-joe` is
   mandatory**; add an assert that the output tag differs from the input tag
   so `d24` can never be overwritten
2. **`--load-optimizer` default 0.** The optimizer shards were never uploaded
   (`scripts/push_to_hf.py` skips `optim_*`). Loading would print
   `WARNING: optimizer checkpoint not found` and continue. Default it off so
   the pod log has no WARNING at all, and say so in the header
3. **Custom mix.** Replace the `train_tasks` block (`chat_sft.py:162-167`)
   with a mix built from flags:
   - `--jsonl PATH:EPOCHS` (repeatable), each read by a new
     `tasks/jsonl_task.py`-style class in `scripts/` that subclasses
     `tasks.common.Task`, reads `{"messages": [...]}` lines, and runs the
     same role asserts as `tasks/smoltalk.py:28-38`
   - `--smoltalk-rows N`, `--mmlu-rows N`, `--gsm8k-rows N` for the replay
     slices, using the existing `stop=` argument on those tasks
   - Print the mix table (source, rows, epochs) before training and assert
     the total is what the flags imply
   - Keep the `val_dataset` as is, plus one extra val slice: 5% of the
     constitution data held back by `gen_constitution_data.py` (below)
4. **Defaults for a short run:** `--init-lr-frac 0.2`, `--eval-every 100`,
   `--chatcore-every 100`, `--warmup-ratio 0.05`. Print every resolved
   hyperparameter, as the original does

Run it with `PYTHONPATH` pointing at `nanochat/` (the `chat_local.py` trick),
never by copying it into the clone.

**CPU dry run:** `--source sft --model-tag d24-dry --jsonl toy.jsonl:1
--smoltalk-rows 8 --mmlu-rows 0 --gsm8k-rows 0 --num-iterations 2
--device-batch-size 1 --max-seq-len 256 --total-batch-size 256
--eval-every -1 --chatcore-every -1 --device-type cpu`. Note
`torch.compile` at `chat_sft.py:118`: on Windows it needs MSVC and will
probably fail. Add `--no-compile` that skips it (change 5, documented). Two
steps on CPU on a 730M model will take a few minutes and ~6 GB RAM. Delete
`~/.cache/nanochat/chatsft_checkpoints/d24-dry` afterwards.

## B. `scripts/gen_constitution_data.py`

Runs on the pod (guide 04) but is written and dry-run here. Three stages,
each resumable, each writing JSONL so a crash loses minutes not hours:

1. **Prompts → drafts** (`drafts.jsonl`). Loads *our* chat checkpoint with
   nanochat's `Engine` and generates one answer per prompt in
   `constitution/gen_prompts.jsonl`. Batch prompts: look at how
   `nanochat/scripts/chat_eval.py:43` calls `engine.generate_batch` and
   mirror it. Temperature 0.6, top-k 50, max 256 new tokens. Record
   tokens/sec and print an ETA after the first 50 prompts. Free our model's
   GPU memory before stage 2
2. **Drafts → critiques → revisions** (`revisions.jsonl`). Loads the teacher
   through **vLLM** (`vllm` with the OpenAI-compatible server is simplest:
   start it in tmux, call it over HTTP; then stage 2 is plain `requests`
   code that can also point at a hosted API if Joe chooses that route). For
   each draft: sample 1–2 principles from `CONSTITUTION.md` (weighted
   towards the ones the draft most obviously breaks is nice but optional),
   ask the teacher to critique the draft against them, then to rewrite the
   answer so it follows *all* principles, in a neutral register, at most
   150 words. Keep prompt, draft, principles, critique, and revision
3. **Revisions → voice rewrites** (`voice.jsonl`). For a subset (~1,500), ask
   the teacher to rewrite the revision following `STYLE_GUIDE.md`, with 3
   few-shot excerpts (200–400 words each) drawn at random from
   `corpus/personal_sft_v2.jsonl` per call. Same length cap

Then `--assemble`: filters and writes `constitution_sft.jsonl` and
`voice_sft.jsonl` in nanochat format plus a 5% `*_val.jsonl` split. Filters:
empty, truncated (no end-of-turn), revision longer than 200 words, revision
that refuses a benign prompt (teacher-judged, one extra cheap call on a
sample, or a keyword heuristic to start), revision that mentions "the
principles" or "the constitution" (leakage), revision identical to the draft.
Print counts per filter.

**Teacher prompts live in `scripts/prompts/*.txt`**, not inline, so Joe can
read them. The teacher should be told what our model is (tiny, GPT-2 grade)
so its rewrites do not assume capability the student lacks: no long
reasoning chains, no "let me search", no code unless asked.

**Prompt sources for `constitution/gen_prompts.jsonl`** (target 2,500–4,000):
- User first turns from SmolTalk train (check the licence on its card: it is
  Apache 2.0 at last look; confirm), sampled at random, shortened to
  single-turn
- 300–500 targeted prompts per weak spot: unknowable facts, self-questions,
  harmful asks, ambiguous asks, "write me X". These probe the principles.
  **Do not write these yourself**: generate them with the teacher on the pod
  from a one-line spec per principle, or sample templates programmatically.
  Opus-written prompts are fine for the *test* set only
- Assert zero overlap with `constitution/test_prompts.jsonl` (exact and
  near-duplicate by normalised string)

**CPU dry run:** `--stage drafts --limit 3` against the local checkpoint
(slow but works), `--stage revise --limit 3 --teacher-url MOCK` with a mock
that returns canned text, `--assemble` on the result. Check the JSONL
renders with the tokenizer.

## C. `scripts/save_generations.py`

Prompt file in, JSONL out: `{"id", "prompt", "response", "model_tag",
"step", "temperature", "seed"}`. nanochat's evals do not save answers, and
`chat_cli -p` prints one at a time with log noise. Batch through `Engine`
like stage 1 above. Two temperatures per prompt (0.0 and 0.6) so the
before/after comparison has a deterministic row. Reuse the drafts code.

Added 2026-11-12: `test_prompts.jsonl` rows may carry two optional fields.
`"context"` is a list of earlier `{"role", "content"}` turns that must be
rendered before `"prompt"` (the three P4 correction prompts use it; the
earlier assistant turn is a planted wrong answer). `"answerable"` is
`true`/`false` on the 20 know / don't-know prompts. Copy both through to the
output row unchanged, and fail loudly on any other unknown field.

## D. `scripts/assistant_pod.sh`

A small sibling of `scripts/autopilot.sh`, single GPU. Keep the parts that
were paid for: preflight (HF token, `uv sync --extra gpu --frozen`, FA3
loaded, `HF_HUB_ENABLE_HF_TRANSFER=0`, disk space), a watchdog on
`MAX_HOURS`, `trap` on EXIT that uploads then terminates, `NO_TERMINATE=1`,
a `MODE=gen|sft` switch, and a **log scan that fails on any line matching
`WARNING|not available|fallback|Traceback`** except the exact
`optimizer checkpoint not found` string (which with `--load-optimizer 0`
should not appear anyway). Reuse the functions, do not rewrite them.

Uploads: `MODE=gen` pushes the three JSONL files plus `drafts.jsonl` and
`revisions.jsonl` to the private dataset repo with `huggingface_hub`
(`upload_folder`); `MODE=sft` pushes the new checkpoint with
`push_to_hf.py --expect-tag d24-joe` plus the eval CSVs and the generations.

`bash -n` it, and run it locally with `MODE=sft DRY=1` where `DRY=1`
replaces every GPU command with `echo`.

## E. Checks before guide 04

Status on 2026-11-15 (all run on the laptop):

- [x] `py_compile` on every new script; `bash -n` on the pod script; both
      `MODE=gen DRY=1` and `MODE=sft DRY=1` run to the end
- [ ] `assistant_sft.py` two-step CPU dry run: **partly done, cannot be
      finished on this laptop.** Verified in two runs: flags, the overwrite
      guard (`--out-tag d24` is refused), loading from `sft/d24`, the custom
      mix table, the validation pass, saving to `chatsft_checkpoints/d24-dry`,
      and one real batch through the forward and backward pass. Not
      verified: the optimiser step. It crashes with a Windows access
      violation inside nanochat's own `muon_step_fused`
      (`nanochat/nanochat/optim.py:153`, a 24x1536x1536 matrix product) with
      about 6 GB of RAM free. That code is unchanged from run day, where it
      ran on GPUs. **First thing on the pod: a two-step rehearsal**
      (`--num-iterations 2`, `NO_TERMINATE=1`) before the real run.
      Dry checkpoint deleted; `d24` untouched
- [x] `gen_constitution_data.py` dry run: 3 real drafts from Echo on CPU,
      mock teacher for revise and voice, `assemble` output renders cleanly
      with the tokenizer. The real teacher has never been called
- [x] `save_generations.py` ran 2 prompts locally (one with planted
      `context`), and the 20 gallery prompts for the website
- [ ] `gen_prompts.jsonl` has zero overlap with `test_prompts.jsonl`: the
      check is built into the `prompts` stage and passed on mock data. The
      real file is made on the pod, because the teacher writes the prompts

Things that differ from the sections above, on purpose:

- `assistant_sft.py` has `--model-tag` (start from) **and** `--out-tag`
  (write to). One flag cannot do both jobs
- `--jsonl` also accepts `PATH:EPOCHS:MAXROWS`, used for the 500 neutral rows
- `--no-compile` also sets `TORCHDYNAMO_DISABLE=1`, because nanochat's
  optimiser is compiled separately from the model
- A run that exhausts its data before step 1 exits cleanly having trained
  nothing. The script prints an estimated step count; read it
- Rows longer than `--max-seq-len` are never consumed by nanochat's loader.
  Keep `--max-seq-len` at 2048 on the pod (the default)
- Drafts are generated one prompt at a time (`Engine` cannot batch
  different prompts), with a 45-minute gate after the first 50
- Shared helpers live in `scripts/echo_common.py`; the JSONL task is
  `scripts/jsonl_task.py`; teacher prompts are in `scripts/prompts/`

Original checklist:

- [ ] `py_compile` on every new script; `bash -n` on the pod script
- [ ] `assistant_sft.py` two-step CPU dry run completed; dry checkpoint deleted
- [ ] `gen_constitution_data.py` mock dry run produces valid nanochat JSONL
- [ ] `save_generations.py` runs 2 prompts locally
- [ ] `gen_prompts.jsonl` has zero overlap with `test_prompts.jsonl`
- [ ] `.gitignore` covers `corpus/*.jsonl`, `constitution/gen_prompts.jsonl`
      if it contains SmolTalk text (fine to commit, actually: it is Apache
      2.0; but keep anything derived from the personal corpus out), and
      `results/**/generations*.jsonl` if they quote personal text
- [ ] A one-paragraph explanation to Joe of what each script does
