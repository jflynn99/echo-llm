#!/usr/bin/env bash
# assistant_pod.sh -- the pod driver for Echo's fine-tune. One GPU (1x H100).
#
# A small sibling of autopilot.sh. The parts that were paid for on run day are
# copied from it unchanged in behaviour: source /etc/rp_environment, force
# HF_HUB_ENABLE_HF_TRANSFER=0, preflight before any spend, `uv sync --extra gpu
# --frozen`, the Flash Attention 3 check, a watchdog, a log shipper, and an EXIT
# trap that uploads and then terminates the pod.
#
# Two modes:
#   MODE=gen   teacher up -> prompts -> "before" answers -> drafts -> critiques and
#              revisions -> voice rewrites -> assemble -> upload to the DATASET repo
#   MODE=sft   download that data -> stage-2 SFT -> evals -> "after" answers ->
#              upload the new checkpoint to the MODEL repo
#
# Before running, copy the project to the pod as $HOME/my-llm with:
#   scripts/  constitution/  results/gallery-before/prompts.jsonl
#   corpus/personal_sft_v2.jsonl   (MODE=gen only; it is Joe's writing, private)
# and push_to_hf.py into $HOME (the trap needs it even if the project copy is broken).
#
# Launch (never in the foreground):
#   tmux new -d -s echo 'MODE=gen HF_TOKEN=... bash ~/my-llm/scripts/assistant_pod.sh 2>&1 | tee ~/main.log'
#
# Laptop syntax and flow check (runs nothing on a GPU, uploads nothing, terminates nothing):
#   bash -n scripts/assistant_pod.sh
#   MODE=sft DRY=1 bash scripts/assistant_pod.sh
#   MODE=gen DRY=1 bash scripts/assistant_pod.sh

set -u -o pipefail

MODE="${MODE:-}"
DRY="${DRY:-0}"
NO_TERMINATE="${NO_TERMINATE:-0}"
[[ "$DRY" == "1" ]] && NO_TERMINATE=1
[[ "$DRY" == "1" ]] && NOTES_OVERRIDE="${TMPDIR:-/tmp}/echo_dry_run_notes.md"   # a dry run writes nothing into $HOME

SRC_REPO="${SRC_REPO:-joeflynn99/nanochat-d24}"             # the untouched model. Read only.
SRC_TAG="${SRC_TAG:-d24}"
OUT_TAG="${OUT_TAG:-d24-joe}"
HF_REPO="${HF_REPO:-joeflynn99/nanochat-d24-joe}"           # new model repo (private)
HF_DATA_REPO="${HF_DATA_REPO:-joeflynn99/nanochat-d24-joe-data}"  # dataset repo (private)

TEACHER_MODEL="${TEACHER_MODEL:-Qwen/Qwen3-8B}"            # re-check the licence on its card on the day
TEACHER_PORT="${TEACHER_PORT:-8000}"
TEACHER_GPU_FRAC="${TEACHER_GPU_FRAC:-0.80}"               # leaves ~16 GB of an H100 for Echo
TEACHER_MAX_LEN="${TEACHER_MAX_LEN:-12288}"
WORKERS="${WORKERS:-16}"
GEN_LIMIT="${GEN_LIMIT:-0}"                                # >0 = small-slice rehearsal
# About 1,200 prompts in all (Joe, 2026-11-16). The first plan was 2000 + 23 x 100 = 4,300,
# but Echo drafts at only 19 to 30 prompts a minute on an H100 (rehearsal 4).
GEN_SMOLTALK="${GEN_SMOLTALK:-510}"                        # SmolTalk prompts to sample
GEN_PER_SPEC="${GEN_PER_SPEC:-30}"                         # teacher-written prompts per spec line (23 lines -> 690)
GEN_MAX_DRAFT_MIN="${GEN_MAX_DRAFT_MIN:-75}"               # drafts gate: 1,150 left at 19/min is ~60 min, so 45 would trip
SKIP_BEFORE="${SKIP_BEFORE:-0}"                            # 1 = keep the "before" answers already in the dataset repo
DATA_SUBDIR="${DATA_SUBDIR:-generated}"                    # a rehearsal uses its own, so it cannot mix with real data
GEN_FROM_VOICE="${GEN_FROM_VOICE:-0}"                     # 1 = reuse generated/revisions.jsonl and redo only voice + assemble (v4)

