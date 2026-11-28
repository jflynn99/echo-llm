# Guide 04: generate the data on one H100

Pod. Budget ~$5–6, hard stop at $10. One pod, single GPU, H100 SXM (not
A100: nanochat uses fp8 paths that need Hopper; see `STORY.md` theme 5).

## As built (2026-11-15): read this first, it overrides the steps below

`scripts/assistant_pod.sh` was written and dry-run on the laptop. Where it
differs from this guide, the script is right:

- **Copy the project up first**: `scripts/`, `constitution/`,
  `results/gallery-before/prompts.jsonl`, and `corpus/personal_sft_v2.jsonl`
  go to `$HOME/my-llm` on the pod; `push_to_hf.py` also goes in `$HOME`.
  The script clones nanochat into `$HOME/my-llm/nanochat` itself
- **Env vars**: `MODE=gen HF_TOKEN=...` is enough. Defaults: `SRC_REPO`
  (`joeflynn99/nanochat-d24`, read only), `HF_REPO`
  (`joeflynn99/nanochat-d24-joe`, logs), `HF_DATA_REPO`
  (`joeflynn99/nanochat-d24-joe-data`). There is no `RATE_USD_HR`: the
  backstop is the `MAX_HOURS` watchdog (2.5 h)
- **Order**: the teacher starts first, because the targeted prompts are
  written by the teacher. Then prompts, before-answers, drafts, revise,
  voice, assemble. vLLM is capped at 80% of the GPU so Echo fits beside it
- **Gate**: the drafts stage stops itself if, after 50 prompts, the rest
  would take over 45 minutes. For a cheap rehearsal first, run once with
  `GEN_LIMIT=50 NO_TERMINATE=1`
- **Drafts are generated one prompt at a time**, not batched. nanochat's
  `Engine` batches samples of one prompt, not different prompts. This is
  the step most likely to be slow; the gate exists for it
- **Not verified on a GPU**: the vLLM install and `vllm serve` flags, and
  that Qwen3-8B fits in 80% of an H100 at `--max-model-len 12288`. Check
  vLLM's current docs and the model card on the day
- **Uploads** happen after drafts, after revise, and at exit, to the
  dataset repo under `generated/`. The script refuses to upload if either
  repo is not private

## The real data run, 2026-11-16: DONE (about $4.80)

Joe chose to cut the prompts to about 1,200 rather than build batched
generation. Pod `2ov5x5ggvw403r`, EU-FR-1, 19:31 to 20:37 UTC, removed
itself. Full numbers: `results/assistant-data/REPORT.md`.

- **Result:** 1,200 prompts, 1,200 drafts at 23 prompts/min (51 min),
  1,018 constitution training rows and 998 voice training rows after the
  filters, log scan clean. Data is in the dataset repo under `generated/`
- **New defaults in `assistant_pod.sh`:** `GEN_SMOLTALK=510`,
  `GEN_PER_SPEC=30`, and `GEN_MAX_DRAFT_MIN=75` (the 45-minute gate would
  have tripped at 19 prompts/min). `SKIP_BEFORE=1` keeps the before-answers
  already saved. Launched with `MAX_HOURS=2`
- **Stock:** EU-FR-1 showed no H100 SXM in the catalogue minutes before,
  and a US-NE-1-only request failed. Listing several data centres in
  `dataCenterIds` got an EU-FR-1 machine anyway
- **Spot check: go (Joe, 2026-11-16).** He read
  `corpus/generated/SPOT_CHECK.md` (50 random rows): "the answers are
  pretty good". Noted: the voiced rows repeat themselves a fair bit, which
  he expected. No re-run. Next is guide 05

## Rehearsals 2 to 5, 2026-11-15 evening: pipeline and optimiser both proven

All pods deleted; `list-pods` empty at 22:08 UTC. About $4.70 across the
day's seven pods (run time x $4.39/hr, not a billing read). Logs:
`joeflynn99/nanochat-d24-joe`, `logs/rehearsal/`.

**What now works on a real H100 (rehearsal 4, pod `m65iqc6g3mmlxt`, EU-FR-1):**

| Stage | Result |
|---|---|
| Setup, FA3, checkpoint | 47 s |
| Teacher (vLLM 0.33.0 + Qwen3-8B) | up 3.5 min after install began. **Fix: `vllm download-kernels`** before `vllm serve` |
| Prompts | 215 written in 32 s (100 SmolTalk, 115 by the teacher); 3 rejected for overlap with the test set |
| Before-answers | 162 answers (81 prompts x 2 temperatures) in 5.6 min. **Kept**: dataset repo, `results/assistant-before/` |
| Drafts | 50 in 2.6 min: **19 prompts/min, 74 tok/s** |
| Revise | 50 at 425/min |
| Voice | 41 at 306/min |
| Assemble | 41 of 50 kept (5 truncated, 3 refused a harmless prompt, 1 leakage); all rows render |
| Log scan | clean |
| Self-removal | within seconds of the script ending (the hanging-pipe fix works) |

