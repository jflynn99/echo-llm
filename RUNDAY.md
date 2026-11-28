# Run day — operational checklist

> **✅ Attempt #3 succeeded, 2026-09-13.** CORE **0.267222** (GPT-2 0.256525),
> 2h25m, ~$69. Weights in `joeflynn99/nanochat-d24` (base `model_005568.pt`,
> chat `chatsft_checkpoints/d24/model_000466.pt`). Results in
> `results/attempt3-d24/`, story in `STORY.md` Parts 8 to 10, details in the
> `POSTMORTEM.md` addendum. Three script fixes were made after the run
> (`hf_transfer`, checkpoint shipper, progress mirror). Everything below is kept
> as the record of how it was run.

---

# ⚠️ START HERE: attempt #2 (depth-24, the GPT-2 run)

**Attempt #1 on 2026-08-02 failed. Read `POSTMORTEM.md` before doing anything.**
Short version: a depth-24 run was killed by a 3-hour watchdog set from an
unmeasured guess. $87.98 spent, no model. The salvage path then uploaded a
different run's checkpoints and reported success.

**Reviewed again 2026-09-07** (see "What changed in the 2026-09-07 review" at
the end of this section). All six postmortem fixes are now implemented. This
section is the whole procedure.

**Repriced 2026-09-13.** H100 SXM rose from $2.99 to $3.49/GPU ($27.92/hr for 8).
The run is the same number of hours; every dollar figure below was rescaled to
the new price (see "Repricing" under "Depth 24 costing").

## ⛔ Attempt #2 aborted at the gate, 2026-09-13. Read this before attempt #3

The gate worked: measured ETA 172 min, projected $118 against the $105 ceiling,
aborted at ~$15. **Cause: Flash Attention 3 did not load** and nanochat fell
back to PyTorch SDPA, which cannot do sliding-window attention. Throughput was
~0.56M tok/s instead of the ~1M Karpathy gets. Attempt #1's inferred pace
(≤0.6M) matches, so "RunPod is slow" was probably wrong both times; it was the
attention kernel both times. Full write-up in `POSTMORTEM.md`.

**Cause found and fixed, 2026-09-13 evening, on a 1x H100 for ~$1.** `uv sync`
on the pod re-resolved nanochat's lockfile and installed `kernels` 0.16.1
instead of the locked 0.11.7. Version 0.16 added a publisher-trust check that
looks the kernel author up as an *organisation*; `varunneal` is a user, the
lookup 404s, and the loader refuses with "set trust_remote_code=True". nanochat
swallows that and falls back to SDPA. **Fix:** `uv sync --extra gpu --frozen`,
which installs the commit's lockfile exactly as Karpathy ran it. Verified on the
pod: `HAS_FA3=True USE_FA3=True` and a forward pass through FA3.

**Attempt #3 procedure, in order:**

1. ~~Diagnose on a 1x H100~~ **Done 2026-09-13.** `scripts/fa3_check.sh` found
   it (see above) and `autopilot.sh` now syncs with `--frozen`. Re-run
   `fa3_check.sh` only if nanochat is re-pinned to a different commit.
2. **Preflight now asserts FA3.** `autopilot.sh` loads the kernel right after
   `uv sync`, BEFORE the 17 GB download, and dies with the real traceback if it
   fails. The gate also aborts if the pretrain log contains
   `Flash Attention 3 not available`.
3. **No depth-12 rehearsal this time.** The rehearsal's remaining job (prove the
   gate, shipper, and upload on real hardware) was done for real on 2026-09-13,
   and its ~$7 is better spent on margin. The 1-GPU diagnostic plus the new
   preflight cover the FA3 question.
4. **Budget for the $121 in the account, no further top-up:**

   | Item | Value |
   |---|---|
   | `MAX_HOURS` | **4.0** (was 4.5), so the hard cap is ~$112 at $27.94 |
   | `MAX_COST_USD` | **105** (unchanged) |
   | `RATE_USD_HR` | **27.94** (what the console showed on 2026-09-13) |
   | Balance needed | $112 cap; ~$120 after the diagnostic covers it with ~$8 spare |
   | Gate maths | Karpathy pace 3.07 h = $86 passes; middle 3.6 h = $101 passes; watchdog = min(proj×1.25+0.25, 4.0) |

   A 4.0 h cap still clears the middle scenario with 24 minutes to spare. If
   the gate projects above $105 **with FA3 confirmed loaded**, that is new
   information; abort and re-plan, do not stretch the cap.