# SFT mix (full voice, ASSISTANT_PLAN v2.1) and hyperparameters. Starting values.
VOICE_EPOCHS="${VOICE_EPOCHS:-2}"
NEUTRAL_EPOCHS="${NEUTRAL_EPOCHS:-1}"
NEUTRAL_ROWS="${NEUTRAL_ROWS:-500}"                        # full voice: mostly voiced rows, a few neutral
VOICE_FILE="${VOICE_FILE:-voice_sft.jsonl}"                # v3: voice_sft_v3.jsonl (scripts/filter_asides.py)
NEUTRAL_FILE="${NEUTRAL_FILE:-constitution_sft.jsonl}"     # v3: constitution_sft_v3.jsonl
VOICE_VAL_FILE="${VOICE_FILE%.jsonl}_val.jsonl"
NEUTRAL_VAL_FILE="${NEUTRAL_FILE%.jsonl}_val.jsonl"
CORPUS_EPOCHS="${CORPUS_EPOCHS:-2}"
SMOLTALK_ROWS="${SMOLTALK_ROWS:-10000}"
MMLU_ROWS="${MMLU_ROWS:-3000}"
GSM8K_ROWS="${GSM8K_ROWS:-1000}"
INIT_LR_FRAC="${INIT_LR_FRAC:-0.2}"
DEVICE_BATCH="${DEVICE_BATCH:-16}"                         # 32 ran out of memory on an 80 GB H100 (rehearsal 4, 2026-11-15); run day used 16
TOTAL_BATCH="${TOTAL_BATCH:-65536}"                        # 32 x 2048. The inherited 524288 would be ~12 steps
EVAL_EVERY="${EVAL_EVERY:-20}"
CHATCORE_EVERY="${CHATCORE_EVERY:-40}"

NANOCHAT_COMMIT="${NANOCHAT_COMMIT:-92d63d4e8bb4df75c3b71618f31ddde2378b2bcd}"
PROJECT="${PROJECT:-$HOME/my-llm}"
WORKDIR="$PROJECT/nanochat"                                # echo_common.py expects the clone here
DATA="$PROJECT/corpus/$DATA_SUBDIR"
RESULTS="$PROJECT/results"
NOTES="${NOTES_OVERRIDE:-$HOME/RUN_NOTES.md}"
LOG_FILE="${LOG_FILE:-$HOME/main.log}"
STAGE_LOG="$HOME/stages.log"                               # what the log scan reads
START_EPOCH=$(date +%s)

case "$MODE" in
    gen) MAX_HOURS="${MAX_HOURS:-2.5}"; MIN_DISK_GB=60 ;;
    sft) MAX_HOURS="${MAX_HOURS:-1.5}"; MIN_DISK_GB=40 ;;
    *) echo "Set MODE=gen or MODE=sft"; exit 2 ;;
esac

# RunPod defines RUNPOD_POD_ID in /etc/rp_environment, which non-interactive
# shells do not read. Without it self-termination silently does nothing.
if [[ -z "${RUNPOD_POD_ID:-}" && -f /etc/rp_environment ]]; then
    # shellcheck disable=SC1091
    source /etc/rp_environment
fi
# Attempt #3 died because the pod set this to 1 and the frozen venv has no hf_transfer.
export HF_HUB_ENABLE_HF_TRANSFER=0
export PYTHONIOENCODING=utf-8

log() { echo "[$(date -u +%H:%M:%S)] $*"; }
note() { echo "$*" >> "$NOTES"; }
fatal() { log "FATAL: $*"; exit 1; }
elapsed() {
    local s=$(( $(date +%s) - START_EPOCH ))
    printf '%dh%02dm' $((s/3600)) $(((s%3600)/60))
}

# run CMD...  -- the only way this script executes anything that costs GPU time,
# network, or money. With DRY=1 it prints the command instead.
run() {
    if [[ "$DRY" == "1" ]]; then
        echo "DRY: $*"
        return 0
    fi
    "$@"
}

