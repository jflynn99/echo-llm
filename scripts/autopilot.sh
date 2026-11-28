#!/usr/bin/env bash
#
# autopilot.sh -- run the nanochat speedrun unattended, then terminate the pod.
#
# THE PROBLEM THIS SOLVES
# An 8xH100 pod bills ~$24/hour whether or not anyone is watching it. The
# expensive failure is not a crashed run, it is a *forgotten* one: a pod left
# up overnight costs more than the training did. So this script is built so the
# pod shuts itself down on success AND on failure AND if it hangs.
#
# THREE INDEPENDENT SAFETY NETS, because any one of them can fail:
#   1. trap on EXIT      -- catches normal exit, errors, and Ctrl-C
#   2. background watchdog -- hard kill after MAX_HOURS regardless of state
#   3. fail-fast preflight -- refuses to start a 2-hour run if the HF token is
#                             missing, so you never train and then fail to save
#
# ORDER MATTERS: weights are uploaded to Hugging Face BEFORE the pod is
# terminated. A terminated pod is unrecoverable; an upload can be retried.
#
# USAGE (on the pod, inside tmux):
#   export HF_TOKEN=hf_xxx
#   export HF_REPO=joeflynn99/nanochat-d24
#   bash autopilot.sh 2>&1 | tee ~/main.log
#
# FLAGS (env vars):
#   DEPTH=20          model depth. 12 for the rehearsal, 24 for the GPT-2 run,
#                     20 for the cheaper fallback. Default is deliberately the
#                     cheaper run: a forgotten env var must not launch the big one
#   MAX_HOURS=4       watchdog hard limit -- size it from the RunPod BALANCE
#   MAX_COST_USD=60   gate ceiling, checked against a MEASURED projection (90 for d24)
#   RATE_USD_HR=23.93 the $/hr shown in the RunPod console -- set it to the real one
#   NO_TERMINATE=1    do everything except kill the pod (for testing)
#   SKIP_SFT=1        pretrain only, no conversational fine-tune
#   LOG_FILE=~/x.log  the file `tee` writes to (shipped to HF every 2 min)
#
set -uo pipefail

DEPTH="${DEPTH:-20}"
MAX_HOURS="${MAX_HOURS:-4}"
HF_REPO="${HF_REPO:-}"
NO_TERMINATE="${NO_TERMINATE:-0}"
SKIP_SFT="${SKIP_SFT:-0}"
WANDB_RUN="${WANDB_RUN:-dummy}"
NPROC="${NPROC:-8}"
# Gate settings (CHANGE 4). MAX_COST_USD is a hard ceiling checked against a
# MEASURED projection once training is underway -- abort costs ~$10, not $88.
MAX_COST_USD="${MAX_COST_USD:-60}"
RATE_USD_HR="${RATE_USD_HR:-23.93}"
GATE_MIN_STEP="${GATE_MIN_STEP:-50}"
# base_train's printed ETA counts ONLY optimizer steps. Val evals (every 250
# steps), CORE evals (step 2000 + final, ~500 examples/task) and sampling are
# not in it. Inflate the measured ETA before projecting cost.
ETA_FUDGE="${ETA_FUDGE:-1.15}"
# Hours for everything after pretraining: base_eval + SFT + chat_eval + samples
# + upload. 0.6 was measured at depth 12; SFT scales with depth, so 0.8 at d24.
POST_H="${POST_H:-0.8}"
# If the gate cannot read an ETA within its window, abort rather than fall back
# to a guessed watchdog (a guessed watchdog is exactly what failed on 2026-08-02).
# Set GATE_OPTIONAL=1 to continue anyway (attended runs only).
GATE_OPTIONAL="${GATE_OPTIONAL:-0}"
# Upload every intermediate base checkpoint as it is written (postmortem fix 4),
# so a run that dies for ANY reason -- including RunPod killing the pod when the
# balance hits zero, which bypasses every trap in this file -- still leaves a
# usable model behind. Set SHIP_CKPT=0 to disable.
SHIP_CKPT="${SHIP_CKPT:-1}"
# Pin nanochat to the commit these scripts were verified against. A fresh
# `git clone` of master on run day could change flags or log formats that the
# gate parses, and there would be no way to find out until the meter is running.
NANOCHAT_COMMIT="${NANOCHAT_COMMIT:-92d63d4e8bb4df75c3b71618f31ddde2378b2bcd}"