5. Launch command for the main run becomes:

   ```bash
   $SSH "tmux new -d -s main 'export HF_TOKEN=\$(cat ~/.hf_token); export HF_REPO=joeflynn99/nanochat-d24; \
      export DEPTH=24 MAX_COST_USD=105 MAX_HOURS=4.0 RATE_USD_HR=27.94; bash ~/autopilot.sh 2>&1 | tee ~/main.log'"
   ```

   Expect `=== FLASH ATTENTION 3 CHECK ===` then `HAS_FA3=True USE_FA3=True`
   within ~3 minutes of launch. If instead it says `FATAL: Flash Attention 3
   did not load`, the pod terminates itself having spent about $2. That is the
   check working.

The 8x H100 SXM pool was empty again by the time attempt #2 was diagnosed.
Capacity comes and goes by the hour; the diagnostic needs only one H100, so
do step 1 whenever a single card is free and keep the fix ready.

**A note on "operator" behaviour:** the SDPA warning was in the rehearsal log
and the operator passed the rehearsal anyway, because none of the six criteria
mentioned it and the poll only searched for `!!`, `Error`, `Traceback`, `GATE`,
and `CKPT-SHIP`. `WARNING` is now on that list and is a rehearsal fail. Lesson
for the rules section: an operator checks for the absence of bad lines, not just
the presence of good ones.

## Decisions already made

> **For attempt #3 the block above overrides this table where they differ:**
> `MAX_HOURS=4.0`, `RATE_USD_HR=27.94`, balance ~$120 with no further top-up,
> and no depth-12 rehearsal. Everything else here still stands.

| Setting | Value | Why |
|---|---|---|
| Depth | **24** (~730M params, 5,568 steps, 5.84B tokens) | The goal is CORE > 0.256525 (GPT-2). Karpathy's five d24 runs on this config averaged 0.2626; d18 scored 0.199 and d20 would land ~0.22–0.24, short of the bar. Depth 20 remains the fallback if the gate aborts (see "Depth 24 costing" below) |
| Hardware | **8x H100 SXM**, Secure Cloud, **$3.49/GPU = $27.92/hr** (2026-09-13) | Best perf/$ for this code; A100 is slower AND dearer because nanochat needs `--fp8` (Hopper only). **Exactly 8 GPUs**: 6 or 7 will not split the batch evenly, and NVL/PCIe variants talk between GPUs too slowly. If 8x SXM is out of capacity, wait |
| Container disk | **150 GB** | 17 GB dataset + checkpoints |
| Network volume | **NONE** | It keeps billing after the pod is terminated |
| nanochat commit | **`92d63d4`** (pinned in `autopilot.sh`) | The scripts were verified against this commit. A fresh master clone could change flags or log formats the gate parses |
| Cost ceiling | **`MAX_COST_USD=105`** | Enforced by the gate against a measured projection. Rescaled from $90 on 2026-09-13 for the price rise, so it passes and aborts at exactly the same run speeds as before: Karpathy's pace (~$84) and a middling one (~$101) pass; attempt #1's pace (~$117) aborts for ~$14. **Do not raise it to make the run fit** |
| Rate | **`RATE_USD_HR=27.92`** on BOTH launch commands | The script default is still $23.93. Forgetting this makes the gate under-project every run by 14% |
| Hard cap | **`MAX_HOURS=4.5`** (~$126) | Worst case if the projection is badly wrong. The re-armed watchdog can tighten this, never loosen it |
| RunPod balance | **≥ $137** before boot | The balance is the only provider-side cap and hitting $0 kills the pod with NO salvage (intermediate checkpoints are shipped, SFT is not). It must fund rehearsal (~$7) + the hard cap (~$126) **without counting on auto-recharge**, so the watchdog always fires first |
| Auto-recharge | **$25 when balance drops below $10**, insurance only | At $137 the balance only reaches $10 about 4.3 h into the main run, just before the 4.5 h cap, so it should never fire. It repeats on every crossing and a failed card charge would go unnoticed, so it is NOT the budget; the funded watchdog is |
| Supervision | **Present throughout** | ~5 hours including rehearsal. Attempt #1 outlasted attention |