# stage NAME CMD... -- run a pipeline stage with its output in the scanned log.
stage() {
    local name="$1"; shift
    log "=== $name ==="
    if [[ "$DRY" == "1" ]]; then
        echo "DRY: $*"
        return 0
    fi
    echo "##### $name" >> "$STAGE_LOG"
    "$@" 2>&1 | tee -a "$STAGE_LOG"
    local rc="${PIPESTATUS[0]}"
    [[ "$rc" == "0" ]] || fatal "$name failed (exit $rc)"
    note "- $name: done at $(elapsed)"
}

# -----------------------------------------------------------------------------
# Termination, watchdog, log shipper (same behaviour as autopilot.sh)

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

arm_watchdog() {
    local hours="$MAX_HOURS"
    [[ "$DRY" == "1" ]] && { echo "DRY: watchdog would fire after ${hours}h"; return 0; }
    local secs
    secs=$(python -c "print(int(float('$hours')*3600))")
    (
        sleep "$secs"
        echo "[WATCHDOG] ${hours}h elapsed -- uploading what exists, then force terminating." >&2
        upload_results >/dev/null 2>&1 || true
        terminate_pod
    ) >> "$HOME/background.log" 2>&1 &
    WATCHDOG_PID=$!
    log "Watchdog armed: hard terminate in ${hours}h (pid $WATCHDOG_PID)"
}

start_log_shipper() {
    [[ "$DRY" == "1" ]] && { echo "DRY: log shipper would push $LOG_FILE to $HF_REPO/logs/ every 2 min"; return 0; }
    (
        while true; do
            sleep 120
            [[ -f "$LOG_FILE" ]] || continue
            tail -c 200000 "$LOG_FILE" > /tmp/_ship.log 2>/dev/null || continue
            python - "$HF_REPO" /tmp/_ship.log "$NOTES" "$MODE" <<'PY' >/dev/null 2>&1 || true
import os, sys
from huggingface_hub import HfApi
repo, logp, notes, mode = sys.argv[1:5]
api = HfApi(token=os.environ.get("HF_TOKEN"))
api.create_repo(repo_id=repo, repo_type="model", private=True, exist_ok=True)
api.upload_file(path_or_fileobj=logp, path_in_repo=f"logs/{mode}-run.log", repo_id=repo, repo_type="model")
if os.path.exists(notes):
    api.upload_file(path_or_fileobj=notes, path_in_repo=f"logs/{mode}-RUN_NOTES.md", repo_id=repo, repo_type="model")
PY
        done
    ) >> "$HOME/background.log" 2>&1 &
    SHIPPER_PID=$!
    log "Log shipper started (pid $SHIPPER_PID) -> $HF_REPO/logs/ every 2 min"
}

# -----------------------------------------------------------------------------
# Uploads. Idempotent, so the watchdog and the EXIT trap can both call it.