WORKDIR="${WORKDIR:-$HOME/nanochat}"
NOTES="$HOME/RUN_NOTES.md"
LOG_FILE="${LOG_FILE:-$HOME/main.log}"   # what `tee` writes; shipped to HF every 2 min
START_EPOCH=$(date +%s)

# RunPod defines RUNPOD_POD_ID in /etc/rp_environment, which is sourced by
# ~/.bashrc -- and .bashrc is NOT read by non-interactive shells. So under
# `ssh host "bash autopilot.sh"` or some tmux setups the variable is empty and
# self-termination silently does nothing, leaving the pod billing. Source it
# explicitly rather than trusting the environment.
if [[ -z "${RUNPOD_POD_ID:-}" && -f /etc/rp_environment ]]; then
    # shellcheck disable=SC1091
    source /etc/rp_environment
fi

# Attempt #3 (2026-09-13) died at the FA3 check: the pod's environment set
# HF_HUB_ENABLE_HF_TRANSFER=1 but the frozen venv does not ship hf_transfer, so
# huggingface_hub raised on the kernel download. The 1x diagnostic pod did not
# set it. Force it off AFTER sourcing rp_environment (which may be what sets it)
# so the check, base_train's own kernel load, and every upload inherit it.
export HF_HUB_ENABLE_HF_TRANSFER=0

log() { echo "[$(date -u +%H:%M:%S)] $*"; }
note() { echo "$*" >> "$NOTES"; }

elapsed() {
    local s=$(( $(date +%s) - START_EPOCH ))
    printf '%dh%02dm' $((s/3600)) $(((s%3600)/60))
}

# -----------------------------------------------------------------------------
# Termination. Called by the EXIT trap and by the watchdog.

terminate_pod() {
    if [[ "$NO_TERMINATE" == "1" ]]; then
        log "NO_TERMINATE=1 -- leaving the pod UP. You must kill it yourself."
        log "   runpodctl remove pod \$RUNPOD_POD_ID"
        return 0
    fi
    if [[ -z "${RUNPOD_POD_ID:-}" ]]; then
        log "!! RUNPOD_POD_ID is unset -- cannot self-terminate."
        log "!! GO AND KILL THIS POD MANUALLY IN THE RUNPOD CONSOLE."
        return 1
    fi
    log "Terminating pod $RUNPOD_POD_ID ..."
    runpodctl remove pod "$RUNPOD_POD_ID" || {
        log "!! runpodctl failed. KILL THIS POD MANUALLY."
        return 1
    }
}

# -----------------------------------------------------------------------------
# Watchdog: a hard backstop that does not depend on the main script being
# healthy. If the run hangs (a wedged NCCL collective, a stuck download, a
# prompt waiting on stdin that will never come) this still fires.

arm_watchdog() {
    local hours="${1:-$MAX_HOURS}"
    # Re-arming: kill the previous one so we never have two racing.
    if [[ -n "${WATCHDOG_PID:-}" && "${WATCHDOG_PID:-0}" -gt 0 ]]; then
        kill "$WATCHDOG_PID" 2>/dev/null
    fi
    local secs
    secs=$(python -c "print(int(float('$hours')*3600))")
    (
        sleep "$secs"
        echo "[WATCHDOG] ${hours}h elapsed -- force terminating." >&2
        if [[ -n "$HF_REPO" ]]; then
            python "$HOME/push_to_hf.py" "$HF_REPO" --private \
                --expect-tag "d${DEPTH}" >/dev/null 2>&1 || true
        fi
        terminate_pod
    ) &
    WATCHDOG_PID=$!
    log "Watchdog armed: hard terminate in ${hours}h (pid $WATCHDOG_PID)"
}

# -----------------------------------------------------------------------------
# CHANGE 2: ship logs off the pod continuously.
# The 2026-08-02 failure could not be diagnosed because main.log lived only on
# the pod and died with it. Logs are tiny; upload them constantly so the
# evidence always outlives the machine.