Expected shape of a good run: ~20 min setup, ~100–150 min pretraining, ~50 min
eval + SFT + samples + upload. Roughly 3 to 3.6 hours, roughly $84 to $101, plus
the ~$7 rehearsal. The gate will tell you the real number about 25 minutes in.

## Before booting

- [ ] RunPod balance at least **$137** ($117 after the 2026-09-13 top-up, so add ~$20 more)
- [x] $25 auto-recharge when balance drops below $10 (set 2026-09-13). Re-open the billing page on run day and confirm it still shows that
- [ ] Account hourly spend limit ~$30/hr, and above the pod price (it is a RATE cap, not a budget cap)
- [ ] Confirm ~5 clear hours
- [ ] `hf auth login` still valid: `.venv/Scripts/python.exe scripts/check_preflight.py --test-write`
- [x] Delete or rename the mislabelled `joeflynn99/nanochat-d24` repo on Hugging Face (confirmed gone 2026-09-13; only `nanochat-rehearsal` remains)
- [ ] `bash -n scripts/autopilot.sh` passes locally. No edits to the scripts after this point

## Deploy

8x H100 SXM · Secure Cloud · On-Demand · 150 GB container disk · no network
volume · PyTorch/CUDA 12.8 template · SSH key attached.

**Check the $/hr the console shows BEFORE clicking Deploy.** Everything below
assumes **$27.92/hr**.
- **Higher than $27.92:** do not deploy. The balance maths no longer holds. Stop
  and re-plan on the laptop.
- **Lower than $27.92:** deploy, and replace `27.92` with the real price in both
  launch commands. Leave `MAX_COST_USD` and `MAX_HOURS` as written.

**Use the "SSH over exposed TCP" connection string** (`root@<ip> -p <port>`).
The `ssh.runpod.io` proxy is interactive-only and cannot be scripted.

## Run

Every SSH command below uses these options. `accept-new` stops the first
connection hanging on the host-key prompt (fatal inside a non-interactive tool),
`BatchMode` makes it fail instead of prompting for a password.

```bash
# from the laptop (Git Bash). Fill these two in from the RunPod console:
export POD_IP=<ip> POD_PORT=<port>
export SSH="ssh -p $POD_PORT -i ~/.ssh/id_ed25519 -o StrictHostKeyChecking=accept-new -o BatchMode=yes root@$POD_IP"

scp -P $POD_PORT -i ~/.ssh/id_ed25519 -o StrictHostKeyChecking=accept-new \
    scripts/autopilot.sh scripts/push_to_hf.py root@$POD_IP:~/
.venv/Scripts/python.exe -c "from huggingface_hub import get_token; import sys; sys.stdout.write(get_token())" \
  | $SSH "cat > ~/.hf_token && chmod 600 ~/.hf_token"
$SSH "echo POD=\$RUNPOD_POD_ID; nvidia-smi --query-gpu=name --format=csv,noheader | wc -l; which runpodctl"
# expect: a pod id, 8, and a path to runpodctl. If any is missing, STOP.
```

### Step 1: rehearsal (~15 min, ~$7). Proves the NEW gate code on real hardware.

```bash
$SSH "tmux new -d -s test 'export HF_TOKEN=\$(cat ~/.hf_token); export HF_REPO=joeflynn99/nanochat-gatetest; \
   export DEPTH=12 MAX_COST_USD=40 MAX_HOURS=1 RATE_USD_HR=27.92 NO_TERMINATE=1 SKIP_SFT=1 LOG_FILE=\$HOME/test.log; \
   bash ~/autopilot.sh 2>&1 | tee ~/test.log'"
```