upload_results() {
    if [[ "$DRY" == "1" ]]; then
        if [[ "$MODE" == "gen" ]]; then
            echo "DRY: upload_folder $DATA -> dataset $HF_DATA_REPO (private)"
            echo "DRY: upload_folder $RESULTS/assistant-before -> dataset $HF_DATA_REPO/results/assistant-before"
        else
            echo "DRY: python $HOME/push_to_hf.py $HF_REPO --private --expect-tag $OUT_TAG --skip-base"
            echo "DRY: upload_folder $RESULTS/assistant-after-$OUT_TAG -> model $HF_REPO/results/"
        fi
        echo "DRY: upload logs ($LOG_FILE, $STAGE_LOG, $NOTES) -> model $HF_REPO/logs/"
        return 0
    fi
    if [[ "$MODE" == "sft" ]]; then
        # --expect-tag refuses to upload some other run's weights (the 2026-08-02 guard).
        python "$HOME/push_to_hf.py" "$HF_REPO" --private --expect-tag "$OUT_TAG" --skip-base 2>&1 | tail -20
        if [[ "${PIPESTATUS[0]}" == "2" ]]; then
            log "!! No $OUT_TAG checkpoint exists -- nothing genuine to upload. (Correct to refuse.)"
            note "- Upload refused: no $OUT_TAG checkpoint was ever saved"
        fi
    fi
    python - "$MODE" "$HF_REPO" "$HF_DATA_REPO" "$DATA" "$RESULTS" "$OUT_TAG" "$DATA_SUBDIR" "$LOG_FILE" "$STAGE_LOG" "$NOTES" "$HOME/vllm.log" <<'PY' 2>&1 | tail -20
import os, sys
from huggingface_hub import HfApi
mode, repo, data_repo, data, results, out_tag, data_subdir = sys.argv[1:8]
logs = sys.argv[8:]
api = HfApi(token=os.environ.get("HF_TOKEN"))
api.create_repo(repo_id=repo, repo_type="model", private=True, exist_ok=True)
api.create_repo(repo_id=data_repo, repo_type="dataset", private=True, exist_ok=True)
assert api.repo_info(repo, repo_type="model").private, f"{repo} is not private"
assert api.repo_info(data_repo, repo_type="dataset").private, f"{data_repo} is not private; refusing to upload Joe's writing"
if mode == "gen":
    if os.path.isdir(data):
        api.upload_folder(folder_path=data, repo_id=data_repo, repo_type="dataset", path_in_repo=data_subdir)
        print(f"uploaded {data} -> {data_repo}/{data_subdir}")
    before = os.path.join(results, "assistant-before")
    if os.path.isdir(before):
        api.upload_folder(folder_path=before, repo_id=data_repo, repo_type="dataset", path_in_repo="results/assistant-before")
        print(f"uploaded {before} -> {data_repo}/results/assistant-before")
else:
    after = os.path.join(results, f"assistant-after-{out_tag}")
    if os.path.isdir(after):
        api.upload_folder(folder_path=after, repo_id=repo, repo_type="model", path_in_repo=f"results/assistant-after-{out_tag}")
        print(f"uploaded {after} -> {repo}/results/")
for path in logs:
    if os.path.isfile(path):
        api.upload_file(path_or_fileobj=path, path_in_repo=f"logs/{mode}-{os.path.basename(path)}", repo_id=repo, repo_type="model")
print("logs uploaded")
PY
}

FINISHED_CLEANLY=0
REACHED_WORK=0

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
    [[ -n "${SHIPPER_PID:-}" ]] && { pkill -P "$SHIPPER_PID" 2>/dev/null; kill "$SHIPPER_PID" 2>/dev/null; }
    [[ -n "${VLLM_PID:-}" ]] && { pkill -P "$VLLM_PID" 2>/dev/null; kill "$VLLM_PID" 2>/dev/null; pkill -f 'vllm serve' 2>/dev/null; }
    if [[ "$REACHED_WORK" != "1" ]]; then
        log "Never got past preflight -- nothing to salvage, skipping upload."
    else
        log "Uploading (last chance before termination)..."
        upload_results
    fi
    # Guarded: only kill a watchdog that was actually armed.
    [[ -n "${WATCHDOG_PID:-}" ]] && { pkill -P "$WATCHDOG_PID" 2>/dev/null; kill "$WATCHDOG_PID" 2>/dev/null; }
    terminate_pod
}
trap on_exit EXIT

# -----------------------------------------------------------------------------
# Log scan. Check for what must be ABSENT, not only what must be present.

scan_log() {
    [[ "$DRY" == "1" ]] && { echo "DRY: scan $STAGE_LOG for WARNING|not available|fallback|Traceback"; return 0; }
    local bad
    bad=$(grep -nE 'WARNING|not available|fallback|Traceback' "$STAGE_LOG" \
          | grep -v 'optimizer checkpoint not found' || true)
    if [[ -n "$bad" ]]; then
        log "!! LOG SCAN FAILED. These lines should not exist:"
        echo "$bad" | head -40
        note "- Log scan: FAILED ($(echo "$bad" | wc -l) lines)"
        return 1
    fi
    log "Log scan clean: no WARNING, 'not available', fallback, or Traceback."
    note "- Log scan: clean"
}

# -----------------------------------------------------------------------------
log "=== PREFLIGHT (MODE=$MODE, DRY=$DRY) ==="

for f in scripts/assistant_sft.py scripts/gen_constitution_data.py scripts/save_generations.py \
         scripts/echo_common.py scripts/jsonl_task.py scripts/prompts/system.txt \
         constitution/CONSTITUTION.md constitution/STYLE_GUIDE.md constitution/test_prompts.jsonl \
         results/gallery-before/prompts.jsonl; do
    [[ -f "$PROJECT/$f" ]] || fatal "$PROJECT/$f is missing. Copy the project up first."
