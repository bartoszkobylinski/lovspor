"""Evidence for one act, read from pinned publicData archives.

One pass over each archive builds a small header index (refid, title,
``dateInForce``, ``changesToDocuments``, publication time) that is cached
beside the archive under the archive's own sha256, so a second run opens
nothing it does not need. The act's enacting member, every announcing law
whose header lists the act under ``Endrer``, and every commencement decision
whose title cites one of those laws are then read in a second pass. Bytes
never leave the gitignored cache.
"""

import hashlib
import json
import re
import tarfile
from collections.abc import Iterable
from datetime import date, datetime
from itertools import chain
from pathlib import Path

from lovspor.errors import ExtractionError
from lovspor.extraction.tarball import iter_tarball_xml
from lovspor.legaltime.commencement import is_decision_for
from lovspor.legaltime.dated_scan import contradictions_in, member_text
from lovspor.legaltime.dated_titles import (
    APPROVED,
    NONCANONICAL,
    RETITLES,
    UNREADABLE,
    ApprovedIdentity,
    Blocker,
    Citation,
    DatedTitle,
    IdentityClause,
    intro_names,
    member_day,
    target_day,
    verified,
    window_mismatch,
)
from lovspor.legaltime.document import Document, Frozen, parse_document
from lovspor.legaltime.errors import LegalTimeDocumentError, LegalTimeInputError
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.nesting import nesting
from lovspor.legaltime.retitle import retitled_acts
from lovspor.legaltime.titles import (
    NO_MEMBER,
    RETITLE_DIGEST,
    Claim,
    ShortTitle,
    is_lovtidend_law,
    mentions_retitling,
    title_of,
)

INDEX_VERSION = f"legaltime-index-5.{RETITLE_DIGEST[:12]}"  # #1181: members not read as XML


class MemberRecord(Frozen):
    name: str
    sha256: str
    refid: str
    title: str
    date_in_force: str
    published_at: str | None
    changes_to_documents: tuple[str, ...]
    retitles: bool  # #1134: a sentence may change an act's title; required, never assumed


class ArchiveIndex(Frozen):
    archive: str
    sha256: str
    index_version: str
    members: tuple[MemberRecord, ...]
    skipped: tuple[str, ...] = ()
    others: tuple[str, ...] = ()  # #1181: regular members without an .xml suffix, never read

    @property
    def horizon(self) -> str | None:
        """The latest publication time any member carries: the archive's knowledge horizon."""
        stamps = [m.published_at for m in self.members if m.published_at]
        return max(stamps) if stamps else None


class Evidence(Frozen):
    act: str
    archives: tuple[ArchiveIndex, ...]
    baseline: Document
    amenders: tuple[Document, ...]
    decisions: tuple[Document, ...]
    hosts: tuple[Document, ...] = ()  # #893: enacting announcements of nested-amendment hosts
    host_decisions: tuple[Document, ...] = ()  # and the decisions citing them, apart
    titles: tuple[ShortTitle, ...] = ()  # #1134: every amended act's short title, or why none
    dated_titles: tuple[DatedTitle, ...] = ()  # #1134 R2: date-scoped identity of the untitled
    chained: tuple[Document, ...] = ()  # #1109: laws reached through the amenders, never applied


Indexed = list[tuple[Path, ArchiveIndex]]


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, hashlib.sha256).hexdigest()


def _record(name: str, body: bytes) -> MemberRecord | None:
    try:
        document = parse_document(body, name)
    except LegalTimeDocumentError:
        return None
    header = document.header
    return MemberRecord(
        name=name, sha256=document.sha256, refid=header.refid, title=header.title,
        date_in_force=header.date_in_force,
        published_at=header.published_at.isoformat() if header.published_at else None,
        changes_to_documents=header.changes_to_documents,
        retitles=mentions_retitling(document),
    )  # fmt: skip


def _index_path(archive: Path, cache_dir: Path | None) -> Path:
    return (cache_dir or archive.parent) / f"{archive.name}.{INDEX_VERSION}.json"


def _cached_index(path: Path, digest: str) -> ArchiveIndex | None:
    if not path.exists():
        return None
    try:
        index = ArchiveIndex.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return index if index.sha256 == digest and index.index_version == INDEX_VERSION else None