`MAX_COST_USD=40`, not 25: at depth 12 the projection is ~$25 because the
post-pretraining allowance is sized for the big run, and a ceiling of 25 would
make the gate fail for the wrong reason. `SKIP_SFT=1` because the SFT and
sample path was proven on 2026-08-02; the gate and the checkpoint shipper are
what is new.

Poll with `$SSH "tail -n 5 ~/test.log"` every few minutes. It is done when the
log says `NO_TERMINATE=1 -- leaving the pod UP`. **Rehearsal pass criteria, all
required:**

- `nanochat pinned at 92d63d4`
- `HAS_FA3=True USE_FA3=True` after `=== FLASH ATTENTION 3 CHECK ===`, and **no
  line containing `WARNING` or `Flash Attention 3 not available` anywhere in the
  log** (`$SSH "grep -c WARNING ~/test.log"` must print 0). This is the check
  that was missing on 2026-09-13
- `Expected ~1680 steps; saving a checkpoint every 420 steps`
- A `GATE PASSED` block with a measured ETA and a projected cost `at $27.92/h` (proves the rate got through)
- At least one `[CKPT-SHIP ...] uploaded step 420` line (the mid-run shipper works)
- `UPLOAD COMPLETE` from the exit path, then `leaving the pod UP`
- From the laptop: `.venv/Scripts/python.exe -c "from huggingface_hub import list_repo_files; print(list_repo_files('joeflynn99/nanochat-gatetest'))"` lists `base_checkpoints/d12/model_001680.pt` and `logs/run.log`

If any criterion fails, **terminate the pod and fix it on the laptop.** Do not
patch the script on the pod. Rebooting costs a few minutes; a script edited under
the meter is how attempt #1 happened.

### Step 2: clear the rehearsal, keep the dataset

```bash
$SSH "rm -rf ~/.cache/nanochat/base_checkpoints ~/.cache/nanochat/chatsft_checkpoints ~/.cache/nanochat/base_eval; ls ~/.cache/nanochat"
```

This matters. Leaving `d12` on disk is what confused the uploader last time.
The uploader now guards against it, but not needing the guard is better.

### Step 3: the real thing (~3–3.6 h, ~$84–101 expected, $126 hard cap)

```bash
$SSH "tmux new -d -s main 'export HF_TOKEN=\$(cat ~/.hf_token); export HF_REPO=joeflynn99/nanochat-d24; \
   export DEPTH=24 MAX_COST_USD=105 MAX_HOURS=4.5 RATE_USD_HR=27.92; bash ~/autopilot.sh 2>&1 | tee ~/main.log'"
```

`HF_REPO` is `nanochat-d24`. The old mislabelled repo of that name was confirmed
deleted on 2026-09-13, so this creates a fresh one. If it has somehow reappeared,
delete it before launching: the uploader would add real d24 files next to stale ones.

## What to watch for

About 25 minutes in (after the 170-shard download, tokenizer training, and 50
training steps) the gate prints the go/no-go. At Karpathy's pace it looks like:

```
  GATE: measured ETA for pretraining = 99.0 min (x1.15 for evals = 113.9 min)
  GATE: elapsed so far               = 0h22m
  GATE: allowance after pretraining  = 0.8 h
  GATE: projected TOTAL runtime      = 3.07 h
  GATE: projected TOTAL cost         = $85.71 at $27.92/h
  GATE: your ceiling                 = $105
GATE PASSED. Re-arming watchdog from the MEASURED time, not a guess.
Watchdog armed: hard terminate in 4.09h
```

An ETA above ~150 min means RunPod is running at attempt #1's pace and the
projection will exceed $105. If projected > ceiling, or no ETA could be read, it
aborts with exit 3 and terminates the pod. That costs ~$14 and is a **success**,
not a failure. It is the mechanism working, and it answers the question attempt
#1 could not.

Then: `Expected ~5568 steps; saving a checkpoint every 1392 steps`, and a
`[CKPT-SHIP]` line roughly every 25–35 minutes as each checkpoint lands on
Hugging Face. Live progress is mirrored to
`https://huggingface.co/joeflynn99/nanochat-d24` under `logs/run.log`, updated
every 2 minutes. Readable from a phone.