start_log_shipper() {
    local logfile="$1"
    (
        while true; do
            sleep 120
            [[ -f "$logfile" ]] || continue
            # Only the tail: enough to diagnose, small enough to push often.
            tail -c 200000 "$logfile" > /tmp/_ship.log 2>/dev/null || continue
            python - "$HF_REPO" /tmp/_ship.log "$NOTES" <<'PY' >/dev/null 2>&1 || true
import os, sys
from huggingface_hub import HfApi
repo, logp, notes = sys.argv[1], sys.argv[2], sys.argv[3]
api = HfApi(token=os.environ.get("HF_TOKEN"))
api.create_repo(repo_id=repo, repo_type="model", private=True, exist_ok=True)
api.upload_file(path_or_fileobj=logp, path_in_repo="logs/run.log",
                repo_id=repo, repo_type="model")
if os.path.exists(notes):
    api.upload_file(path_or_fileobj=notes, path_in_repo="RUN_NOTES.md",
                    repo_id=repo, repo_type="model")
PY
        done
    ) &
    SHIPPER_PID=$!
    log "Log shipper started (pid $SHIPPER_PID) -> $HF_REPO/logs/run.log every 2 min"
}

# -----------------------------------------------------------------------------
# Postmortem fix 4: ship intermediate checkpoints DURING training.
# Polls base_checkpoints/d<DEPTH>/ for a new meta_NNNNNN.json (written AFTER
# model_NNNNNN.pt, so its presence means the model file is complete), waits a
# little for the filesystem to settle, then pushes the base checkpoint with the
# same guarded uploader the exit path uses. ~1 GB per push at d20; network only,
# the GPUs never notice. Uploads land at base_checkpoints/d<DEPTH>/model_<step>.pt
# so nothing here can be mistaken for the finished model -- the step is in the name.

start_ckpt_shipper() {
    local ckpt_dir="$HOME/.cache/nanochat/base_checkpoints/d${DEPTH}"
    (
        local last=""
        while true; do
            sleep 60
            [[ -d "$ckpt_dir" ]] || continue
            local newest
            # `|| true` is load-bearing. This subshell starts after `set -e`, so it
            # inherits errexit + pipefail. On 2026-09-13 it polled in the ~5 s
            # between base_checkpoints/d24/ appearing and meta_*.json being
            # written; `ls` exited 2, pipefail failed the assignment, and the
            # shipper died silently. No intermediate checkpoint was shipped.
            newest=$(ls -1 "$ckpt_dir"/meta_*.json 2>/dev/null | sort | tail -1 || true)
            [[ -n "$newest" && "$newest" != "$last" ]] || continue
            sleep 30   # let torch.save finish flushing before we read the .pt
            if python "$HOME/push_to_hf.py" "$HF_REPO" --private \
                    --expect-tag "d${DEPTH}" --skip-sft >/dev/null 2>&1; then
                last="$newest"
                # Plain echo: this subshell inherits stdout, i.e. the pipe into
                # `tee`. Appending to LOG_FILE directly would race tee's writes.
                echo "[CKPT-SHIP $(date -u +%H:%M:%S)] uploaded $(basename "$newest" .json | sed 's/meta_/step /')"
                note "- Intermediate checkpoint shipped: $(basename "$newest" .json | sed 's/meta_/step /')"
            fi
        done
    ) &
    CKPT_SHIPPER_PID=$!
    log "Checkpoint shipper started (pid $CKPT_SHIPPER_PID) -> $HF_REPO/base_checkpoints/d${DEPTH}/"
}

# -----------------------------------------------------------------------------
# Everything that must happen on the way out, whatever the reason.

FINISHED_CLEANLY=0