done
grep -q 'Status: FINAL' "$PROJECT/constitution/CONSTITUTION.md" || fatal "the constitution is not marked FINAL"
if [[ "$MODE" == "gen" ]]; then
    [[ -f "$PROJECT/corpus/personal_sft_v2.jsonl" ]] || fatal "corpus/personal_sft_v2.jsonl is missing (run scrub_corpus.py, copy it up)"
fi

if [[ "$DRY" != "1" ]]; then
    [[ -n "${HF_TOKEN:-}" ]] || fatal "HF_TOKEN is not set. Nothing could be saved. Refusing to start."
    [[ -f "$HOME/push_to_hf.py" ]] || fatal "push_to_hf.py not found in \$HOME. Copy it up first."
    command -v nvidia-smi >/dev/null || fatal "no nvidia-smi -- is this actually a GPU pod?"
    GPU_COUNT=$(nvidia-smi --query-gpu=name --format=csv,noheader | wc -l)
    log "GPUs detected: $GPU_COUNT ($(nvidia-smi --query-gpu=name --format=csv,noheader | head -1))"
    [[ "$GPU_COUNT" -ge 1 ]] || fatal "no GPUs visible"
    DISK_FREE_GB=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc '0-9')
    log "Disk free: ${DISK_FREE_GB}G"
    [[ "$DISK_FREE_GB" -ge "$MIN_DISK_GB" ]] || fatal "only ${DISK_FREE_GB}G free; need ${MIN_DISK_GB}G+"
    if [[ -z "${RUNPOD_POD_ID:-}" && "$NO_TERMINATE" != "1" ]]; then
        log "!! RUNPOD_POD_ID unset -- self-termination will NOT work. Kill this pod by hand. Continuing in 10s..."
        sleep 10
    fi
    python -m pip install -q huggingface_hub 2>&1 | tail -2
    python - "$HF_REPO" "$HF_DATA_REPO" "$SRC_REPO" "$OUT_TAG" "$SRC_TAG" <<'PY' || fatal "Hugging Face preflight failed. Fix it before spending anything."
import os, sys
from huggingface_hub import HfApi
repo, data_repo, src_repo, out_tag, src_tag = sys.argv[1:6]
api = HfApi(token=os.environ["HF_TOKEN"])
print(f"HF token OK, user={api.whoami()['name']}")
assert repo != src_repo and out_tag != src_tag, "output repo/tag must differ from the source: never overwrite nanochat-d24"
api.create_repo(repo_id=repo, repo_type="model", private=True, exist_ok=True)
api.create_repo(repo_id=data_repo, repo_type="dataset", private=True, exist_ok=True)
assert api.repo_info(repo, repo_type="model").private, f"{repo} is not private"
assert api.repo_info(data_repo, repo_type="dataset").private, f"{data_repo} is not private"
files = api.list_repo_files(src_repo, repo_type="model")
need = [f"chatsft_checkpoints/{src_tag}/", "tokenizer/tokenizer.pkl", "tokenizer/token_bytes.pt"]
for n in need:
    assert any(f.startswith(n) for f in files), f"{src_repo} has no {n}"
print(f"source {src_repo} has the {src_tag} chat checkpoint and tokenizer; output repos exist and are private")
PY
else
    echo "DRY: skipping HF token, GPU, disk, and repo checks"
fi

log "Preflight passed."
REACHED_WORK=1
: > "$NOTES"
note "# Echo fine-tune run notes ($MODE)"
note ""
note "- Started (UTC): $(date -u +'%Y-%m-%d %H:%M:%S')"
note "- Pod: ${RUNPOD_POD_ID:-unknown}"
note "- Source: $SRC_REPO ($SRC_TAG) -> $HF_REPO ($OUT_TAG); data: $HF_DATA_REPO"
[[ "$DRY" == "1" ]] || : > "$STAGE_LOG"

arm_watchdog
start_log_shipper

# From here on, any failure trips the EXIT trap: upload, then terminate.
set -e