## Success looks like

- CORE metric **> 0.256525** (the GPT-2 baseline). Expect ~0.26; the margin is thin
- `base_checkpoints/d24/model_005568.pt` and `chatsft_checkpoints/d24/` on Hugging Face
- `samples.md` with the model answering six questions
- `$SSH ...` gives connection refused; RunPod console shows no pods; spend rate $0.000/hr
- Billing page checked. Actually look at it.

## If it aborts at the gate

Do not immediately retry bigger. Read `logs/run.log` on Hugging Face, find why
throughput was low, and fall back to depth 20 (`DEPTH=20 MAX_COST_USD=70
MAX_HOURS=3.25 RATE_USD_HR=27.92`, ~$56, CORE ~0.23, a finished model but not
GPT-2 grade). The balance left after an abort (~$116) covers its ~$91 hard cap
without another top-up. **Do not
raise the ceiling to make a run fit.** That ceiling is the only thing capping
total spend.

## Depth 24 costing (why the numbers above are what they are)

Decided 2026-09-07: the goal is to beat GPT-2, so the run is depth 24 and depth
20 is the fallback. `DEPTH=24`: 5.84B tokens, 5,568 steps, checkpoint every
1,392. Two real throughput data points exist. Karpathy's five d24 runs
(`dev/LEADERBOARD.md`, run 6) pretrained in 99 min each, which is 0.98M tok/s.
Attempt #1 on RunPod ran ~2h40m of pretraining and did not finish, which means
RunPod delivered at most ~0.6M tok/s, or something stalled; the logs died so we
cannot tell which.

| Scenario | tok/s | Pretrain (x1.15 evals) | Total (0.3 h setup + 0.8 h post) | Cost at $23.93/h |
|---|---|---|---|---|
| Karpathy's hardware | 0.98M | 1.9 h | 3.0 h | ~$72 |
| Middle | 0.75M | 2.5 h | 3.6 h | ~$86 |
| Attempt #1's RunPod pace | 0.60M | 3.1 h | 4.2 h | ~$100 |

**Superseded by "Repricing, 2026-09-13" below. Do not use these numbers.**
Original 2026-09-07 settings: `DEPTH=24 MAX_COST_USD=90 MAX_HOURS=4.5`, balance **≥ $115** before
boot (a $100 top-up), a single $25 auto-recharge trigger as insurance, and ~5
clear hours. Balance maths: rehearsal ~$6 + hard cap 4.5 h × $23.93 = ~$114, so
the watchdog always fires before the money runs out; a $75 top-up would leave
the pessimistic run dying at $0 around 3.6 h, mid-SFT, with no salvage. The $25
trigger repeats on every threshold crossing, so it is insurance against
arithmetic and price drift, not a budget. A $90 ceiling passes the first two rows and
aborts the third at ~$12 spent, which is the point: it pays $12 to find out
whether RunPod is as slow as attempt #1 suggested, instead of $100. Do not set
the ceiling to 100 "so it definitely runs"; that removes the only cheap exit.

Expected CORE at depth 24 with this commit: ~0.26 (leaderboard average 0.2626
over five runs). Thin margin, so one bad run can land at 0.255.

### Repricing, 2026-09-13

The table above uses $23.93/hr. On 2026-09-13 RunPod showed H100 SXM at
$3.49/GPU, $27.92/hr for 8 (+17%). The decision was to keep the same **hours**
and rescale the dollars, so a run passes or aborts at the same speed as before:

| Scenario | Total hours | At $23.93/h | At $27.92/h | Gate at $105 |
|---|---|---|---|---|
| Karpathy's hardware | 3.0 h | $72 | $84 | pass |
| Middle | 3.6 h | $86 | $101 | pass |
| Attempt #1's pace | 4.2 h | $100 | $117 | abort (~$14) |