on_exit() {
    local code=$?
    set +e
    log "-----------------------------------------------------------"
    if [[ "$FINISHED_CLEANLY" == "1" ]]; then
        log "Run completed. Total elapsed: $(elapsed)"
        note "- Outcome: SUCCESS after $(elapsed)"
    else
        log "!! Exiting with code $code after $(elapsed) -- attempting to salvage."
        note "- Outcome: FAILED (exit $code) after $(elapsed)"
    fi

    # Salvage upload. Runs even on failure: a partial checkpoint is worth more
    # than nothing, and this is the last chance before the disk disappears.
    # Skipped if we never got past preflight -- there is nothing on disk yet,
    # and a doomed upload attempt only delays termination.
    # Stop the log shipper; the final upload below supersedes it.
    if [[ -n "${SHIPPER_PID:-}" && "${SHIPPER_PID:-0}" -gt 0 ]]; then
        kill "$SHIPPER_PID" 2>/dev/null
    fi
    # Stop the checkpoint shipper too, so it cannot race the final upload.
    if [[ -n "${CKPT_SHIPPER_PID:-}" && "${CKPT_SHIPPER_PID:-0}" -gt 0 ]]; then
        kill "$CKPT_SHIPPER_PID" 2>/dev/null
    fi

    if [[ "${REACHED_TRAINING:-0}" != "1" ]]; then
        log "Never started training -- nothing to salvage, skipping upload."
    elif [[ -n "$HF_REPO" ]]; then
        log "Uploading to $HF_REPO (last chance before termination)..."
        # --expect-tag is the guard added after 2026-08-02: rather than silently
        # uploading some other run's checkpoints, fail loudly and say so.
        python "$HOME/push_to_hf.py" "$HF_REPO" --private --expect-tag "d${DEPTH}" 2>&1 | tail -20
        if [[ "${PIPESTATUS[0]}" == "2" ]]; then
            log "!! No d${DEPTH} checkpoint existed -- nothing genuine to upload."
            log "!! (Refused to upload a different run's weights. This is correct.)"
            note "- Upload refused: no d${DEPTH} checkpoint was ever saved"
        fi
        # Always ship the full log, even when there are no weights: the log is
        # the diagnosis, and last time it died with the pod.
        for f in "$LOG_FILE" "$HOME/pretrain.log"; do
            [[ -f "$f" ]] || continue
            python - "$HF_REPO" "$f" <<'PY' >/dev/null 2>&1 || true
import os, sys
from huggingface_hub import HfApi
repo, path = sys.argv[1], sys.argv[2]
api = HfApi(token=os.environ.get("HF_TOKEN"))
api.create_repo(repo_id=repo, repo_type="model", private=True, exist_ok=True)
api.upload_file(path_or_fileobj=path, path_in_repo=f"logs/{os.path.basename(path)}",
                repo_id=repo, repo_type="model")
PY
        done
        log "Logs shipped to $HF_REPO/logs/"
        if [[ -f "$NOTES" ]]; then
            python - "$HF_REPO" "$NOTES" <<'PY' 2>/dev/null || true
import sys
from huggingface_hub import HfApi
repo, notes = sys.argv[1], sys.argv[2]
HfApi().upload_file(path_or_fileobj=notes, path_in_repo="RUN_NOTES.md",
                    repo_id=repo, repo_type="model")
print("uploaded RUN_NOTES.md")
PY
        fi
    else
        log "!! HF_REPO unset -- nothing uploaded. Weights will be LOST."
    fi

    # NB: must guard this. `kill 0` signals the whole process group -- i.e. this
    # script kills itself before it can terminate the pod, which is the single
    # worst outcome here. Only fire when the watchdog was actually armed.
    if [[ -n "${WATCHDOG_PID:-}" && "${WATCHDOG_PID:-0}" -gt 0 ]]; then
        kill "$WATCHDOG_PID" 2>/dev/null
    fi
    terminate_pod
}
trap on_exit EXIT

# -----------------------------------------------------------------------------
# Preflight. All of this is cheap and happens BEFORE any expensive work, so a
# missing token costs you 5 seconds instead of 2 hours of training you cannot save.

log "=== PREFLIGHT ==="

fatal() { log "FATAL: $*"; exit 1; }

[[ -n "${HF_TOKEN:-}" ]] || fatal "HF_TOKEN is not set. Nothing could be saved. Refusing to start."
[[ -n "$HF_REPO" ]]      || fatal "HF_REPO is not set (e.g. joeflynn99/nanochat-d24). Refusing to start."
[[ -f "$HOME/push_to_hf.py" ]] || fatal "push_to_hf.py not found in \$HOME. Copy it up first."

command -v nvidia-smi >/dev/null || fatal "no nvidia-smi -- is this actually a GPU pod?"
GPU_COUNT=$(nvidia-smi --query-gpu=name --format=csv,noheader | wc -l)
log "GPUs detected: $GPU_COUNT"
[[ "$GPU_COUNT" -ge 1 ]] || fatal "no GPUs visible"
if [[ "$GPU_COUNT" -lt "$NPROC" ]]; then
    log "NOTE: only $GPU_COUNT GPUs, reducing NPROC from $NPROC"
    NPROC="$GPU_COUNT"
