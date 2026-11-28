"""
echo_common.py -- shared helpers for the assistant fine-tune scripts.

Everything here follows the chat_local.py pattern: use the pinned nanochat
clone by putting it on sys.path, never by editing it.

Used by save_generations.py and gen_constitution_data.py.
"""
import contextlib
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
NANOCHAT_DIR = os.path.join(ROOT, "nanochat")


def setup_nanochat():
    """Put the pinned clone on sys.path and patch what Windows lacks."""
    if NANOCHAT_DIR not in sys.path:
        sys.path.insert(0, NANOCHAT_DIR)
    # The Windows console defaults to a legacy code page; model output is UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    import nanochat.engine as engine

    # The calculator's timeout uses signal.SIGALRM, which Windows does not have.
    # Same fix as chat_local.py: no timeout, and a no-op alarm for the except branch.
    if not hasattr(engine.signal, "SIGALRM"):
        @contextlib.contextmanager
        def _no_timeout(duration, formula):
            yield

        engine.timeout = _no_timeout
        if not hasattr(engine.signal, "alarm"):
            engine.signal.alarm = lambda seconds: 0


def load_engine(source="sft", model_tag="d24", step=None, device_type=""):
    """Load a chat checkpoint. Returns (engine, tokenizer, meta, device)."""
    setup_nanochat()
    from nanochat.common import compute_init, autodetect_device_type
    from nanochat.engine import Engine
    from nanochat.checkpoint_manager import load_model

    device_type = autodetect_device_type() if device_type == "" else device_type
    _, _, _, _, device = compute_init(device_type)
    model, tokenizer, meta = load_model(source, device, phase="eval", model_tag=model_tag, step=step)
    return Engine(model, tokenizer), tokenizer, meta, device


def render_prompt(tokenizer, prompt, context=None):
    """
    Token ids for: [earlier turns] + user prompt + <|assistant_start|>.

    `context` is an optional list of {"role", "content"} turns that come first.
    It must alternate user/assistant and end on an assistant turn, so that the
    prompt is the next user turn.
    """
    messages = list(context or [])
    if messages:
        assert messages[-1]["role"] == "assistant", "context must end on an assistant turn"
    messages.append({"role": "user", "content": prompt})
    # render_for_completion pops a trailing assistant message, so give it one.
    messages.append({"role": "assistant", "content": ""})
    return tokenizer.render_for_completion({"messages": messages})


def generate_one(engine, tokenizer, tokens, temperature=0.6, top_k=50, max_tokens=256, seed=42):
    """
    One answer. Returns (text, num_tokens, finished).

    `finished` is False when the answer hit max_tokens before the model
    produced <|assistant_end|>. The text keeps the calculator markup
    (<|python_start|>...<|output_end|>) exactly as the model produced it.
    """
    assistant_end = tokenizer.encode_special("<|assistant_end|>")
    bos = tokenizer.get_bos_token_id()
    out = []
    finished = False
    for token_column, _ in engine.generate(
        tokens, num_samples=1, max_tokens=max_tokens, temperature=temperature, top_k=top_k, seed=seed
    ):
        token = token_column[0]
        if token == assistant_end or token == bos:
            finished = True
            break
        out.append(token)
    return tokenizer.decode(out), len(out), finished


def read_jsonl(path):
    import json

    rows = []
    # utf-8-sig: tolerate the byte-order mark that Windows tools add to "UTF-8" files.
    with open(path, encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise SystemExit(f"{path}:{n}: not valid JSON ({e})")
    return rows


def append_jsonl(path, row):
    import json

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()
