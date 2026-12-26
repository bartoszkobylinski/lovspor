"""Deterministic YAML front matter serializer, and its reader.

Custom minimal implementation rather than ``PyYAML`` for three reasons:

1. **Determinism.** PyYAML's ``Dumper`` has quirks (types hints, ``...``
   document-end markers, quote-style heuristics) that make byte-identical
   output across versions and platforms harder than it should be. We own
   the output format.
2. **No dependency.** One fewer thing to audit and lock.
3. **Scope.** Lovdata front matter is flat key-value plus list-of-string.
   A full YAML implementation is overkill.

Output format:

    ---
    key: "string value"
    count: 5
    flag: true
    items:
      - "first"
      - "second"
    ---

Key order is the Pydantic model's field-declaration order (deterministic
via Python's dict insertion order guarantee).
"""

import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, JsonValue

_OPENING = "---\n"
_CLOSING = "\n---\n"
_ITEM = "  - "


def serialize_frontmatter(model: BaseModel) -> str:
    """Return a deterministic YAML front matter block ending in a newline.

    The block is delimited by ``---`` on its own lines, as expected by
    Markdown front matter conventions.
    """
    lines = ["---"]
    for key, value in model.model_dump().items():
        lines.extend(_emit_field(key, value))
    lines.append("---")
    lines.append("")
    return "\n".join(lines)


def read_frontmatter(text: str) -> dict[str, JsonValue]:
    """The fields of the front matter block that opens ``text``, empty when it has none.

    The inverse of :func:`serialize_frontmatter`, which writes every value the way JSON
    writes it. A value in another form, as in a file made by hand, is returned as it
    stands.
    """
    block, closed, _body = text.removeprefix(_OPENING).partition(_CLOSING)
    if not (text.startswith(_OPENING) and closed):
        return {}
    fields: dict[str, JsonValue] = {}
    items: list[JsonValue] = []
    for line in block.split("\n"):
        if line.startswith(_ITEM):
            items.append(_read_scalar(line.removeprefix(_ITEM)))
            continue
        key, _, value = line.partition(":")
        items = []
        fields[key] = _read_scalar(value.strip()) if value.strip() else items
    return fields


def _read_scalar(text: str) -> JsonValue:
    try:
        # strict=False: the writer leaves rare control characters unescaped.
        value: JsonValue = json.loads(text, strict=False)
    except json.JSONDecodeError:
        return text
    return value


def _emit_field(key: str, value: Any) -> list[str]:
    if isinstance(value, list):
        if not value:
            return [f"{key}: []"]
        out = [f"{key}:"]
        out.extend(f"  - {_format_scalar(item)}" for item in value)
        return out
    return [f"{key}: {_format_scalar(value)}"]


def _format_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, datetime):
        return _format_scalar(value.isoformat())
    return f'"{_escape_string(str(value))}"'


def _escape_string(text: str) -> str:
    """Escape a Python string for emission inside a YAML double-quoted scalar.

    A raw newline inside ``"..."`` is folded by YAML parsers to a single
    space (lossy round-trip). Emit control characters as escape sequences
    instead: the resulting YAML parses back to the exact input string.

    Backslash must be escaped first so the subsequent escape insertions
    are not themselves doubled.
    """
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