fi

DISK_FREE_GB=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc '0-9')
log "Disk free: ${DISK_FREE_GB}G"
[[ "$DISK_FREE_GB" -ge 60 ]] || fatal "only ${DISK_FREE_GB}G free; need ~60G+ (17G dataset + checkpoints)"

if [[ -z "${RUNPOD_POD_ID:-}" && "$NO_TERMINATE" != "1" ]]; then
    log "!! WARNING: RUNPOD_POD_ID unset -- self-termination will NOT work."
    log "!! You will have to kill this pod by hand. Continuing in 10s..."
    sleep 10
fi

# The token check below needs huggingface_hub, but the venv is not built until
# SETUP -- so install it into the system python first. Ordering matters: this
# check must happen BEFORE training, otherwise a bad token is discovered two
# hours and $48 later, with no way to save the result.
python -m pip install -q huggingface_hub 2>&1 | tail -2

# Verify the token can actually write, now, while it is free to find out.
python - <<'PY' || fatal "HF token cannot write. Fix it before training."
import os, sys
from huggingface_hub import HfApi
api = HfApi(token=os.environ["HF_TOKEN"])
try:
    who = api.whoami()["name"]
except Exception as e:
    print(f"token rejected: {e}"); sys.exit(1)
print(f"HF token OK, user={who}")
PY

log "Preflight passed."
REACHED_TRAINING=1   # from here on there may be something on disk worth saving

: > "$NOTES"
note "# nanochat run notes"
note ""
note "- Started (UTC): $(date -u +'%Y-%m-%d %H:%M:%S')"
note "- Depth: $DEPTH"
note "- GPUs: $GPU_COUNT"
note "- Pod: ${RUNPOD_POD_ID:-unknown}"
note ""

arm_watchdog
start_log_shipper "$LOG_FILE"

# -----------------------------------------------------------------------------
# From here on, any failure trips the EXIT trap: salvage-upload, then terminate.
set -e

log "=== SETUP ==="
if [[ ! -d "$WORKDIR" ]]; then
    git clone https://github.com/karpathy/nanochat.git "$WORKDIR"
fi
cd "$WORKDIR"
git checkout -q "$NANOCHAT_COMMIT" || fatal "could not check out pinned nanochat commit $NANOCHAT_COMMIT"
log "nanochat pinned at $(git rev-parse --short HEAD)"
note "- nanochat commit: $(git rev-parse --short HEAD)"

command -v uv >/dev/null || {
    curl -LsSf https://astral.sh/uv/install.sh | sh
    # shellcheck disable=SC1091
    source "$HOME/.local/bin/env"
}
# --frozen is the fix for attempt #2 (2026-09-13). Plain `uv sync` re-resolved
# the lockfile and pulled kernels 0.16.1, whose new publisher-trust check
# 404s on a user-owned kernel repo and refuses to load Flash Attention 3.
# nanochat swallowed that error and trained on the SDPA fallback at ~0.56M
# tok/s. The commit's own uv.lock pins kernels 0.11.7, which has no such
# check; --frozen installs the lock exactly as Karpathy ran it.
uv sync --extra gpu --frozen
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q huggingface_hub

# Check FA3 HERE, before the 17 GB download and tokenizer training that
# attempt #2 paid for before the warning scrolled past. Let nanochat do the
# loading first, exactly as base_train will; only if it reports failure do we
# call the loader directly to print the exception nanochat swallows.
log "=== FLASH ATTENTION 3 CHECK ==="
python - <<'PY' || fatal "Flash Attention 3 did not load. Do NOT train on the SDPA fallback. See scripts/fa3_check.sh"
import os, sys, traceback
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
import kernels
from nanochat.flash_attention import HAS_FA3, USE_FA3
print(f"kernels={kernels.__version__} HAS_FA3={HAS_FA3} USE_FA3={USE_FA3}")
if USE_FA3:
    sys.exit(0)