**Optimiser step (rehearsal 5, pod `v15dbofu4g4vta`):** one real step ran,
`loss: 0.509338`, checkpoint saved as `d24-rehearsal`, peak memory
54.7 GB at `--device-batch-size 16`. The laptop gap from guide 03 is closed.

**Three things learned the hard way:**

1. **Drafts are too slow for the plan.** At 19 to 30 prompts a minute, the
   planned ~4,300 drafts would take 2.5 to 4 hours. The 45-minute gate
   allows about 850 to 1,300. Either cut the prompt count or batch the
   generation (ASK JOE). Teacher stages are not the bottleneck
2. **`--device-batch-size 32` runs out of memory** on an 80 GB H100 at
   sequence length 2048. Use 16, as run day did. Now the default
3. **Do not use `--num-iterations` with gradient accumulation.** nanochat
   counts it in micro-batches, so `--num-iterations 2` with accumulation 2
   ran one step, reported 150% progress, and applied a learning-rate
   multiplier of -1.00. The real run is data-driven and unaffected. The
   rehearsal script's "reached step 2" check failed for this reason, which
   is why it printed `RESULT: FAILED` after a successful step

Other notes: `flashinfer-cubin` has no matching version on PyPI, and vLLM
will not start with FlashInfer uninstalled. Some hosts are very slow (an
EUR-NO-2 H100 took over a minute on one `pip install`); pin EU-FR-1 and
arm a self-destruct before anything else. An `exec-pod` call that times out
can kill the command it started: launch long work in tmux in its own call.

**Still not verified:** loading the fine-tuned checkpoint back and
answering with it (the last rehearsal step never ran), and a clean
`RESULT: PASSED` from the rehearsal script.

## Rehearsal 1, 2026-11-15: FAILED at the teacher (about $1.60)

Pod `27v7quq180sf40`, 1x H100 SXM, EU-FR-1, $4.39/hr, 17:58 to 18:21 UTC.
Deleted by hand; `list-pods` confirmed none left. Logs are in
`joeflynn99/nanochat-d24-joe` under `logs/`.

Worked on real hardware:

- RunPod secret `HF_TOKEN` reaches the pod as `{{ RUNPOD_SECRET_HF_TOKEN }}`
- Project bundle downloaded from the private dataset repo (`project/`)
- `uv sync --extra gpu --frozen`, then `kernels=0.11.7 HAS_FA3=True
  USE_FA3=True` on a CUDA 13.2 host (driver 595.91)
- Chat checkpoint and tokenizer fetched; setup took about 50 seconds

Failed:

- **vLLM never became ready.** vLLM 0.33.0 (torch 2.14.0+cu130), `vllm
  serve Qwen/Qwen3-8B --gpu-memory-utilization 0.80 --max-model-len 12288`.
  Last log line at 18:01:38: `Initializing model took 2.785636 seconds`.
  Then nothing for 19 minutes: 16.5 GB on the GPU, 0% utilisation, process
  alive. Cause not found. The log also warns `FlashInfer kernels are
  disabled ... nvcc ... or ninja ... is missing`
- **The failed run did not remove the pod promptly.** The driver exited,
  but its watchdog's orphaned `sleep` kept the `tee` pipe open, so the
  rehearsal wrapper never saw the failure. The wrapper's own 75-minute
  timer was still armed and would have fired at 19:14. Fixed in
  `assistant_pod.sh` the same day (background helpers no longer write to
  the pipe; children are killed with their parents). Not yet re-tested

Never reached: prompts, before-answers, drafts, revise, voice, assemble,
and the two optimiser steps. **The optimiser step is still unverified.**

**Cause found, 2026-11-15 18:40 UTC (debug pod `y7gf3u3ogbf0i6`, deleted).**
vLLM 0.33.0 uses FlashInfer for top-k/top-p sampling and JIT-builds that
kernel on first start. The `runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404`
image has no `nvcc` and no `ninja`, so the build fails in
`flashinfer/jit/cpp_ext.py run_ninja` (on the first pod it hung instead).
Model load and torch.compile were fine (15.27 GiB, about 40 s). **Fix to
try next, not yet tested:** `uv pip install flashinfer-cubin` into the
vLLM venv before `vllm serve` (the warning itself suggests it), or
uninstall `flashinfer` so vLLM falls back to its own sampler. Add the
chosen line to `assistant_pod.sh` after the `uv pip install vllm` line.
Gotchas from the debug: do not `pkill -f 'vllm serve'` from a command whose
own text contains that string; an RTX 4090 pod with no data centre pinned
landed on a host downloading at 1 to 3 MB/s, so pin EU-FR-1.

