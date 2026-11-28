"""
chat_local.py -- chat with the trained nanochat model on this Windows laptop, on CPU.

nanochat's own `python -m scripts.chat_cli` needs two things changed to run here,
and this wrapper does both without editing the pinned nanochat clone:

1. Force --device-type cpu. autodetect sees the MX450 and picks CUDA, but that
   card is pre-Ampere, so nanochat loads fp32: ~4.2 GB of weights into 2 GB of VRAM.
   On CPU it needs ~5 GB of the 16 GB system RAM.
2. Replace the calculator timeout. nanochat/engine.py wraps the model's
   built-in calculator in signal.SIGALRM, which does not exist on Windows. Plain
   chat is unaffected, but the first maths question that makes the model reach
   for its calculator would crash. use_calculator() only evaluates simple
   arithmetic/string expressions with builtins disabled, so running it without
   a timeout is an acceptable trade on a personal laptop.

Setup (once):
    cd nanochat && ../.venv/Scripts/uv.exe sync --extra cpu --frozen
    weights + tokenizer in ~/.cache/nanochat (chatsft_checkpoints/d24/, tokenizer/)

Run (from the my-llm folder):
    nanochat/.venv/Scripts/python.exe scripts/chat_local.py
    nanochat/.venv/Scripts/python.exe scripts/chat_local.py -p "Why is the sky blue?"

Any chat_cli argument works (-p, -t, -k, -i, -s, -g for the checkpoint tag).
--no-repeat N blocks Echo repeating any N-token run within an answer
(default 8; 0 = off). See scripts/no_repeat.py.

    nanochat/.venv/Scripts/python.exe scripts/chat_local.py -g d24-joe-v4
"""
import contextlib
import os
import runpy
import sys

NANOCHAT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nanochat")
sys.path.insert(0, os.path.abspath(NANOCHAT_DIR))

# The Windows console defaults to a legacy code page; model output is UTF-8.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import nanochat.engine as engine  # noqa: E402

if not hasattr(engine.signal, "SIGALRM"):
    @contextlib.contextmanager
    def _no_timeout(duration, formula):
        yield

    # eval_with_timeout looks `timeout` up in the module at call time, so
    # replacing the module attribute is enough.
    engine.timeout = _no_timeout
    # Its `except` branch ALSO calls signal.alarm(0) (engine.py:42). Without this,
    # any calculator expression that fails (1/0, a malformed sum) would raise
    # AttributeError from inside the handler and crash the chat.
    if not hasattr(engine.signal, "alarm"):
        engine.signal.alarm = lambda seconds: 0

# Anti-loop guard (scripts/no_repeat.py), on by default. --no-repeat 0 turns it off.
NO_REPEAT = 8
if "--no-repeat" in sys.argv:
    i = sys.argv.index("--no-repeat")
    NO_REPEAT = int(sys.argv[i + 1])
    del sys.argv[i:i + 2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import no_repeat  # noqa: E402
no_repeat.install(NO_REPEAT)

if "--device-type" not in sys.argv:
    sys.argv += ["--device-type", "cpu"]

runpy.run_module("scripts.chat_cli", run_name="__main__", alter_sys=True)