def _scan(archive: Path) -> tuple[list[MemberRecord], list[str]]:
    records: list[MemberRecord] = []
    skipped: list[str] = []
    try:
        for member in iter_tarball_xml(archive):
            record = _record(member.name, member.content)
            (records.append(record) if record else skipped.append(member.name))
    except ExtractionError as exc:
        raise LegalTimeInputError(f"unreadable archive {archive.name}: {exc}") from exc
    names = [r.name for r in records]
    if len(set(names)) != len(names):
        raise LegalTimeInputError(f"duplicate member names in {archive.name}")
    return records, sorted(skipped)


def _other_names(archive: Path) -> tuple[str, ...]:
    """#1181: the regular members the XML reader passes over (no .xml suffix), by name only;
    nothing is extracted. The R2 window refuses on any that looks like Lovtidend."""
    try:
        with tarfile.open(archive, mode="r:bz2") as tar:
            return tuple(sorted(m.name for m in tar if m.isfile() and not m.name.endswith(".xml")))
    except (tarfile.TarError, OSError) as exc:
        raise LegalTimeInputError(f"unreadable archive {archive.name}: {exc}") from exc


def index_archive(archive: Path, cache_dir: Path | None = None) -> ArchiveIndex:
    """Header index of every XML member, built once per archive digest."""
    if not archive.is_file():
        raise LegalTimeInputError(f"archive not found: {archive}")
    digest = file_sha256(archive)
    cache = _index_path(archive, cache_dir)
    cached = _cached_index(cache, digest)
    if cached is not None:
        return cached
    records, skipped = _scan(archive)
    index = ArchiveIndex(
        archive=archive.name, sha256=digest, index_version=INDEX_VERSION,
        members=tuple(records), skipped=tuple(skipped), others=_other_names(archive),
    )  # fmt: skip
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(index.model_dump_json(indent=1), encoding="utf-8")
    return index


def read_members(archive: Path, names: Iterable[str]) -> dict[str, Document]:
    """Parse exactly the named members in one pass; a name not found is an input error."""
    wanted = set(names)
    found: dict[str, Document] = {}
    for member in iter_tarball_xml(archive):
        if member.name in wanted:
            found[member.name] = parse_document(member.content, member.name)
    missing = wanted - set(found)
    if missing:
        raise LegalTimeInputError(f"members missing from {archive.name}: {sorted(missing)}")
    return found


def read_member_bytes(archive: Path, names: Iterable[str]) -> dict[str, bytes]:
    """The raw bytes of exactly the named members in one pass; a name not found is an input
    error. The later of duplicate names wins, as in ``read_members``."""
    wanted = set(names)
    found = {m.name: m.content for m in iter_tarball_xml(archive) if m.name in wanted}
    missing = wanted - set(found)
    if missing:
        raise LegalTimeInputError(f"members missing from {archive.name}: {sorted(missing)}")
    return found


def _is_law(record: MemberRecord) -> bool:
    return record.refid.startswith("lov/")


def _amender_names(index: ArchiveIndex, act: str) -> list[str]:
    return [
        m.name
        for m in index.members
        if _is_law(m) and m.refid != act and act in m.changes_to_documents
    ]


def _title_document(record: MemberRecord) -> Document:
    """A header-only stand-in so the decision test runs on the index, not the bytes."""
    title = record.title.replace("&", "&amp;").replace("<", "&lt;")
    listed = "".join(f"<li>{refid}</li>" for refid in record.changes_to_documents)
    body = (
        f'<html><body><header><dl><dd class="refid">{record.refid}</dd>'
        f'<dd class="title">{title}</dd><dd class="changesToDocuments"><ul>{listed}</ul></dd>'
        "</dl></header><main/></body></html>"
    )
    return parse_document(body.encode(), record.name)


def _decision_names(index: ArchiveIndex, laws: set[str]) -> list[str]:
    decisions = []
    for member in index.members:
        if member.refid.startswith("forskrift/"):
            stand_in = _title_document(member)
            # Titles name one law; a decision commencing several lists them all as changed, so the
            # list is the superset read here and the body block titles decide at resolution time.
            touched = set(member.changes_to_documents)
            if any(is_decision_for(stand_in, law) or law in touched for law in laws):
                decisions.append(member.name)
    return decisions


def _baseline(indexed: Indexed, act: str) -> tuple[Path, str]:
    """The one enacting member of the act; two claimants are refused, never chosen between."""
    found = [
        (path, m.name) for path, index in indexed for m in index.members
        if m.refid == act and _is_law(m)
    ]  # fmt: skip
    if len(found) > 1:
        raise LegalTimeInputError(f"several enacting members claim {act}: {sorted(found)}")
    if not found:
        raise LegalTimeInputError(f"no enacting member for {act} in the given archives")
    return found[0]


