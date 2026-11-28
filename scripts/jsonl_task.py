"""
jsonl_task.py -- a nanochat Task backed by a local JSONL file.

Each line is {"messages": [{"role": "user"|"assistant", "content": "..."}, ...]}.
Same role checks as nanochat/tasks/smoltalk.py:28-38. Rows are shuffled once
with a fixed seed so a `stop=` slice is a random sample, not the file's head.

Import only after nanochat/ is on sys.path (see echo_common.setup_nanochat).
"""
import json
import random

from tasks.common import Task


class JSONLTask(Task):

    def __init__(self, path, shuffle_seed=42, **kwargs):
        super().__init__(**kwargs)
        self.path = path
        self.rows = []
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                messages = row["messages"]
                rest = messages[1:] if messages and messages[0]["role"] == "system" else messages
                assert len(rest) >= 2, f"{path}:{n}: needs at least a user and an assistant message"
                assert len(rest) % 2 == 0, f"{path}:{n}: must end on an assistant message"
                for i, message in enumerate(rest):
                    expected = "user" if i % 2 == 0 else "assistant"
                    assert message["role"] == expected, f"{path}:{n}: message {i} is {message['role']}, expected {expected}"
                    assert isinstance(message["content"], str), f"{path}:{n}: content must be a string"
                    assert message["content"].strip(), f"{path}:{n}: empty content"
                self.rows.append({"messages": messages})
        assert self.rows, f"{path}: no rows"
        random.Random(shuffle_seed).shuffle(self.rows)

    def num_examples(self):
        return len(self.rows)

    def get_example(self, index):
        return self.rows[index]