log "=== SETUP ==="
if [[ "$DRY" == "1" ]]; then
    echo "DRY: git clone nanochat -> $WORKDIR, checkout $NANOCHAT_COMMIT"
    echo "DRY: uv sync --extra gpu --frozen; source .venv/bin/activate; pip install -q huggingface_hub"
    echo "DRY: Flash Attention 3 check (fatal if it does not load)"
    echo "DRY: download $SRC_REPO chatsft_checkpoints/$SRC_TAG + tokenizer -> ~/.cache/nanochat"
else
    if [[ ! -d "$WORKDIR/.git" ]]; then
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
    # --frozen is the fix for attempt #2: a plain sync pulled a kernels version that refused FA3.
    uv sync --extra gpu --frozen
    # shellcheck disable=SC1091
    source .venv/bin/activate
    pip install -q huggingface_hub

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
    note "- Flash Attention 3: loaded"

    log "=== FETCH THE CHAT CHECKPOINT ($SRC_REPO, read only) ==="
    python - "$SRC_REPO" "$SRC_TAG" <<'PY'
import os, sys
from huggingface_hub import snapshot_download
repo, tag = sys.argv[1:3]
dest = os.path.expanduser("~/.cache/nanochat")
snapshot_download(repo_id=repo, repo_type="model", local_dir=dest,
                  allow_patterns=[f"chatsft_checkpoints/{tag}/*", "tokenizer/*"], token=os.environ["HF_TOKEN"])
got = os.listdir(os.path.join(dest, "chatsft_checkpoints", tag))
assert any(f.startswith("model_") for f in got) and any(f.startswith("meta_") for f in got), got
print("checkpoint files:", sorted(got))
PY
    cd "$PROJECT"
fi

PY="python"
GEN="$PROJECT/scripts/gen_constitution_data.py"
LIMIT_ARGS=()
[[ "$GEN_LIMIT" -gt 0 ]] && LIMIT_ARGS=(--limit "$GEN_LIMIT")

# =============================================================================
if [[ "$MODE" == "gen" ]]; then

    TEACHER_URL="http://localhost:${TEACHER_PORT}/v1"
    log "=== TEACHER ($TEACHER_MODEL via vLLM) ==="
    if [[ "$DRY" == "1" ]]; then
        echo "DRY: uv venv ~/vllm-env; uv pip install vllm   (its own venv: the nanochat venv stays frozen)"
        echo "DRY: vllm serve $TEACHER_MODEL --port $TEACHER_PORT --gpu-memory-utilization $TEACHER_GPU_FRAC --max-model-len $TEACHER_MAX_LEN"
        echo "DRY: wait for $TEACHER_URL/models (15 min limit)"
    else
        # vLLM gets its own environment so it cannot disturb the frozen nanochat venv.
        uv venv "$HOME/vllm-env" --python 3.12
        uv pip install --python "$HOME/vllm-env/bin/python" vllm
        # vLLM's sampler uses FlashInfer, which JIT-builds its kernel on first start and
        # needs nvcc and ninja. This image has neither: vLLM hung (rehearsal 1) or
        # crashed (debug pod) on 2026-11-15. vLLM ships a command that fetches the
        # prebuilt kernels instead. Things that do NOT work: `flashinfer-cubin` from PyPI
        # (no matching version) and uninstalling FlashInfer (vLLM imports it regardless).
        "$HOME/vllm-env/bin/vllm" download-kernels || fatal "vllm download-kernels failed; the teacher cannot start without FlashInfer kernels"
        log "FlashInfer prebuilt kernels downloaded"
        "$HOME/vllm-env/bin/vllm" serve "$TEACHER_MODEL" --port "$TEACHER_PORT" \
            --gpu-memory-utilization "$TEACHER_GPU_FRAC" --max-model-len "$TEACHER_MAX_LEN" \
            > "$HOME/vllm.log" 2>&1 &
        VLLM_PID=$!
        for i in $(seq 1 90); do
            if curl -sf "$TEACHER_URL/models" >/dev/null; then break; fi
            kill -0 "$VLLM_PID" 2>/dev/null || { tail -30 "$HOME/vllm.log"; fatal "vLLM exited during start-up"; }
            sleep 10
        done
        curl -sf "$TEACHER_URL/models" >/dev/null || { tail -30 "$HOME/vllm.log"; fatal "vLLM not ready after 15 minutes"; }
        log "Teacher is up after $(elapsed)"
        note "- Teacher: $TEACHER_MODEL up at $(elapsed)"
    fi

    if [[ "$GEN_FROM_VOICE" == "1" ]]; then
    [[ "$DATA_SUBDIR" != "generated" ]] || fatal "GEN_FROM_VOICE=1 needs its own DATA_SUBDIR so the original data is not overwritten"
    log "GEN_FROM_VOICE=1 -- reusing generated/revisions.jsonl; redoing voice and assemble only, into $DATA_SUBDIR"
    note "- Prompts, before, drafts, revise: skipped (GEN_FROM_VOICE=1)"
    if [[ "$DRY" == "1" ]]; then
        echo "DRY: hf_hub_download $HF_DATA_REPO generated/revisions.jsonl -> $DATA"
    else
        mkdir -p "$DATA"
        python - "$HF_DATA_REPO" "$DATA" <<'PY'
