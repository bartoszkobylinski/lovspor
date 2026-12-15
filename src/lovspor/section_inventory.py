"""The ``§`` inventory a failed section lookup names, and its sort order.

Kept out of ``mcp.py`` so the recovery message has one home that both the
live reader and the snapshot state reach through the shared cores.
"""

from collections.abc import Iterable

from lovspor.headings import is_block_id


def natural_section_key(section_id: str) -> tuple[tuple[int, int | str], ...]:
    """Sort key that orders ``5-2``, ``5-10``, ``5-11`` numerically
    rather than lexicographically. Falls back to string for any non-
    numeric component (e.g. trailing letter suffix in ``5-12a``).

    Each segment becomes a ``(kind, value)`` pair where ``kind`` is
    ``0`` for numeric and ``1`` for string. This keeps comparisons
    type-homogeneous: a numeric segment always sorts before a string
    segment (so ``5-12 < 5-12a``), and within either kind the natural
    int / str comparison applies. Without the kind tag, mixing
    ``(5, 12)`` and ``(5, '12a')`` in the same sort raises
    ``TypeError`` in Python 3 — exactly the crash that turned the
    available-sections recovery message into an unhelpful traceback
    on acts that contain both ``§ 5-12`` and ``§ 5-12a``.
    """
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in section_id.split("-"))


_FULL_INVENTORY_LIMIT = 60
"""Above this many ``§`` the recovery message stops enumerating the act."""


def _chapter_of(section_id: str) -> str | None:
    head, sep, _ = section_id.partition("-")
    return head if sep else None


def _chapter_neighbours(sections: list[str], requested: str) -> str:
    """The long-act recovery list: the requested chapter's ids, or the
    chapters themselves when the request names none that exists.

    Folketrygdloven has several hundred ``§``; enumerating them all made
    one rejected citation cost thousands of tokens, and the ids a caller
    who wrote ``§ 8-99`` could have meant are the ones in chapter 8.
    """
    chapter = _chapter_of(requested)
    same = [sid for sid in sections if chapter is not None and _chapter_of(sid) == chapter]
    tail = f"{len(sections)} § in total — call list_sections for the full list"
    if same:
        return f"in chapter {chapter}: {', '.join(f'§ {sid}' for sid in same)}; {tail}"
    chapters = sorted({c for c in map(_chapter_of, sections) if c}, key=natural_section_key)
    named = f"chapters: {', '.join(chapters)}; " if chapters else ""
    missing = f"no § in chapter {chapter}; " if chapter is not None else ""
    return f"{missing}{named}{tail}"


def available_ids_message(ids: Iterable[str], requested: str) -> str:
    """Render the recovery list for a failed section lookup.

    Enumerates ``§`` ids — all of them for a short act, the requested
    chapter's for a long one — and only counts content blocks. An act like
    takstforskriften has a handful of ``§`` and dozens of blocks, so
    listing both inline would bury the thing the caller asked for. The
    count still has to be there: this message is what an AI reads as the
    act's inventory, and silently omitting a whole category of
    addressable content is how it concludes something is not in the
    corpus when it is.
    """
    ids = list(ids)
    sections = sorted((sid for sid in ids if not is_block_id(sid)), key=natural_section_key)
    blocks = sum(1 for sid in ids if is_block_id(sid))
    if len(sections) > _FULL_INVENTORY_LIMIT:
        listed = _chapter_neighbours(sections, requested)
    else:
        listed = ", ".join(f"§ {sid}" for sid in sections)
    if blocks:
        suffix = f"{blocks} non-§ content block(s) — call list_sections to see them"
        return f"{listed}; {suffix}" if listed else suffix
    return listed or "(no sections in this act)"
