"""One act through the corpus history: found by its id, never by its address alone.

``git log --follow`` walks back from the file an act has today, and a file address
says nothing about the act behind it. The address of an act that left the corpus
goes to the next one, and git joins a new file to any older file with similar text.
So a text the walk finds answers only when its own front matter carries the id asked
for, or no id at all. Otherwise the manifest of that day's corpus state decides: it
lists every act by its id, with the address the act had then.

The outcomes stay apart (ADR-0011 point 6). The act was in the corpus, and its own
text is served; it was not, and the answer says so; or the corpus contradicts itself
or cannot be read, which is never told as absence.

The ``recorded_at`` tools read a name as of the day (ADR-0011 point 5), so they may
answer for another act than the one the name means today. :class:`IdentityNotice`
says which.
"""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from lovspor.errors import CorpusNotFoundError
from lovspor.history import frontmatter_id
from lovspor.slug_index import SlugEntry, SlugIndex, short_name_entry
from lovspor.snapshot import (
    CorpusSnapshot,
    HistoryBoundaryError,
    MissingManifestError,
    StateIntegrityError,
)
from lovspor.timetravel import RevisionNotFoundError, RevisionResult, _iter_follow_log

_GIT_FAILED = (subprocess.CalledProcessError, FileNotFoundError)
_UNREADABLE = (*_GIT_FAILED, json.JSONDecodeError, UnicodeDecodeError, ValidationError)
"""git does not answer, or the manifest of the day is none."""


@dataclass(frozen=True)
class DatedAct:
    """The act a dated question is about: the name asked, today's id and address, the day."""

    name: str
    doc_id: str
    path: str
    day: date


class IdentityNotice(BaseModel):
    """A past state answered for another act than the one the name means today."""

    requested_doc_id: str
    served_doc_id: str
    served_title: str | None
    reason: Literal["address_held_by_another_act"] = "address_held_by_another_act"


def walked[T](walk: Callable[[], T]) -> T | None:
    """What ``walk`` finds behind today's address, ``None`` when it ends without a text.

    It ends so before the first commit of the file, and on a commit that deleted it,
    where ``git show`` fails. :func:`version_in_state` tells that from damage.
    """
    try:
        return walk()
    except (RevisionNotFoundError, *_GIT_FAILED):
        return None


def is_text_of(doc_id: str, text: str) -> bool:
    """Whether ``text`` may answer for ``doc_id``: it carries that id, or none."""
    return frontmatter_id(text) in (None, doc_id)


def version_in_state(act: DatedAct, state_on: Callable[[date], CorpusSnapshot]) -> RevisionResult:
    """``act``'s own version in the corpus state of its day, wherever its file stood.

    Raises:
        CorpusNotFoundError: the corpus did not hold the act that day.
        StateIntegrityError: the state lists the act without its text, or it cannot be
            read.
        ShallowHistoryError: the day lies before this clone's history (ADR-0003).
    """
    try:
        return _listed_version(act, state_on(act.day))
    except (HistoryBoundaryError, MissingManifestError) as exc:
        raise CorpusNotFoundError(_absence(act)) from exc
    except _UNREADABLE as exc:
        raise StateIntegrityError(
            f"the corpus as of {act.day.isoformat()} could not be read — "
            f"an operational failure, not historical absence",
        ) from exc


def _listed_version(act: DatedAct, state: CorpusSnapshot) -> RevisionResult:
    record = state.manifest.documents.get(act.doc_id)
    if record is None or record.status != "current":
        raise CorpusNotFoundError(_absence(act) + _other_holder(act, state))
    text = state.text_of(record)
    if not is_text_of(act.doc_id, text):
        raise StateIntegrityError(
            f"corpus state {state.sha} is inconsistent: its manifest lists {act.doc_id} at "
            f"{record.markdown_path!r}, but the file there carries the id "
            f"{frontmatter_id(text)!r} — repository damage, not historical absence",
        )
    # The document's own last commit up to the state, never the state's (ADR-0011 point 4).
    last = _iter_follow_log(state.repo_path, record.markdown_path, state.sha)[0]
    return RevisionResult(content=text, sha=last.sha, commit_date=last.commit_date)


def _absence(act: DatedAct) -> str:
    return (
        f"law {act.name!r} did not exist in the corpus on {act.day.isoformat()}; "
        f"call get_law_history({act.name!r}) to see when it first appeared"
    )


def _other_holder(act: DatedAct, state: CorpusSnapshot) -> str:
    """A sentence naming the act whose text stood at today's address then, if one did."""
    for doc_id, record in state.manifest.documents.items():
        if record.status != "current" or record.markdown_path != act.path:
            continue
        text = state.read_text(act.path)
        if text is not None and is_text_of(doc_id, text):
            title = f" ({record.title})" if record.title else ""
            return f". Another act held its address that day: {doc_id}{title}"
    return ""


def renderer_on(act: DatedAct, state_on: Callable[[date], CorpusSnapshot]) -> int | None:
    """The renderer that wrote ``act``'s text of its day; ``None`` when that is not recorded.

    The manifest names it, and only since 2026-07-10. A manifest that cannot be read leaves
    the question open: the text itself was found without it.
    """
    try:
        record = state_on(act.day).manifest.documents.get(act.doc_id)
    except (HistoryBoundaryError, MissingManifestError, StateIntegrityError, *_UNREADABLE):
        return None
    return None if record is None else record.renderer_version


def act_named(today: SlugIndex, name: str) -> str | None:
    """The id of the one act the current tools read ``name`` as; ``None`` for nobody or several."""
    try:
        entry = today.resolve(name) or short_name_entry(today, name)
    except CorpusNotFoundError:
        return None
    return None if entry is None else entry[0]


def with_identity_notice(
    answer: dict[str, Any], served: SlugEntry | None, meant: str | None
) -> dict[str, Any]:
    """``answer``, saying so when ``served`` is not ``meant``, the act the name means today."""
    if served is not None and meant is not None and meant != served[0]:
        notice = IdentityNotice(
            requested_doc_id=meant, served_doc_id=served[0], served_title=served[1].title
        )
        answer["identity_notice"] = notice.model_dump()
    return answer