- `MAX_COST_USD` 90 → **105**, `RATE_USD_HR` → **27.92**, `MAX_HOURS` stays **4.5**
- Hard cap 4.5 h × $27.92 = $125.64, plus ~$7 rehearsal = ~$133, so balance
  **≥ $137** with no reliance on auto-recharge. At $117 the balance would hit
  the $10 recharge trigger ~3.6 h into the main run, which is inside the range
  of a run that passes the gate. That would make the $25 recharge part of the
  budget, which it must not be
- Depth 20 fallback: `MAX_COST_USD` 60 → 70, ~$56 expected
- Keeping $90 at the new price was rejected: only a Karpathy-pace run would
  pass, so an abort was the likely outcome on the last planned attempt

## Aborting by hand

Ctrl-C to the autopilot triggers the EXIT trap: salvage upload, then terminate.
That is the correct abort. Anything else skips the salvage.

```bash
$SSH "tmux send-keys -t main C-c"          # then poll tail until the pod is gone
$SSH "runpodctl remove pod \$RUNPOD_POD_ID" # last resort only, skips salvage
```

If SSH is dead, terminate from the RunPod console in the browser.

---

## Rules for an AI operator (Claude Code / Opus driving this)

This procedure will probably be executed by Claude Code with Opus at the
keyboard and Joe watching. The scripts do the safety work. The operator's job
is to type the commands above, in order, and to **not improvise**. Specifically:

1. **Nothing blocks.** The Bash tool times out at 2 minutes (10 max). Never run
   `autopilot.sh`, `tmux attach`, `tail -f`, `watch`, or a bare interactive
   `ssh` in the foreground. Launch only via `tmux new -d` as written, then poll
   with short `tail -n 5` commands. A tool timeout can SIGHUP whatever it
   started; tmux is the only thing that protects the run from that.
2. **No edits to `autopilot.sh` or `push_to_hf.py` on the pod, ever.** If
   something is wrong, terminate, fix locally, `bash -n`, re-`scp`, reboot. The
   scripts have been reviewed against the pinned nanochat commit; a "quick fix"
   under the meter has not been.
3. **Do not raise `MAX_COST_USD` (105), `MAX_HOURS` (4.5), or `DEPTH` (24) to make a run fit.**
   Not once, not "just by a bit", not if Joe seems to want it in the moment. If
   Joe insists, say the postmortem number ($87.98) out loud first and get an
   explicit yes.
4. **One pod, one run at a time.** Never deploy a second pod. Never start
   `main` while `test` is still running (`$SSH "tmux ls"` shows what is up).
5. **Do not run `push_to_hf.py` by hand while the autopilot is running.** The
   shipper and the exit trap already do it; a manual one races them.
6. **Do not "help" the run.** No killing stuck-looking processes, no `nvidia-smi`
   tuning, no restarting the dataset download. A 170-shard download and a
   `torch.compile` warmup both look like a hang for a few minutes. The watchdog
   handles real hangs.
7. **Poll every ~10 minutes, not continuously.** `tail -n 5` only. Do not `cat`
   the log; it fills the context window and a long session is where judgement
   degrades. Report to Joe: current step, ETA, and any line with `!!`, `Error`,
   `Traceback`, `WARNING`, `GATE`, or `CKPT-SHIP`. Once per run, also grep for
   what should be ABSENT: `grep -c -E "WARNING|not available|fallback"` must be
   0. On 2026-09-13 the fatal warning was in the log from the start and the
   operator only looked for the lines it expected to see.
8. **Three decision points need Joe, and only three:** (a) rehearsal pass
   criteria met, proceed to wipe and main? (b) gate output, does the projection
   look sane? (c) run done, verify the HF file list and pod termination. Do not
   ask for permission for anything else in the procedure; do not do anything
   outside the procedure without asking.
9. **Secrets stay in files.** The HF token goes via `~/.hf_token` as written.
   Never paste a token into chat, a log, or a command line that gets echoed.
10. **Verify termination yourself, then have Joe verify it in the console.**
    `connection refused` from `$SSH` is necessary, not sufficient. The billing
    page is the truth.
11. **If anything is unclear, the safe move is Ctrl-C via tmux** (salvage then
    terminate), not waiting to see what happens. A wasted $10 is fine. A
    forgotten pod is not.

