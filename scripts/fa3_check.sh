#!/usr/bin/env bash
#
# fa3_check.sh -- find out WHY Flash Attention 3 does not load, on a cheap pod.
#
# Attempt #2 (2026-09-13) aborted at the gate because nanochat fell back to the
# slow SDPA attention path: "WARNING: Flash Attention 3 not available". nanochat
# swallows the real exception (nanochat/flash_attention.py, `except Exception:
# return None`), so the logs never said why. This script repeats the exact
# loading steps with the traceback left in.
#
# Run it on a 1x H100 pod (PCIe is fine, ~$3/hr, ~15 min). It must be a Hopper
# GPU: on anything else nanochat takes a different code path.
#
#   scp -P <port> -i ~/.ssh/id_ed25519 scripts/fa3_check.sh root@<ip>:~/
#   ssh ... "export HF_TOKEN=\$(cat ~/.hf_token); bash ~/fa3_check.sh 2>&1 | tee ~/fa3.log"
#
# Then TERMINATE THE POD. Read fa3.log on the laptop.
#
set -uo pipefail
NANOCHAT_COMMIT="${NANOCHAT_COMMIT:-92d63d4e8bb4df75c3b71618f31ddde2378b2bcd}"
WORKDIR="${WORKDIR:-$HOME/nanochat}"

echo "=== 1. environment ==="
nvidia-smi --query-gpu=name,driver_version --format=csv,noheader
nvcc --version 2>/dev/null | tail -1 || echo "(no nvcc, fine)"
echo "glibc: $(ldd --version | head -1)"
echo "HF_TOKEN set: $([[ -n "${HF_TOKEN:-}" ]] && echo yes || echo NO)"
# Attempt #3 (2026-09-13): some pod images set this to 1 without shipping
# hf_transfer, which breaks the kernel download. Show it, then force it off as
# autopilot.sh does.
echo "HF_HUB_ENABLE_HF_TRANSFER (pod default): ${HF_HUB_ENABLE_HF_TRANSFER:-unset}"
export HF_HUB_ENABLE_HF_TRANSFER=0

echo "=== 2. nanochat at pinned commit ==="
[[ -d "$WORKDIR" ]] || git clone https://github.com/karpathy/nanochat.git "$WORKDIR"
cd "$WORKDIR"
git checkout -q "$NANOCHAT_COMMIT" && echo "pinned at $(git rev-parse --short HEAD)"
command -v uv >/dev/null || { curl -LsSf https://astral.sh/uv/install.sh | sh; source "$HOME/.local/bin/env"; }
# --frozen: install the commit's uv.lock exactly. Without it (2026-09-13) uv
# re-resolved to kernels 0.16.1 whose publisher-trust check blocks this kernel.
uv sync --extra gpu --frozen
git status --short uv.lock | grep -q . && echo "!! uv.lock was modified by uv sync -- --frozen is not being honoured"
source .venv/bin/activate

echo "=== 3. what the kernels loader will look for ==="
python - <<'PY'
import torch, platform, kernels, huggingface_hub
print("python          :", platform.python_version())
print("torch           :", torch.__version__, "cuda", torch.version.cuda, "cxx11abi", torch.compiled_with_cxx11_abi())
print("device          :", torch.cuda.get_device_name(0), "capability", torch.cuda.get_device_capability())
print("kernels         :", kernels.__version__)
print("huggingface_hub :", huggingface_hub.__version__)
try:
    import hf_xet; print("hf_xet          :", hf_xet.__version__)
except Exception as e:
    print("hf_xet          : not installed ->", e)
try:
    from kernels.utils import build_variants
    print("build variants  :", build_variants())
except ImportError:
    from kernels.utils import build_variant
    print("build variant   :", build_variant())
PY

# NB: each step below is a separate process on purpose, so nanochat's own
# load (step 4) is exactly what base_train will do, uncontaminated by the
# direct loader call in step 5.
echo "=== 4. nanochat's own view (fresh process) ==="
python -c "from nanochat.flash_attention import HAS_FA3, USE_FA3; print('HAS_FA3 =', HAS_FA3, ' USE_FA3 =', USE_FA3)"

echo "=== 5. the real error, if any (fresh process, no nanochat import) ==="
python - <<'PY'
import traceback, os
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
try:
    from kernels import get_kernel
    k = get_kernel("varunneal/flash-attention-3")
    print("get_kernel OK:", k)
    fa = k.flash_attn_interface
    print("flash_attn_interface OK:", fa)
except Exception:
    traceback.print_exc()
    raise SystemExit("^^^ THAT is why FA3 did not load")
PY
RC=$?

if [[ "$RC" -eq 0 ]]; then
    echo "=== 6. smoke test: one attention call through nanochat on FA3 (fresh process) ==="
    python - <<'PY'
import torch
from nanochat.flash_attention import flash_attn, USE_FA3
assert USE_FA3, "USE_FA3 is False even though the kernel loads directly (dtype?)"
q = torch.randn(2, 128, 8, 128, device="cuda", dtype=torch.bfloat16)
y = flash_attn.flash_attn_func(q, q, q, causal=True, window_size=(64, 0))
print("FA3 forward OK, output", tuple(y.shape), y.dtype)
PY
fi

echo "=== done. TERMINATE THIS POD. ==="