def _ordered(documents: Iterable[Document]) -> tuple[Document, ...]:
    return tuple(sorted(documents, key=lambda d: (d.header.published_at or datetime.min, d.member)))


Wanted = dict[Path, tuple[list[str], list[str], list[str]]]


def _wanted(indexed: Indexed, act: str) -> Wanted:
    """Per archive: the amender, decision and chained (#1109) member names."""
    amenders = {path: _amender_names(index, act) for path, index in indexed}
    laws = {act} | {
        m.refid for path, index in indexed for m in index.members if m.name in amenders[path]
    }
    reached = _chain_refids(indexed, act)
    return {
        path: (
            amenders[path],
            _decision_names(index, laws),
            [m.name for m in index.members if _is_law(m) and m.refid in reached],
        )
        for path, index in indexed
    }


def _read_evidence(
    wanted: Wanted, baseline: tuple[Path, str]
) -> tuple[tuple[list[Document], list[Document], list[Document]], Document]:
    """Read every wanted member archive by archive, in one pass each; the act's text only from
    its own archive.

    Member paths are archive-local, so the enacting member is read from the
    archive that claims it and never looked up across the others.
    """
    roles: tuple[list[Document], list[Document], list[Document]] = ([], [], [])
    base = read_members(baseline[0], {*chain.from_iterable(wanted[baseline[0]]), baseline[1]})
    for path, names in wanted.items():
        every = set(chain.from_iterable(names))
        documents = base if path == baseline[0] else read_members(path, every)
        for found, role in zip(roles, names, strict=True):
            found.extend(documents[n] for n in role)
    return roles, base[baseline[1]]


def collect(
    act: str,
    archives: list[Path],
    cache_dir: Path | None = None,
    approved: tuple[ApprovedIdentity, ...] = APPROVED,
) -> Evidence:
    """Everything the archives hold about ``act``: its text, its amenders, their decisions.
    ``approved`` is the R2 evidence allowlist, the owner's ``APPROVED`` unless a test gives one."""
    indexed: Indexed = [(path, index_archive(path, cache_dir)) for path in archives]
    baseline = _baseline(indexed, act)
    (amenders, decisions, chained), enacting = _read_evidence(_wanted(indexed, act), baseline)
    hosts, host_decisions = _host_evidence(indexed, amenders)
    amended = {act} | {op.act for a in amenders for op in interpret(a).operations if op.act}
    retitled = _retitlings(indexed)
    titles = short_titles(indexed, amended, retitled)
    return Evidence(
        act=act, archives=tuple(i for _, i in indexed), baseline=enacting,
        amenders=_ordered(amenders), decisions=_ordered(decisions),
        hosts=_ordered(hosts), host_decisions=_ordered(host_decisions),
        titles=titles, dated_titles=dated_titles(indexed, titles, retitled, approved),
        chained=_ordered(chained),
    )  # fmt: skip


def short_titles(
    indexed: Indexed, acts: set[str], retitled: dict[str, list[str]] | None = None
) -> tuple[ShortTitle, ...]:
    """#1134: each act's short title from the pinned Lovtidend archives alone, the same way for
    every act, whichever act is replayed; an uncertain title is left out with its reason."""
    retitled = _retitlings(indexed) if retitled is None else retitled
    unreadable = [name for _, index in indexed for name in index.skipped]
    return tuple(
        title_of(act, _claims(indexed, act), unreadable, retitled.get(act, []))
        for act in sorted(acts)
    )


def dated_titles(
    indexed: Indexed,
    titles: Iterable[ShortTitle],
    retitled: dict[str, list[str]],
    approved: Iterable[ApprovedIdentity] = APPROVED,
) -> tuple[DatedTitle, ...]:
    """#1134 R2: each owner-approved identity of an act without a pinned enacting member, with
    its verification, every pinned intro naming the act and every pinned law that may retitle it."""
    untitled = {t.act for t in titles if t.refusal == NO_MEMBER}
    entries = [a for a in approved if a.act in untitled]
    clauses, cited = _identity_reads(indexed, entries)
    pinned = {m.name: (m.sha256, m.published_at) for _, i in indexed for m in i.members}
    unreadable = _unseen_blockers(indexed)
    return tuple(
        _dated(
            a,
            (clauses.get(a.act, []), _contradictions(cited, a), *_window(indexed, a)),
            pinned,
            [*_retitle_blockers(pinned, retitled.get(a.act, [])), *unreadable],
        )
        for a in sorted(entries, key=lambda a: (a.act, a.decision, a.member))
    )