try:
    from kernels import get_kernel
    get_kernel("varunneal/flash-attention-3").flash_attn_interface
    print("kernel loads directly but nanochat rejected it (dtype? see _resolve_use_fa3)")
except Exception:
    traceback.print_exc()
sys.exit(1)
PY
note "- Flash Attention 3: loaded (kernels $(python -c 'import kernels;print(kernels.__version__)'))"

# The dataset shard count scales with model size. 170 shards (~17GB) is what
# the speedrun uses for depth 24; a depth 12 rehearsal needs far less.
if [[ "$DEPTH" -le 12 ]]; then SHARDS=16; else SHARDS=170; fi

log "=== DATA (${SHARDS} shards) ==="
python -m nanochat.dataset -n 8            # first slice, enough to train the tokenizer
python -m nanochat.dataset -n "$SHARDS" &  # rest downloads while the tokenizer trains
DL_PID=$!

log "=== TOKENIZER ==="
python -m scripts.tok_train
python -m scripts.tok_eval
note "- Tokenizer trained (vocab 32768)"

log "Waiting for dataset download..."
wait "$DL_PID"
note "- Dataset ready: ${SHARDS} shards"

log "=== PRETRAIN (depth=$DEPTH) ==="
T0=$(date +%s)

# CHANGE 3: save intermediate checkpoints. Default is -1 (only at the end), so
# the 2026-08-02 run was killed with NOTHING saved despite ~3h of training.
# Roughly 4 saves over the run: enough to salvage, few enough not to cost time.
#
# Step count mirrors scripts/base_train.py at the pinned commit:
#   scaling params = 12*depth*dim^2 (transformer matrices) + V*dim (lm_head)
#   tokens         = ratio * scaling params
#   batch size     = 2^round(log2(2^19 * (tokens/tokens_d12)^0.383))   <- auto-scaled!
#   steps          = tokens // batch size
# The previous version assumed a fixed 524,288 batch, which is only true at
# depth 12; at depth 20 the batch is 1,048,576 so it predicted 2x too many
# steps and would have saved only twice.
TOTAL_STEPS=$(python -c "
import math
def params(d, ar=64, hd=128, V=32768):
    dim=((d*ar+hd-1)//hd)*hd
    return 12*d*dim*dim + V*dim
ratio=8
toks=ratio*params($DEPTH); toks12=ratio*params(12)
B=2**round(math.log2(2**19*(toks/toks12)**0.383))
print(toks//B)
")
SAVE_EVERY=$(( TOTAL_STEPS / 4 ))
[[ "$SAVE_EVERY" -lt 100 ]] && SAVE_EVERY=100
log "Expected ~$TOTAL_STEPS steps; saving a checkpoint every $SAVE_EVERY steps"
note "- Expected steps: $TOTAL_STEPS (save every $SAVE_EVERY)"

PRETRAIN_LOG="$HOME/pretrain.log"
torchrun --standalone --nproc_per_node="$NPROC" -m scripts.base_train -- \
    --depth="$DEPTH" --target-param-data-ratio=8 --device-batch-size=16 --fp8 \
    --save-every="$SAVE_EVERY" --run="$WANDB_RUN" > "$PRETRAIN_LOG" 2>&1 &
TRAIN_PID=$!
tail -f "$PRETRAIN_LOG" --pid="$TRAIN_PID" 2>/dev/null | grep --line-buffered -E 'step 0*(1|50|[0-9]*00)/|CORE|Error|Traceback|WARNING|Flash Attention|Calculated number of iterations|batch size' &
TAIL_PID=$!
[[ "$SHIP_CKPT" == "1" ]] && start_ckpt_shipper

# ---------------------------------------------------------------------------
# CHANGE 4: THE MEASURE-FIRST GATE.
# The previous run died because MAX_HOURS was set from an estimate that was
# never checked against reality. base_train prints a live "eta: N.Nm" -- so
# wait for a stable reading, work out what the run will ACTUALLY cost, and
# either continue with a correctly-sized watchdog or abort while it is cheap.

log "Waiting for a stable ETA reading before committing to this run..."
GATE_ETA=""
for i in $(seq 1 120); do
    if ! kill -0 "$TRAIN_PID" 2>/dev/null; then
        log "Training process exited during the gate window."
        break
    fi
    # Belt and braces: the preflight above already proved FA3 loads, but if
    # base_train's own process still fell back, stop before paying for it.
    if grep -q "Flash Attention 3 not available" "$PRETRAIN_LOG" 2>/dev/null; then
        log "!! GATE FAILED: base_train is running WITHOUT Flash Attention 3. Aborting."
        note "- **ABORTED at gate**: SDPA fallback detected in pretrain log"
        kill "$TRAIN_PID" 2>/dev/null || true
        kill "$TAIL_PID" 2>/dev/null || true
        exit 3
    fi
    step=$(grep -oE '^step [0-9]+' "$PRETRAIN_LOG" 2>/dev/null | tail -1 | grep -oE '[0-9]+' || true)
    eta=$(grep -oE 'eta: [0-9.]+m' "$PRETRAIN_LOG" 2>/dev/null | tail -1 | grep -oE '[0-9.]+' || true)
    # NB: base_train zero-pads step numbers ("00090"). Bash reads a leading zero
    # as OCTAL -- "00090" is a hard error and "00050" silently becomes 32 -- so
    # the gate would never fire and we would fall back to a guessed watchdog,
    # i.e. exactly the 2026-08-02 failure. 10# forces base 10.
    step_dec=$(( 10#${step:-0} ))
    if [[ -n "$eta" && "$step_dec" -ge "$GATE_MIN_STEP" ]]; then
        GATE_ETA="$eta"
        break
    fi
    sleep 10
done

if [[ -n "$GATE_ETA" ]]; then
    # Project the FULL remaining pipeline, not just pretraining.
    read -r PROJ_H PROJ_COST ETA_ADJ <<EOF
$(python -c "
eta_min = float('$GATE_ETA') * float('$ETA_FUDGE')   # evals are not in the printed ETA
elapsed_h = ($(date +%s) - $START_EPOCH)/3600.0
post_h = float('$POST_H')
rate   = float('$RATE_USD_HR')
proj_h = elapsed_h + eta_min/60.0 + post_h
print(f'{proj_h:.2f} {proj_h*rate:.2f} {eta_min:.1f}')
")
EOF
    log "-----------------------------------------------------------"
    log "  GATE: measured ETA for pretraining = ${GATE_ETA} min (x${ETA_FUDGE} for evals = ${ETA_ADJ} min)"
    log "  GATE: elapsed so far               = $(elapsed)"
    log "  GATE: allowance after pretraining  = ${POST_H} h"
    log "  GATE: projected TOTAL runtime      = ${PROJ_H} h"
    log "  GATE: projected TOTAL cost         = \$${PROJ_COST} at \$${RATE_USD_HR}/h"
    log "  GATE: your ceiling                 = \$${MAX_COST_USD}"
    log "-----------------------------------------------------------"
    note "- Gate: measured ETA ${GATE_ETA} min => projected \$${PROJ_COST} (ceiling \$${MAX_COST_USD})"

    if python -c "import sys; sys.exit(0 if float('$PROJ_COST') > float('$MAX_COST_USD') else 1)"; then
        log "!! GATE FAILED: \$${PROJ_COST} exceeds the \$${MAX_COST_USD} ceiling. Aborting now."
        note "- **ABORTED at gate** to avoid overspending"
        kill "$TRAIN_PID" 2>/dev/null || true
        kill "$TAIL_PID" 2>/dev/null || true
        exit 3
    fi

    log "GATE PASSED. Re-arming watchdog from the MEASURED time, not a guess."
    # 25% margin + 15 min, but NEVER beyond MAX_HOURS: the re-arm may tighten
    # the human-set hard cap, it must not loosen it. MAX_HOURS is what the
    # RunPod balance was sized for.
    NEW_H=$(python -c "print(round(min(float('$PROJ_H')*1.25 + 0.25, float('$MAX_HOURS')), 2))")
    arm_watchdog "$NEW_H"
    note "- Watchdog re-armed to ${NEW_H} h (ceiling \$$(python -c "print(round(float('$NEW_H')*float('$RATE_USD_HR')))") worst case)"
else
    if [[ "$GATE_OPTIONAL" == "1" ]]; then
        log "!! Could not read an ETA. GATE_OPTIONAL=1 so continuing on the ${MAX_HOURS}h default watchdog."
    else
        log "!! GATE FAILED: no ETA readable after the wait window. Refusing to run on a guess."
        log "!! (Set GATE_OPTIONAL=1 to override -- attended runs only.)"
        note "- **ABORTED at gate**: no ETA readable"
        kill "$TRAIN_PID" 2>/dev/null || true
        kill "$TAIL_PID" 2>/dev/null || true
        exit 3
    fi
fi

# NB: `set -e` is active. Written as `wait ...; TRAIN_RC=$?` the shell would
# exit the instant wait returned non-zero, so TRAIN_RC would never be assigned
# and the real failure code would be lost. `|| TRAIN_RC=$?` captures it instead.
TRAIN_RC=0
wait "$TRAIN_PID" || TRAIN_RC=$?
kill "$TAIL_PID" 2>/dev/null || true
if [[ "$TRAIN_RC" -ne 0 ]]; then
    log "!! Pretraining exited with code $TRAIN_RC"
    tail -30 "$PRETRAIN_LOG"
    exit "$TRAIN_RC"
fi
cat "$PRETRAIN_LOG" >> "$HOME/main_full.log" 2>/dev/null || true
note "- Pretrain done in $(( ($(date +%s)-T0)/60 )) min"

log "=== BASE EVAL (CORE metric) ==="
torchrun --standalone --nproc_per_node="$NPROC" -m scripts.base_eval -- --device-batch-size=16

CORE=$(grep -h "^CORE" "$HOME"/.cache/nanochat/base_eval/*.csv 2>/dev/null | tail -1 | awk -F, '{print $3}' | tr -d ' ')
if [[ -n "$CORE" ]]; then
    log "CORE metric: $CORE   (GPT-2 baseline = 0.256525)"
    note "- **CORE: $CORE** (GPT-2 = 0.256525)"
fi

if [[ "$SKIP_SFT" != "1" ]]; then
    log "=== SFT (teaching it to converse) ==="
    torchrun --standalone --nproc_per_node="$NPROC" -m scripts.chat_sft -- --run="$WANDB_RUN"
    torchrun --standalone --nproc_per_node="$NPROC" -m scripts.chat_eval -- -i sft
    note "- SFT complete"

    # Capture the model talking, on the hardware that trained it. This is the
    # only chance: the pod is about to be destroyed, and local CPU inference on
    # Windows is unreliable. Cheap insurance, ~30 seconds.
    log "=== SAMPLE CONVERSATIONS ==="
    SAMPLES="$HOME/samples.md"
    echo "# Sample conversations (depth=$DEPTH, generated on the training node)" > "$SAMPLES"
    echo "" >> "$SAMPLES"
    while IFS= read -r prompt; do
        [[ -z "$prompt" ]] && continue
        log "  prompt: $prompt"
        echo "### $prompt" >> "$SAMPLES"
        echo '```' >> "$SAMPLES"
        timeout 180 python -m scripts.chat_cli -p "$prompt" >> "$SAMPLES" 2>&1 || echo "(generation failed)" >> "$SAMPLES"
        echo '```' >> "$SAMPLES"
        echo "" >> "$SAMPLES"
    done <<'PROMPTS'
Why is the sky blue?
What is 2 + 2?
Write a short poem about the sea.
Who was Shakespeare?
What is the capital of France?
Explain what a language model is, simply.
PROMPTS

    # NB: this runs BEFORE push_to_hf.py (which happens in the exit trap), so
    # the repo may not exist yet -- upload_file does not create it, and the
    # first rehearsal lost samples.md to exactly that. create_repo first.
    python - "$HF_REPO" "$SAMPLES" <<'PY' || true
import os, sys
from huggingface_hub import HfApi
repo, path = sys.argv[1], sys.argv[2]
api = HfApi(token=os.environ.get("HF_TOKEN"))
api.create_repo(repo_id=repo, repo_type="model", private=True, exist_ok=True)
api.upload_file(path_or_fileobj=path, path_in_repo="samples.md",
                repo_id=repo, repo_type="model")
print("uploaded samples.md")
PY
    note "- Sample conversations captured"
fi

log "=== DONE (elapsed $(elapsed)) ==="
FINISHED_CLEANLY=1
# EXIT trap now uploads everything and terminates the pod.