import os, shutil, sys
from huggingface_hub import hf_hub_download
repo, dest = sys.argv[1:3]
p = hf_hub_download(repo, "generated/revisions.jsonl", repo_type="dataset", token=os.environ["HF_TOKEN"])
shutil.copy(p, os.path.join(dest, "revisions.jsonl"))
print(f"{sum(1 for _ in open(os.path.join(dest, 'revisions.jsonl'), encoding='utf-8')):6d} rows  revisions.jsonl")
PY
    fi
    else
    stage "PROMPTS" $PY "$GEN" --stage prompts --work-dir "$DATA" --teacher-url "$TEACHER_URL" --teacher-model "$TEACHER_MODEL" \
        --smoltalk-prompts "$GEN_SMOLTALK" --per-spec "$GEN_PER_SPEC"
    if [[ "$SKIP_BEFORE" == "1" ]]; then
        log "SKIP_BEFORE=1 -- not regenerating the before-answers; the saved set in $HF_DATA_REPO stays as it is"
        note "- Before answers: skipped (SKIP_BEFORE=1)"
    else
        stage "BEFORE ANSWERS (test prompts)" $PY "$PROJECT/scripts/save_generations.py" \
            --prompts "$PROJECT/constitution/test_prompts.jsonl" --out "$RESULTS/assistant-before/generations.jsonl" -g "$SRC_TAG"
    fi
    # Drafts stop themselves if, after 50 prompts, the rest would take over GEN_MAX_DRAFT_MIN minutes.
    stage "DRAFTS" $PY "$GEN" --stage drafts --work-dir "$DATA" --model-tag "$SRC_TAG" --max-drafts-minutes "$GEN_MAX_DRAFT_MIN" "${LIMIT_ARGS[@]}"
    upload_results   # insurance after each expensive stage, learned on run day
    stage "REVISE" $PY "$GEN" --stage revise --work-dir "$DATA" --teacher-url "$TEACHER_URL" --teacher-model "$TEACHER_MODEL" --workers "$WORKERS"
    upload_results
    fi
    stage "VOICE" $PY "$GEN" --stage voice --work-dir "$DATA" --teacher-url "$TEACHER_URL" --teacher-model "$TEACHER_MODEL" --workers "$WORKERS" --voice-rows 0
    stage "ASSEMBLE" $PY "$GEN" --stage assemble --work-dir "$DATA"
    # The SFT pod reads everything from the dataset repo, so the scrubbed corpus rides along.
    run cp "$PROJECT/corpus/personal_sft_v2.jsonl" "$DATA/personal_sft_v2.jsonl"

# =============================================================================
else

    log "=== FETCH TRAINING DATA ($HF_DATA_REPO) ==="
    if [[ "$DRY" == "1" ]]; then
        echo "DRY: snapshot_download $HF_DATA_REPO generated/* -> $DATA"
    else
        python - "$HF_DATA_REPO" "$PROJECT/corpus" "$VOICE_FILE" "$VOICE_VAL_FILE" "$NEUTRAL_FILE" "$NEUTRAL_VAL_FILE" <<'PY'
import os, sys
from huggingface_hub import snapshot_download
repo, dest = sys.argv[1:3]
sets = sys.argv[3:7]
snapshot_download(repo_id=repo, repo_type="dataset", local_dir=dest, allow_patterns=["generated/*_sft*.jsonl", "generated/personal_sft_v2.jsonl"], token=os.environ["HF_TOKEN"])
for f in sets + ["personal_sft_v2.jsonl"]:
    p = os.path.join(dest, "generated", f)
    assert os.path.isfile(p), f"missing {p}"
    print(f"{sum(1 for _ in open(p, encoding='utf-8')):6d} rows  {f}")