## What changed in the 2026-09-07 review

Found by re-reading the scripts against the nanochat source at commit `92d63d4`:

| Problem | Fix |
|---|---|
| Step count assumed a fixed 524k batch. nanochat auto-scales it to 1M tokens at depth 20, so the script predicted 6,640 steps (real: 3,320) and would have saved only 2 checkpoints, not 4. The postmortem's "11,136 steps" for d24 had the same bug (real: 5,568) | Formula mirrors `base_train.py` including the batch-size scaling |
| nanochat's printed ETA counts optimizer steps only. Val evals every 250 steps, CORE evals at step 2000 and at the end, and sampling are not in it | Gate multiplies the ETA by 1.15 (`ETA_FUDGE`) and the post-pretraining allowance is 0.8 h (`POST_H`) instead of 0.6, because SFT scales with depth |
| The salvage guard resolved the model tag from `chatsft_checkpoints/` first. After a d12 rehearsal on the same pod, a killed d20 run would resolve to d12, trip the mismatch guard, and refuse to upload the good d20 base checkpoint | `--expect-tag` now resolves directly to that tag if it exists in either checkpoint dir. Also refuses (exit 2) if no `model_*.pt` is in the plan, so a tokenizer-only upload can no longer print `UPLOAD COMPLETE` |
| "Upload checkpoints during training" (postmortem fix 4) was listed as done but not implemented. Only our own watchdog/trap uploaded, so a pod killed by RunPod (balance at $0) would lose everything | Background checkpoint shipper pushes each intermediate base checkpoint to HF within ~90 s of it being saved |
| The re-armed watchdog could exceed `MAX_HOURS` (projection 2.5 h at a $60 ceiling gave a 3.6 h watchdog = $87, the same number that failed last time) | Margin is 1.25x + 15 min and clamped to `MAX_HOURS`. `MAX_HOURS` is now explicitly sized from the balance |
| If the gate could not read an ETA within 20 min it silently continued on the 4 h default, which is the 2026-08-02 failure again | Aborts with exit 3 unless `GATE_OPTIONAL=1` |
| Fresh `git clone` of nanochat master on run day | Pinned to `92d63d4` (`NANOCHAT_COMMIT`) |
| Rehearsal ceiling of $25 would fail spuriously at depth 12 with the depth-20 allowances | Rehearsal uses `MAX_COST_USD=40 SKIP_SFT=1` |
| Log shipper hard-coded `~/main.log`, so the rehearsal never exercised it | `LOG_FILE` env var |
| Script default was `DEPTH=24`; a forgotten env var would launch the run that failed | Default is 20 |
| SSH from a non-interactive tool hangs on the first host-key prompt | `-o StrictHostKeyChecking=accept-new -o BatchMode=yes` on every command |

---

## After run day: fine-tune it on your own writing

> **Superseded 2026-09-13 by `ASSISTANT_PLAN.md`,** which folds this fine-tune
> into one SFT run together with constitution data from an open-weight teacher.
> The corpus notes below still apply.

Deliberately **not** part of run day. Keep the expensive run clean and
single-variable; do this afterwards, as often as you like, for pennies.

The corpus is already built and audited:

```
corpus/personal_sft.jsonl   243 conversations, ~198k tokens, validated against
                            nanochat's role-alternation asserts
corpus/personal.parquet     same content, 'text' column, pretraining format
corpus/MANIFEST.md          every file kept and dropped, with reasons
```

Regenerate any time with `python scripts/prep_corpus.py --dry-run` (then without).

Why not fold this into pretraining: ~198k tokens against ClimbMix's ~10B is
0.002%. It would have no measurable effect, and forcing an effect by repeating
it hundreds of times produces verbatim memorisation, not voice.

**Before you fine-tune, re-read `corpus/MANIFEST.md`.** The content scan drops
any file mentioning employer terms — 76 files at last run, 64 of them
`03-Wiki/ai-engineering` notes. Weights go to a third party; that filter is the
only thing standing between your vault and Hugging Face.

Keep the un-fine-tuned base model on HF too. Having a clean "before" to compare
against is the more interesting thing to write up.
