# Post-mortem: failed depth-24 run, 2 August 2026

**Outcome:** ~$88 spent, no depth-24 model produced. A depth-12 rehearsal model
was produced and saved successfully. The failure was caught by a safety
mechanism working correctly, on a budget that was set from an unmeasured guess.

---

## Timeline (UTC)

| Time | Event |
|---|---|
| 14:17 | Pod booted (8xH100 SXM, $23.93/hr) |
| 14:25 | Rehearsal started (depth 12) |
| 14:54 | Rehearsal completed in 28 min. CORE 0.1313. Upload verified: 7 files, 1.5 GB |
| 14:57 | Main run started (depth 24), `MAX_HOURS=3` |
| 17:57 | **Watchdog fired at the 3-hour limit and terminated the run mid-training** |
| ~17:57 | Exit trap ran salvage upload. It found no d24 checkpoint and uploaded the **stale d12 rehearsal checkpoints** into the `nanochat-d24` repo |
| 18:13 | Pod confirmed gone (connection refused) |

Total pod uptime: ~3h40m => ~$88 at $23.93/hr.

**Confirmed from the RunPod billing page:** loaded $30 + $50 + $25 = $105,
closing balance $17.02, therefore **actual spend $87.98**. Post-run spend rate
reads $0.000/hr, confirming nothing survived.

### Note on why nothing capped the spend

- **Auto-Pay was DISABLED.** An early theory that auto-recharge topped the
  account up mid-run was wrong. The origin of the third $25 reload at 18:15 BST
  is unexplained and worth querying with RunPod support.
- **The account "Spend limit $80/hr" is a RATE ceiling, not a budget cap.** At
  $23.93/hr the run never approached it, so it offered no protection. It would
  only block deploying something more expensive per-hour, not something that
  runs for a long time.

**There was no provider-side mechanism capping total spend.** The only real
controls were our own watchdog and dead man's switch. That makes the accuracy of
the watchdog timeout the entire budget control — which is precisely what was set
from an unmeasured guess.

---

## What we actually have

- `joeflynn99/nanochat-rehearsal` — real, working depth-12 model. 110M params,
  CORE 0.1313, answers questions. **This is genuine and worth keeping.**
- `joeflynn99/nanochat-d24` — **mislabelled.** Contains the same d12 files.
  Should be deleted or renamed to avoid confusion later.

---

## Root causes

### 1. The runtime estimate was never measured (primary cause)

I estimated 1.5–2 hours for the depth-24 run and set `MAX_HOURS=3` from that
estimate. The estimate came from the project README, not from observation.

Reconstructing afterwards from the one real measurement we had — the rehearsal —
gives a range, not a number:

| d24 throughput vs observed d12 rate | Pretrain time | Pretrain cost |
|---|---|---|
| 100% (1.47M tok/s) | 1.10 h | $26 |
| 60% (0.88M tok/s) | 1.84 h | $44 |
| 40% (0.59M tok/s) | 2.76 h | $66 |

Depth 24 needs **5.84B tokens over 5,568 steps** (730M params x ratio 8),
versus depth 12's 0.88B tokens over 1,680 steps — **6.6x more work**.
*(Correction 2026-09-07: this originally said 11,136 steps. nanochat scales the
batch to 1M tokens above depth 12, halving the step count. The token count and
the 6.6x are unchanged.)* Pretraining
alone plausibly exceeded 2 hours, and the 3-hour cap also had to cover the
170-shard download, tokenizer training, CORE eval, SFT, sampling, and a 1.5GB+
upload.

**The estimate was plausible but unverified, and the budget was derived from it.**

### 2. The salvage path fabricated a false success