_LOVTIDEND_LIKE = re.compile(r"(?:\./)*lti/", re.I)


def _unseen_blockers(indexed: Indexed) -> list[Blocker]:
    """#1181: every member the window cannot see: any unreadable member, whatever its type or
    path, and every member that looks like Lovtidend (``lti/``, ``./lti/``, ``LTI/``) but is not
    named canonically (``lti/….xml``). Each blocks unless its path's day proves it published
    after the decision."""
    found: list[Blocker] = []
    for _, index in indexed:
        odd = [*index.others, *(m.name for m in index.members if not _canonical(m.name))]
        odd = [n for n in odd if _LOVTIDEND_LIKE.match(n)]
        found += [Blocker(member=n, day=member_day(n), reason=UNREADABLE) for n in index.skipped]
        found += [Blocker(member=n, day=member_day(n), reason=NONCANONICAL) for n in odd]
    return found


def _canonical(name: str) -> bool:
    return name.startswith("lti/") and name.endswith(".xml")


def _dated(
    approval: ApprovedIdentity,
    read: tuple[list[IdentityClause], list[Citation], tuple[tuple[str, str], ...], int],
    pinned: dict[str, tuple[str, str | None]],
    blockers: list[Blocker],
) -> DatedTitle:
    clauses, contradictions, observed, unscanned = read
    evidence, check = verified(approval, pinned.get(approval.member), clauses)
    check = check or window_mismatch(approval, observed)
    return DatedTitle(
        act=approval.act, approval=approval, evidence=evidence, check=check,
        clauses=tuple(clauses), blockers=tuple(blockers), contradictions=tuple(contradictions),
        unscanned=unscanned,
    )  # fmt: skip


_Read = list[tuple[ArchiveIndex, Document, str]]


def _identity_reads(
    indexed: Indexed, entries: list[ApprovedIdentity]
) -> tuple[dict[str, list[IdentityClause]], _Read]:
    """In one pass per archive: act → its qualifying intros (only from pinned Lovtidend laws
    whose header lists it), and every pinned law that may be published in an entry's window."""
    acts = {a.act for a in entries}
    found: dict[str, list[IdentityClause]] = {}
    windowed: _Read = []
    for path, index in indexed:
        names = [m.name for m in index.members if _cites(m, acts) or _windowed(m, entries)]
        raw = read_member_bytes(path, names) if names else {}
        for name in sorted(raw):
            document = parse_document(raw[name], name)
            for act in sorted(acts & set(document.header.changes_to_documents)):
                found.setdefault(act, []).extend(_clauses_of(document, act, index))
            windowed.append((index, document, member_text(raw[name])))
    return found, windowed


def window_members(indexed: Indexed, approval: ApprovedIdentity) -> tuple[tuple[str, str], ...]:
    """#1179, #1180: every pinned Lovtidend member (``lti/…``) that may be published in the
    approval's window, whatever its refid or path shape, with its sha256, sorted: what its
    manifest must equal. No law filter decides what the manifest sees."""
    return tuple(
        sorted(
            (m.name, m.sha256)
            for _, i in indexed
            for m in i.members
            if m.name.startswith("lti/") and _within(_stamp_day(m.published_at), approval)
        )
    )


def _window(
    indexed: Indexed, approval: ApprovedIdentity
) -> tuple[tuple[tuple[str, str], ...], int]:
    """The observed window, and how many of its members the scan does not read: regulations
    and anything else that is not a Lovtidend law, pinned by their bytes only (#1180)."""
    observed = window_members(indexed, approval)
    scanned = {m.name for _, i in indexed for m in i.members if _windowed(m, [approval])}
    return observed, sum(1 for member, _ in observed if member not in scanned)


def _windowed(record: MemberRecord, entries: list[ApprovedIdentity]) -> bool:
    """A pinned Lovtidend law that may be published from an entry's evidence to its target."""
    if not (_is_law(record) and is_lovtidend_law(record.name)):
        return False
    day = _stamp_day(record.published_at)
    return any(_within(day, a) for a in entries)


def _within(day: date | None, approval: ApprovedIdentity) -> bool:
    last = target_day(approval)
    return day is None or (last is not None and approval.published <= day <= last)


