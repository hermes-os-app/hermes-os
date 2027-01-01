"""Reads a GGUF file's key/value metadata without loading its tensors.

Used to check what a model's own chat template accepts (reasoning switch,
effort levels) against what `config/models.yaml` declares — a template is
the model's contract with llama-server, and reading it costs a few
milliseconds where loading the model costs ~15 GiB of VRAM.

Format: https://github.com/ggml-org/ggml/blob/master/docs/gguf.md — magic,
version, tensor count, kv count, then `kv count` typed entries.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any, BinaryIO

_SCALARS = {
    0: ("B", 1), 1: ("b", 1), 2: ("H", 2), 3: ("h", 2), 4: ("I", 4), 5: ("i", 4),
    6: ("f", 4), 7: ("?", 1), 10: ("Q", 8), 11: ("q", 8), 12: ("d", 8),
}
_STRING, _ARRAY = 8, 9


def _read_string(f: BinaryIO) -> str:
    (n,) = struct.unpack("<Q", f.read(8))
    return f.read(n).decode("utf-8", "replace")


def _read_value(f: BinaryIO, kind: int) -> Any:
    if kind == _STRING:
        return _read_string(f)
    if kind == _ARRAY:
        (item_kind,) = struct.unpack("<I", f.read(4))
        (n,) = struct.unpack("<Q", f.read(8))
        if item_kind == _STRING:
            for _ in range(n):
                _read_string(f)
            return None  # token vocabularies — skipped, never needed here
        _, size = _SCALARS[item_kind]
        f.seek(size * n, 1)
        return None
    fmt, size = _SCALARS[kind]
    return struct.unpack("<" + fmt, f.read(size))[0]


def read_metadata(path: str | Path, *, keys: tuple[str, ...] = ()) -> dict[str, Any]:
    """Every scalar/string entry, or only those whose name contains one of
    `keys`. Raises ValueError on a file that is not GGUF."""
    out: dict[str, Any] = {}
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError(f"{path} is not a GGUF file")
        f.read(4)  # version
        _tensors, n_kv = struct.unpack("<QQ", f.read(16))
        for _ in range(n_kv):
            key = _read_string(f)
            (kind,) = struct.unpack("<I", f.read(4))
            value = _read_value(f, kind)
            if not keys or any(k in key for k in keys):
                out[key] = value
    return out


def chat_template(path: str | Path) -> str:
    return read_metadata(path, keys=("chat_template",)).get("tokenizer.chat_template") or ""


def thinking_control(template: str) -> str:
    """`switch` when the template honours `enable_thinking`, `model` when it
    has a reasoning channel but no switch, `none` otherwise."""
    if "enable_thinking" in template:
        return "switch"
    if re.search(r"<think>|reasoning_content|<\|channel\|>|reasoning_effort", template):
        return "model"
    return "none"


def validated_efforts(template: str) -> list[str] | None:
    """Effort levels a template *validates* (`... not in ('xhigh', ...)`),
    in the template's own order; None when it validates none."""
    m = re.search(r"reasoning_effort\w*\s+not in\s*\(([^)]*)\)", template)
    if not m:
        return None
    return re.findall(r"['\"]([a-z]+)['\"]", m.group(1))