`push_to_hf.py` auto-detects the model tag by picking the highest `d<N>`
directory present (mirroring nanochat's own `find_largest_model`). When the d24
run was killed before saving any checkpoint, the only directory present was the
rehearsal's `d12` — so it uploaded that, printed "UPLOAD COMPLETE", and exited 0.

A salvage path that silently uploads the wrong artifact is worse than one that
fails: it reports success and hides the failure until someone inspects filenames.

### 3. Logs died with the pod

`main.log` existed only on the pod. When the pod terminated, the evidence went
with it. We therefore **cannot say** whether the overrun was the dataset
download, lower-than-expected throughput, or a stall. This is why the table
above is a range instead of an answer.

### 4. The run was unattended across the failure window

Agreed in advance and reasonable in itself, but it meant the 3-hour cap could
not be reconsidered as evidence came in. A human watching at 16:30 would have
seen the ETA and could have extended the cap or aborted cheaply.

---

## What worked

Worth recording, because these are the parts to keep:

- **The rehearsal caught four real bugs** for ~$14: empty `RUNPOD_POD_ID` in
  non-interactive shells, `huggingface_hub` missing at preflight, `samples.md`
  uploaded before repo creation, and (found locally) a `kill 0` that would have
  made the script kill itself instead of the pod.
- **The watchdog fired correctly.** Without it the pod would have run until the
  dead man's switch at 18:44, or until credit ran out.
- **No network volume** meant no lingering storage charges after termination.
- **The upload path is proven** — it moved 1.5 GB to Hugging Face successfully.

---

## Required fixes before any retry

1. **Measure, then commit.** Start the depth-24 run, read the ETA that
   `base_train` prints after ~50 steps, compute the real cost, and make an
   explicit go/no-go. Abort costs ~$10 instead of $88.
2. **`push_to_hf.py` must verify the checkpoint matches the requested depth**
   and fail loudly on mismatch. Add `--expect-tag d24`.
3. **Stream logs off the pod continuously** so diagnosis survives termination.
4. **Upload checkpoints during training, not only at the end**, so a killed run
   still yields a usable model.
5. **Set the watchdog from measured throughput** plus a margin, not from a guess.
6. **Notify on milestones** so an unattended run can still prompt a decision.

---

## Cost of a retry

Assuming the measure-first gate:

| Scenario | Cost | Notes |
|---|---|---|
| Abort after measurement | ~$10 | If the ETA looks bad, stop there |
| Optimistic (1.1 h pretrain) | ~$50 | Everything included |
| Realistic (1.8 h pretrain) | ~$70 | |
| Pessimistic (2.8 h pretrain) | ~$95 | Would need a bigger budget |

**Recommendation:** budget $120 and use the measure-first gate, or reduce scope
to `--depth=20` (~$45, roughly 400M params) which likely still beats GPT-2's
CORE of 0.2565 with far less risk. Do not retry on a budget that only works in
the optimistic case — that is what failed this time.

---

# Post-mortem: attempt #2 aborted at the gate, 13 September 2026

*Written from the operator session's report on the day; the pod's logs are in
`joeflynn99/nanochat-d24` under `logs/`. Confidence markers are the operator's.*

**Outcome:** ~$15 spent, no model, no damage. The measure-first gate did exactly
what it was built to do. Balance afterwards ~$121.

## Timeline (UTC, approximate)

| Time | Event |
|---|---|
| ~14:20 | Pod booted, 8x H100 SXM at $27.94/hr |
| 14:25 | Depth-12 rehearsal ran and was passed by the operator. Its log already contained the fatal warning (below) |
| ~14:35 | Main run (depth 24) launched |
| ~14:50 | Gate: measured ETA 172 min at a steady ~559k tok/s, projected $118 against the $105 ceiling. Aborted with exit 3 |
| ~14:53 | Pod terminated itself. Last log line: "uploading before termination" |

## Root cause

nanochat printed this at the start of both the rehearsal and the main run:

```
WARNING: Flash Attention 3 not available, using PyTorch SDPA fallback
WARNING: SDPA has no support for sliding window attention (window_pattern='SSSL'). Your GPU utilization will be terrible.
```

Without Flash Attention 3 the model runs on a much slower attention path.
Karpathy's 99-minute d24 runs had FA3. The hardware was fine.

Why FA3 failed is **not yet known**. `nanochat/flash_attention.py` fetches the
kernel from Hugging Face (`varunneal/flash-attention-3`) via the `kernels`
library and discards any exception. Checked from the laptop afterwards: the
repo is public, has a build for exactly our environment
(`torch29-cxx11-cu128-x86_64-linux`, abi3 so Python-version-independent), and
the loader's path resolution works on paper. So the cause is environmental on
the pod: network, download, or a shared-library import error. One clue from
the pod log: repeated 404s from `huggingface.co/api/organizations/varunneal/overview`
(≈50% confidence it is related; it is not a call the `kernels` package makes).

## Attempt #1 revisited

Attempt #1's inferred pace (≤0.6M tok/s) matches today's 0.56M almost exactly.
It very likely had the same cause (≈60% confidence). The 2 August post-mortem
blamed unmeasured runtime, which was true, but the *reason* the runtime was
double the estimate was probably this kernel, not RunPod.

## What we missed

The warning was in the rehearsal log at 14:25. The operator passed the
rehearsal because none of the six pass criteria mentioned it, and the poll
searched only for `!!`, `Error`, `Traceback`, `GATE`, and `CKPT-SHIP`. Checking
for `WARNING` would have saved the ~$4 the main launch cost. Lesson: pass
criteria must include things that must be absent, not only things that must be
present.

## What worked

- The gate measured, projected, and aborted, at ~$15 instead of ~$118
- Log shipping: the diagnosis above was possible because the logs outlived the pod
- Self-termination: SSH refused connections within a minute of the abort

## Fixes (implemented 2026-09-13)

1. `scripts/fa3_check.sh`: runs the kernel load on a 1-GPU pod with the
   traceback left in, plus a smoke-test forward pass. ~$1 to get the real error
2. `autopilot.sh` preflight now loads FA3 right after `uv sync`, before the
   17 GB download, and fails with the real traceback if it cannot
3. The gate aborts if the pretrain log contains `Flash Attention 3 not available`
4. `WARNING` is now a rehearsal fail and on the operator's poll list
5. Attempt #3 budget re-cut for the $121 remaining: `MAX_HOURS=4.0`, no
   depth-12 rehearsal, single-GPU diagnostic instead. See `RUNDAY.md`

## Resolved the same evening (1x H100 NVL, ~20 min, ~$1)

`scripts/fa3_check.sh` printed the exception nanochat hides:

```
ValueError: Kernel repository 'varunneal/flash-attention-3' could not verify
publisher trust status. Set trust_remote_code=True ...
  caused by: 404 https://huggingface.co/api/organizations/varunneal/overview
```

The pod had `kernels` **0.16.1**; the pinned nanochat commit's `uv.lock` says
**0.11.7**. Plain `uv sync` had re-resolved and rewritten the lockfile
(`git status` showed `M uv.lock`). Version 0.16 added a publisher-trust check
that only knows about organisations, and the kernel author is a user account.
0.11.7 has no such check. Restoring the lockfile and running
`uv sync --extra gpu --frozen` installed kernels 0.11.7 and huggingface_hub
0.34.4; nanochat then reported `HAS_FA3=True USE_FA3=True` and a bf16 forward
pass ran through FA3 with a sliding window.

So the 50%-confidence clue about the organisation 404 was the whole story, and
the 60%-confidence guess about attempt #1 is now ~90%: the August run would
have had the same re-resolved lockfile.

Fix: `--frozen` in `autopilot.sh` and `fa3_check.sh`. Lesson: a lockfile is
only a pin if you tell the tool to honour it.

## Still open

- ~~8x H100 SXM capacity on RunPod~~ Resolved: attempt #3 got a pod the same day

---

# Addendum: attempt #3 succeeded, 13 September 2026

**Outcome:** CORE **0.267222** (GPT-2 0.256525), 2h25m end to end, ~$69 plus ~$1
for a failed first launch. Base and chat weights in `joeflynn99/nanochat-d24`.
Not a failure, but one launch failed and two latent bugs surfaced, so they are
recorded here.

## Timeline (UTC)

| Time | Event |
|---|---|
| 15:29 | First launch (pod `bgcw63sc1fus3f`). FA3 preflight fails at 15:30:23; pod self-terminates, ~$1 |
| ~15:35 | Fix made and verified locally. Stale HF repos renamed to `nanochat-d24-attempt2` and `-attempt3` |
| 15:37 | Relaunch (pod `g5unupmffu9kjt`). `HAS_FA3=True USE_FA3=True` at 15:37:54 |
| 15:44 | Gate: ETA 99.5 min, projected $79.24, watchdog re-armed to 3.8 h |
| 16:10 | Step 1,392 checkpoint saved. Checkpoint shipper dies (latent bug 1) |
| 17:32 | Pretraining done, CORE 0.2672 |
| 17:38 | Final base model, meta, and tokenizer copied to HF by a one-off script, with Joe's go-ahead; size verified |
| 17:38–18:02 | Base eval (CORE 0.267222), SFT, chat evals, samples |
| 18:02:50 | `DONE (elapsed 2h25m)`, `UPLOAD COMPLETE` (7 files), logs shipped |
| 18:04 | SSH refused |

## Failed launch: `hf_transfer`

`kernels` was correctly 0.11.7, but the FA3 download raised
`ValueError: Fast download using 'hf_transfer' is enabled (HF_HUB_ENABLE_HF_TRANSFER=1) but 'hf_transfer' package is not available`.
The 8-GPU pod image sets that variable; the 1-GPU diagnostic pod did not.
Reproduced on the laptop with huggingface_hub 0.34.4 (`1` fails, `0` works).
Fix: `export HF_HUB_ENABLE_HF_TRANSFER=0` in `autopilot.sh`, placed *after*
sourcing `/etc/rp_environment` so that file cannot turn it back on. Same in
`fa3_check.sh`, which also prints the pod's original value.

The preflight added after attempt #2 caught this in one minute, before the
download. It was the check working.

## Latent bug 1: checkpoint shipper killed by an inherited `set -e`

`start_ckpt_shipper` runs after `set -e`, so its subshell inherits errexit and
pipefail. `newest=$(ls meta_*.json | sort | tail -1)` fails when
`base_checkpoints/d24/` exists but no `meta_*.json` does yet, a window of about
5 seconds at the first save. The 60-second poll landed in it, and the shipper
exited silently. No intermediate checkpoint was shipped for the whole run. The
log shipper survived because it starts before `set -e`. The exit-path upload
was unaffected.

It passed the depth-12 rehearsal on 2026-09-13 only because the poll did not
land in the window that time. Fix: `|| true` on that pipeline.

## Latent bug 2: progress mirror pattern never matched

The `tail -f | grep` that copies progress into `main.log` looked for
`step 0*(...) ` (a trailing space). nanochat prints `step 01500/05568`. So
`main.log`, and the HF `logs/run.log` built from it, showed nothing between the
gate and the end of pretraining. The gate was unaffected because it reads
`pretrain.log` directly. Fix: pattern `step 0*(1|50|[0-9]*00)/`.

## What worked

- FA3 preflight: caught a new environment fault for ~$1, before the download
- Gate: measured the true pace, sized the watchdog from it
- Absence check (`WARNING|not available|fallback`): 0 all run, in both logs
- Exit path: uploaded base, SFT, evals, samples, and logs, then self-terminated

## Fixed after the run (2026-09-13)

1. `HF_HUB_ENABLE_HF_TRANSFER=0` (`autopilot.sh`, `fa3_check.sh`)
2. `|| true` on the checkpoint shipper's `ls` pipeline
3. Progress mirror pattern

`bash -n` only; not yet re-run on a pod. The next pod run should confirm a
`[CKPT-SHIP ...] uploaded` line at its first checkpoint.
