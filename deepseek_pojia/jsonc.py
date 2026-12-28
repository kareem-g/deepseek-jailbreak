"""Minimal JSONC reader.

OpenCode accepts JSON with comments. The standard library cannot parse it, so
comments and trailing commas are stripped before `json.loads`. The reader
reports whether the source contained comments, because rewriting the file drops
them.
"""

from __future__ import annotations

import json
import re
from typing import Any

_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def strip(text: str) -> tuple[str, bool]:
    """Return (comment-free text, whether any comment was removed)."""
    out: list[str] = []
    removed = False
    i = 0
    n = len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            removed = True
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            removed = True
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return _TRAILING_COMMA.sub(r"\1", "".join(out)), removed


def loads(text: str) -> tuple[Any, bool]:
    """Parse JSONC. Returns (value, had_comments)."""
    cleaned, removed = strip(text)
    return json.loads(cleaned), removed


def dumps(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"