Superseded: get vLLM serving Qwen3-8B on its own on a cheap card first (a 24 GB
RTX 4090 at $0.89/hr fits it), then repeat the rehearsal. Things to try, in
order: read vLLM's current quickstart for required system packages; an
image with the CUDA toolkit (`nvcc`); a pinned older vLLM; `--enforce-eager`.
The alternative in "Before renting anything", item 2, is a hosted
open-weight API for the teacher.

## Before renting anything (ASK JOE twice)

1. **ASK JOE** to confirm `CONSTITUTION.md` and `STYLE_GUIDE.md` are marked
   FINAL, and to confirm the voice setting
2. **ASK JOE** where the teacher runs: on the pod (default) or via a hosted
   open-weight API. If API: get the endpoint and key from Joe, and note that
   the few-shot excerpts of his writing will be sent there
3. Check the teacher licence **on the day, from the model card**:
   https://huggingface.co/Qwen/Qwen3-8B (Apache 2.0 as of 2026-09-14). If
   it has changed, fall back to another Apache 2.0 instruct model of 7–9B
   and tell Joe which
4. Re-read `corpus/SCRUB_REPORT.md`: employer-term scan 0 hits. The
   few-shot excerpts come from this file and will be on the pod
5. Balance check on RunPod; note the $/hr for 1x H100 (was $3.49 on
   2026-09-13)

## Pod setup (same discipline as run day)

```
tmux new -d -s gen
# in tmux:
export HF_TOKEN=hf_xxx HF_HUB_ENABLE_HF_TRANSFER=0
export HF_REPO=joeflynn99/nanochat-d24
export HF_DATA_REPO=joeflynn99/nanochat-d24-joe-data
export MODE=gen MAX_HOURS=2.5 RATE_USD_HR=<console value>
bash assistant_pod.sh 2>&1 | tee ~/gen.log
```

`assistant_pod.sh` in `gen` mode:

1. Preflight: token present, `uv sync --extra gpu --frozen` in the nanochat
   clone, FA3 import check (`scripts/fa3_check.sh`), `pip install vllm` in a
   *separate* venv so it cannot disturb the pinned lock, disk ≥ 40 GB free
2. Download our chat checkpoint and tokenizer from `HF_REPO` into
   `~/.cache/nanochat` (4.2 GB, ~1 min)
3. **Stage 1, drafts.** `gen_constitution_data.py --stage drafts --limit 50`
   first. Read the printed tokens/sec and ETA. **Gate:** if the projected
   time for the full prompt set is over 45 minutes, stop and report. Then run
   the full set. Upload `drafts.jsonl` to the dataset repo as soon as it is
   done (insurance, learned on run day)
4. **Stage 2, teacher.** Start vLLM in a second tmux window
   (`vllm serve Qwen/Qwen3-8B --max-model-len 4096`), wait for the health
   endpoint, run `--stage revise --limit 50`, check the ETA, then the full
   set. Upload `revisions.jsonl`
5. **Stage 3, voice.** `--stage voice`, then upload `voice.jsonl`
6. **Stage 4, before-answers.** `save_generations.py` on
   `constitution/test_prompts.jsonl` with the unmodified checkpoint. This is
   the official "before". Upload to the dataset repo under `before/`
7. `--assemble`, upload the final `*_sft.jsonl` and `*_val.jsonl`
8. Exit trap: final upload of the log, then terminate. Verify in the console

## Poll from the laptop

Short `tail -20` on the log every few minutes. Do not sit in a long `tail -f`.
Things to look for that must be **absent**: `WARNING`, `not available`,
`fallback`, `Traceback`, `CUDA out of memory`. Things that must be present at
the end: five upload confirmations and `TERMINATING`.

## Afterwards, on the laptop (free)

1. Download the dataset repo to `corpus/generated/` (git-ignored)
2. Print 50 random rows from each of `constitution_sft.jsonl` and
   `voice_sft.jsonl` to a markdown file for Joe: prompt, draft, revision
   side by side. **ASK JOE** to read them and say whether the revisions look
   like the constitution and the voice rows sound like him. If more than a
   handful are off, fix the teacher prompt and re-run stage 2/3 only (drafts
   are already saved, so that is a ~20-minute pod, ~$1)
3. Filter counts from `--assemble` go into `results/assistant-data/REPORT.md`

## Done when

- [ ] Dataset repo has drafts, revisions, voice, before answers, assembled sets
- [ ] Pod terminated (checked in the console), spend recorded in `REPORT.md`
- [ ] Joe has spot-checked 50 + 50 rows and said go, or asked for a re-run
