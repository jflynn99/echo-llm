#!/usr/bin/env bash
# rehearsal_pod.sh -- a cheap end-to-end rehearsal on one H100, before the real runs.
#
# Proves, on real hardware, the things the laptop could not:
#   1. the pod driver's setup (uv sync --frozen, Flash Attention 3, checkpoint download)
#   2. the real teacher (vLLM + Qwen3-8B) on a small slice: prompts, drafts, revise, voice, assemble
#   3. two real optimiser steps of assistant_sft.py (the laptop crashed inside nanochat's Muon step)
#   4. that the checkpoint those two steps save can be loaded and answers a prompt
#
# It also produces one thing that is kept: the official "before" answers to
# constitution/test_prompts.jsonl, uploaded to the dataset repo.
#
# The pod ALWAYS removes itself: on exit, and after HARD_STOP_MIN minutes whatever happens.
#
#   tmux new -d -s rehearsal 'bash ~/my-llm/scripts/rehearsal_pod.sh > ~/rehearsal.log 2>&1'

set -u -o pipefail
HARD_STOP_MIN="${HARD_STOP_MIN:-75}"
PROJECT="${PROJECT:-$HOME/my-llm}"
HF_REPO="${HF_REPO:-joeflynn99/nanochat-d24-joe}"

if [[ -z "${RUNPOD_POD_ID:-}" && -f /etc/rp_environment ]]; then
    # shellcheck disable=SC1091
    source /etc/rp_environment
fi
export HF_HUB_ENABLE_HF_TRANSFER=0
log() { echo "[rehearsal $(date -u +%H:%M:%S)] $*"; }

remove_pod() {
    log "Removing pod ${RUNPOD_POD_ID:-<unset>}"
    runpodctl remove pod "${RUNPOD_POD_ID:-}" || log "!! runpodctl failed. DELETE THIS POD BY HAND."
}

# Backstop first, before anything can go wrong.
( sleep $((HARD_STOP_MIN * 60)); echo "[rehearsal WATCHDOG] ${HARD_STOP_MIN} min elapsed"; remove_pod ) &
WATCHDOG=$!

RESULT="FAILED"
finish() {
    set +e
    log "RESULT: $RESULT"
    # Ship every log, so the diagnosis outlives the pod.
    python - "$HF_REPO" "$HOME/rehearsal.log" "$HOME/main.log" "$HOME/stages.log" "$HOME/sft_rehearsal.log" "$HOME/vllm.log" <<'PY' 2>&1 | tail -3
import os, sys
from huggingface_hub import HfApi
api = HfApi(token=os.environ.get("HF_TOKEN"))
repo = sys.argv[1]
api.create_repo(repo_id=repo, repo_type="model", private=True, exist_ok=True)
for path in sys.argv[2:]:
    if os.path.isfile(path):
        api.upload_file(path_or_fileobj=path, path_in_repo=f"logs/rehearsal/{os.path.basename(path)}", repo_id=repo, repo_type="model")
print("rehearsal logs uploaded")
PY
    kill "$WATCHDOG" 2>/dev/null
    remove_pod
}
trap finish EXIT

if [[ "${SKIP_GEN:-0}" != "1" ]]; then
log "=== 1. DATA PIPELINE ON A SMALL SLICE ==="
MODE=gen NO_TERMINATE=1 GEN_LIMIT=50 GEN_SMOLTALK=100 GEN_PER_SPEC=5 DATA_SUBDIR=rehearsal MAX_HOURS=1 \
    PROJECT="$PROJECT" bash "$PROJECT/scripts/assistant_pod.sh" 2>&1 | tee "$HOME/main.log"
[[ "${PIPESTATUS[0]}" == "0" ]] || { log "data pipeline rehearsal failed"; exit 1; }
grep -q 'Log scan clean' "$HOME/main.log" || { log "data pipeline did not reach a clean log scan"; exit 1; }
else
# Part 1 already passed (rehearsal 4, 2026-11-15). Do the minimum setup and
# take the small assembled data set from the dataset repo.
log "=== 1. SKIPPED (SKIP_GEN=1): minimal setup ==="
python -m pip install -q huggingface_hub
[[ -d "$PROJECT/nanochat/.git" ]] || git clone -q https://github.com/karpathy/nanochat.git "$PROJECT/nanochat"
cd "$PROJECT/nanochat" && git checkout -q 92d63d4e8bb4df75c3b71618f31ddde2378b2bcd || { log "nanochat checkout failed"; exit 1; }
command -v uv >/dev/null || { curl -LsSf https://astral.sh/uv/install.sh | sh; source "$HOME/.local/bin/env"; }
uv sync --extra gpu --frozen || { log "uv sync failed"; exit 1; }
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q huggingface_hub
python -c "
import os
from huggingface_hub import snapshot_download
tok = os.environ['HF_TOKEN']
snapshot_download(repo_id='joeflynn99/nanochat-d24', local_dir=os.path.expanduser('~/.cache/nanochat'), allow_patterns=['chatsft_checkpoints/d24/*', 'tokenizer/*'], token=tok)
snapshot_download(repo_id='joeflynn99/nanochat-d24-joe-data', repo_type='dataset', local_dir='$PROJECT/corpus', allow_patterns=['rehearsal/voice_sft*.jsonl'], token=tok)
print('checkpoint and rehearsal data fetched')
" || { log "fetch failed"; exit 1; }
fi

log "=== 2. TWO REAL OPTIMISER STEPS ==="
cd "$PROJECT"
# shellcheck disable=SC1091
source "$PROJECT/nanochat/.venv/bin/activate"
python scripts/assistant_sft.py --source sft --model-tag d24 --out-tag d24-rehearsal \
    --jsonl "$PROJECT/corpus/personal_sft_v2.jsonl:1" \
    --jsonl "$PROJECT/corpus/rehearsal/voice_sft.jsonl:1" \
    --val-jsonl "$PROJECT/corpus/rehearsal/voice_sft_val.jsonl" \
    --smoltalk-rows 2000 --mmlu-rows 300 --gsm8k-rows 100 \
    --num-iterations 4 --device-batch-size 16 --total-batch-size 65536 \
    --eval-every -1 --eval-tokens 131072 --chatcore-every -1 2>&1 | tee "$HOME/sft_rehearsal.log"
[[ "${PIPESTATUS[0]}" == "0" ]] || { log "SFT rehearsal failed"; exit 1; }
grep -q '^step 00002' "$HOME/sft_rehearsal.log" || { log "SFT rehearsal did not reach step 2"; exit 1; }
ls "$HOME/.cache/nanochat/chatsft_checkpoints/d24-rehearsal/"model_*.pt >/dev/null || { log "no rehearsal checkpoint was saved"; exit 1; }

log "=== 3. THE SAVED CHECKPOINT LOADS AND ANSWERS ==="
python scripts/save_generations.py --prompts constitution/test_prompts.jsonl --limit 3 \
    --out "$HOME/rehearsal_answers.jsonl" -g d24-rehearsal --temperatures 0.0 2>&1 | tee -a "$HOME/sft_rehearsal.log"
[[ "${PIPESTATUS[0]}" == "0" ]] || { log "the rehearsal checkpoint would not load"; exit 1; }
cat "$HOME/rehearsal_answers.jsonl" >> "$HOME/sft_rehearsal.log"

RESULT="PASSED"