def _contradictions(read: _Read, approval: ApprovedIdentity) -> list[Citation]:
    """Every finding of ``contradictions_in`` in the full text of a read law: the laws that may
    fall in the window and those listing the act; the reading keeps the window."""
    return [
        Citation(
            member=document.member,
            member_sha256=document.sha256,
            published=document.header.published_at,
            name=name,
            text_sha256=digest,
        )
        for _, document, text in read
        for name, digest in contradictions_in(text, approval.act, approval.name)
    ]


def _cites(record: MemberRecord, acts: set[str]) -> bool:
    listed = acts & set(record.changes_to_documents)
    return bool(listed) and _is_law(record) and is_lovtidend_law(record.name)


def _clauses_of(document: Document, act: str, index: ArchiveIndex) -> list[IdentityClause]:
    published = document.header.published_at  # None stays: an undated intro refuses, never drops
    return [
        IdentityClause(
            member=document.member,
            member_sha256=document.sha256,
            archive=index.archive,
            archive_sha256=index.sha256,
            published=published,
            name=name,
            clause_sha256=digest,
        )
        for name, digest in intro_names(document, act)
    ]


def _retitle_blockers(
    pinned: dict[str, tuple[str, str | None]], members: list[str]
) -> list[Blocker]:
    """Each law that retitles the act, dated by its publication; undated when it carries none."""
    return [
        Blocker(member=name, day=_stamp_day(pinned.get(name, ("", None))[1]), reason=RETITLES)
        for name in sorted(members)
    ]


def _stamp_day(stamp: str | None) -> date | None:
    return datetime.fromisoformat(stamp).date() if stamp else None


def _claims(indexed: Indexed, act: str) -> list[Claim]:
    """Every Lovtidend law member whose header is the act's; gjeldende-lover's never counts."""
    return [
        Claim(member=m.name, member_sha256=m.sha256, archive=i.archive, archive_sha256=i.sha256,
              title=m.title)
        for _, i in indexed
        for m in i.members
        if m.refid == act and _is_law(m) and is_lovtidend_law(m.name)
    ]  # fmt: skip


def _retitlings(indexed: Indexed) -> dict[str, list[str]]:
    """Act → every pinned Lovtidend law member whose sentences change that act's title."""
    found: dict[str, list[str]] = {}
    for path, index in indexed:
        names = [m.name for m in index.members if m.retitles and _is_law(m)]
        names = [name for name in names if is_lovtidend_law(name)]
        documents = read_members(path, names) if names else {}
        for name in sorted(documents):
            for act in retitled_acts(documents[name]):
                found.setdefault(act, []).append(name)
    return found


def _host_evidence(
    indexed: Indexed, amenders: list[Document]
) -> tuple[list[Document], list[Document]]:
    """#893: each nested-amendment host's enacting member (when in reach) and its decisions."""
    nests = [n for a in amenders for n in nesting(a, interpret(a)).nests]
    refids = {n.host_act for n in nests if n.host_act and n.problem is None}  # a refusal reads none
    hosts: list[Document] = []
    decisions: list[Document] = []
    for path, index in indexed:
        enacting = [m.name for m in index.members if m.refid in refids and _is_law(m)]
        names = _decision_names(index, refids) if refids else []
        documents = read_members(path, {*enacting, *names})
        hosts.extend(documents[n] for n in enacting)
        decisions.extend(documents[n] for n in names)
    return hosts, decisions


def _chain_refids(indexed: Indexed, act: str) -> set[str]:
    """#1109: every law reached from the act's amenders through header lists, at any depth.

    A law listing the act is an amender and is read as one; the act itself is never reached.
    """
    laws = [m for _, index in indexed for m in index.members if _is_law(m)]
    seen = {act} | {m.refid for m in laws if act in m.changes_to_documents}
    level, reached = seen - {act}, set()
    while level:
        level = {
            m.refid
            for m in laws
            if m.refid not in seen and not level.isdisjoint(m.changes_to_documents)
        }
        seen |= level
        reached |= level
    return reached


def load_oracle(archive: Path, act: str) -> Document:
    """The consolidated member of ``act`` from a gjeldende-lover archive."""
    for member in iter_tarball_xml(archive):
        try:
            document = parse_document(member.content, member.name)
        except LegalTimeDocumentError:
            continue
        if document.header.refid == act:
            return document
    raise LegalTimeInputError(f"no consolidated member for {act} in {archive.name}")


def pins(archives: Iterable[Path]) -> list[dict[str, object]]:
    """Filename, size and sha256 of each input: the identity a report is reproducible from."""
    return [
        {"filename": p.name, "size_bytes": p.stat().st_size, "sha256": file_sha256(p)}
        for p in archives
    ]


def dump_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True)