PY
    fi

    AFTER="$RESULTS/assistant-after-$OUT_TAG"
    stage "STAGE-2 SFT" $PY "$PROJECT/scripts/assistant_sft.py" \
        --source sft --model-tag "$SRC_TAG" --out-tag "$OUT_TAG" \
        --jsonl "$DATA/$VOICE_FILE:$VOICE_EPOCHS" \
        --jsonl "$DATA/$NEUTRAL_FILE:$NEUTRAL_EPOCHS:$NEUTRAL_ROWS" \
        --jsonl "$DATA/personal_sft_v2.jsonl:$CORPUS_EPOCHS" \
        --val-jsonl "$DATA/$VOICE_VAL_FILE" --val-jsonl "$DATA/$NEUTRAL_VAL_FILE" \
        --smoltalk-rows "$SMOLTALK_ROWS" --mmlu-rows "$MMLU_ROWS" --gsm8k-rows "$GSM8K_ROWS" \
        --init-lr-frac "$INIT_LR_FRAC" --device-batch-size "$DEVICE_BATCH" --total-batch-size "$TOTAL_BATCH" \
        --eval-every "$EVAL_EVERY" --eval-tokens 2097152 --chatcore-every "$CHATCORE_EVERY" --chatcore-max-cat 200

    if [[ "$DRY" == "1" ]]; then
        echo "DRY: (cd $WORKDIR && python -m scripts.chat_eval -i sft -g $OUT_TAG) > $AFTER/eval.log"
    else
        mkdir -p "$AFTER"
        log "=== EVAL (after) ==="
        (cd "$WORKDIR" && python -m scripts.chat_eval -i sft -g "$OUT_TAG") 2>&1 | tee "$AFTER/eval.log" | tee -a "$STAGE_LOG" | grep -E 'accuracy|ChatCORE|%' || true
        note "- Eval (after): done at $(elapsed)"
        upload_results   # the new checkpoint is safe before anything else runs
    fi

    stage "AFTER ANSWERS (test prompts)" $PY "$PROJECT/scripts/save_generations.py" \
        --prompts "$PROJECT/constitution/test_prompts.jsonl" --out "$AFTER/generations.jsonl" -g "$OUT_TAG"
    stage "AFTER ANSWERS (gallery, issue 68 settings)" $PY "$PROJECT/scripts/save_generations.py" \
        --prompts "$PROJECT/results/gallery-before/prompts.jsonl" --out "$AFTER/gallery.jsonl" -g "$OUT_TAG" \
        --temperatures 0.6 --top-k 50 --max-tokens 256 --seed 42

    # The baseline eval goes last: run day's numbers already exist, so it is the
    # part to lose if the watchdog fires. Same code path and hardware as the "after" eval.
    # SKIP_BEFORE_EVAL=1: the baseline was re-measured on 2026-11-16 (ARC-Easy, ARC-Challenge,
    # and MMLU matched run day exactly before the watchdog fired); a full eval is ~55 min on one H100.
    if [[ "${SKIP_BEFORE_EVAL:-0}" == "1" ]]; then
        log "SKIP_BEFORE_EVAL=1 -- not re-running the baseline eval"
    elif [[ "$DRY" == "1" ]]; then
        echo "DRY: (cd $WORKDIR && python -m scripts.chat_eval -i sft -g $SRC_TAG) > $AFTER/eval-before.log"
    else
        log "=== EVAL (before, same code path) ==="
        (cd "$WORKDIR" && python -m scripts.chat_eval -i sft -g "$SRC_TAG") 2>&1 | tee "$AFTER/eval-before.log" | tee -a "$STAGE_LOG" | grep -E 'accuracy|ChatCORE|%' || true
        note "- Eval (before): done at $(elapsed)"
    fi

fi

scan_log || fatal "log scan failed; the run is not trustworthy until those lines are explained"
FINISHED_CLEANLY=1
# The EXIT trap now uploads everything and terminates the pod.
