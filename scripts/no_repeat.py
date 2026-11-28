"""
no_repeat.py -- stop Echo looping, at chat time, without retraining.

Her worst habit is repeating a sentence until she runs out of tokens ("I'm
not anything. I'm not anything. ..."). This is a sampling fix, the
"no repeat n-gram" rule: while she writes an answer, any token that would
complete a run of N tokens she has already written *in this answer* is
blocked. Her own earlier answers and the user's words are not counted, so
she can still quote the question back.

It follows the chat_local.py pattern: the pinned nanochat clone is not
edited. `install(n)` patches `nanochat.engine.Engine` so every Engine wraps
its model in `_NoRepeatModel`, which watches the tokens going through
`forward()` and masks the logits that come out.

    import no_repeat; no_repeat.install(6)    # before any Engine is built

N is in tokens (a word is about 1.3 tokens). Smaller N blocks more, and
too small blocks ordinary phrasing ("of the"). 6 to 10 is the useful range.
"""
import torch

_installed = None


class _NoRepeatModel:
    """Wraps the model; only forward() changes. Everything else passes through."""

    def __init__(self, model, n, never_ban):
        self._model = model
        self._n = n
        self._never_ban = never_ban
        self._hist = None     # per row: tokens generated so far in this answer

    def __getattr__(self, name):
        return getattr(self._model, name)

    def forward(self, ids, *args, **kwargs):
        logits = self._model.forward(ids, *args, **kwargs)
        if ids.size(1) > 1:
            # Prefill: a new answer starts. Nothing generated yet.
            self._hist = [[]]
            return logits
        if self._hist is None:
            return logits
        new = ids[:, 0].tolist()
        if len(self._hist) != len(new):              # the Engine fans one prefill out to B rows
            self._hist = [list(self._hist[0]) for _ in new]
        n = self._n
        for row, tok in enumerate(new):
            h = self._hist[row]
            h.append(tok)
            if len(h) < n:
                continue
            tail = h[-(n - 1):]
            banned = {h[i + n - 1] for i in range(len(h) - n + 1) if h[i:i + n - 1] == tail}
            banned -= self._never_ban
            if banned:
                logits[row, -1, list(banned)] = float("-inf")
        return logits

    __call__ = forward


def install(n=6):
    """Make every nanochat Engine built after this call block repeated n-grams. n <= 0 does nothing."""
    global _installed
    if n <= 0 or _installed is not None:
        return
    import nanochat.engine as engine

    original_init = engine.Engine.__init__

    def patched_init(self, model, tokenizer):
        never = {tokenizer.encode_special("<|assistant_end|>"), tokenizer.get_bos_token_id()}
        original_init(self, _NoRepeatModel(model, n, never), tokenizer)

    engine.Engine.__init__ = patched_init
    _installed = n
