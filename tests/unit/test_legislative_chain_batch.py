"""One-pass Lovtidend reader and the Besl. O. header reader (#610 study of the 52).

Every Lovdata document here is synthetic in the real header shape: raw Lovdata
XML is never committed.
"""

import io
import tarfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from lovspor.errors import ExtractionError, ParseError
from lovspor.legislative_chain import (
    LovtidendMember,
    cited_odelsting_decisions,
    parse_law_publication,
    read_lovtidend_member,
    read_lovtidend_members,
)
from lovspor.stortinget_case_source import LawDecision


def _document(law_id: str, misc: str) -> bytes:
    slug = law_id.removeprefix("LOV-")
    return (
        '<html lang="no"><head><title>T</title></head><body>'
        '<header class="documentHeader"><dl>'
        f'<dd class="legacyID">{law_id}</dd><dd class="dokid">LTI/lov/{slug}</dd>'
        f'<dd class="miscInformation">{misc}</dd><dd class="refid">lov/{slug}</dd>'
        "</dl></header><main>Lovvedtak 99 (2021-2022)</main></body></html>"
    ).encode()


def _archive(path: Path, members: dict[str, bytes], *, directories: bool = False) -> Path:
    with tarfile.open(path, "w:bz2") as tar:
        if directories:
            info = tarfile.TarInfo("lti/2026/nl-20260206-003.xml")
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
        for name, body in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return path


def _member(law_id: str, misc: str) -> LovtidendMember:
    body = _document(law_id, misc)
    return LovtidendMember(law_id, "lti/x.xml", body, sha256(body).hexdigest())


def test_one_pass_returns_every_requested_act_and_only_those(tmp_path: Path) -> None:
    first = _document("LOV-2026-02-06-3", "Lovvedtak 22 (2025\u20132026).")
    second = _document("LOV-2026-06-23-74", "Lovvedtak 81 (2025\u20132026).")
    archive = _archive(
        tmp_path / "a.tar.bz2",
        {
            "lti/2026/nl-20260206-003.xml": first,
            "lti/2026/nl-20260623-074.xml": second,
            "lti/2026/nl-20260206-030.xml": b"other act",
            "lti/2026/sf-20260206-0003.xml": first,
        },
    )
    found = read_lovtidend_members(
        archive, ["LOV-2026-02-06-3", "LOV-2026-06-23-74", "LOV-2026-01-01-9"]
    )
    assert list(found) == ["LOV-2026-02-06-3", "LOV-2026-06-23-74", "LOV-2026-01-01-9"]
    assert [m.name for m in found["LOV-2026-02-06-3"]] == [
        "lti/2026/nl-20260206-003.xml",
        "lti/2026/sf-20260206-0003.xml",
    ]
    assert found["LOV-2026-06-23-74"] == (
        LovtidendMember(
            "LOV-2026-06-23-74",
            "lti/2026/nl-20260623-074.xml",
            second,
            sha256(second).hexdigest(),
        ),
    )
    assert found["LOV-2026-01-01-9"] == ()
    assert list(tmp_path.iterdir()) == [archive]


def test_batch_agrees_with_the_single_reader(tmp_path: Path) -> None:
    body = _document("LOV-2012-01-20-7", "Lovvedtak 28 (2011\u20132012).")
    archive = _archive(
        tmp_path / "a.tar.bz2", {"lti/2012/nl-20120120-007.xml": body}, directories=True
    )
    (batch,) = read_lovtidend_members(archive, ["LOV-2012-01-20-7"])["LOV-2012-01-20-7"]
    assert batch == read_lovtidend_member(archive, "LOV-2012-01-20-7")


def test_directory_entry_is_never_a_member(tmp_path: Path) -> None:
    archive = _archive(tmp_path / "a.tar.bz2", {}, directories=True)
    assert read_lovtidend_members(archive, ["LOV-2026-02-06-3"]) == {"LOV-2026-02-06-3": ()}


def test_batch_refuses_unreadable_archive(tmp_path: Path) -> None:
    archive = tmp_path / "broken.tar.bz2"
    archive.write_bytes(b"not a bzip2 tar")
    with pytest.raises(ExtractionError, match="^Unreadable Lovtidend archive: broken.tar.bz2$"):
        read_lovtidend_members(archive, ["LOV-2026-02-06-3"])


def test_batch_keeps_the_member_byte_limit(tmp_path: Path) -> None:
    archive = _archive(tmp_path / "a.tar.bz2", {"lti/2026/nl-20260206-003.xml": b"x" * 2_000_001})
    with pytest.raises(ExtractionError, match="exceeds byte limit"):
        read_lovtidend_members(archive, ["LOV-2026-02-06-3"])


def test_batch_refuses_a_malformed_law_id(tmp_path: Path) -> None:
    archive = _archive(tmp_path / "a.tar.bz2", {})
    with pytest.raises(ParseError, match="Not a Lovdata law identity"):
        read_lovtidend_members(archive, ["LOV-2026-02-06-03"])


def test_besl_o_header_is_read_and_lovvedtak_reader_stays_empty() -> None:
    member = _member(
        "LOV-2009-06-19-107",
        "Ot.prp.nr.63 (2008\u20132009), Innst.O.nr.71 (2008\u20132009) og "
        "Besl.O.nr.87 (2008\u20132009). Odels- og lagtingsvedtak hhv. 26. mai og 4. juni 2009.",
    )
    assert cited_odelsting_decisions(member) == (LawDecision("2008-2009", 87),)
    assert parse_law_publication(member).lovvedtak == ()


@pytest.mark.parametrize(
    ("misc", "expected"),
    [
        ("Besl. O. nr. 5 (2005-2006)", (LawDecision("2005-2006", 5),)),
        ("besl.o. nr 12 ( 2006 - 2007 )", (LawDecision("2006-2007", 12),)),
        ("Besl.O.nr.87 (2008-2010)", ()),
        ("Besl.L.nr.4 (2008-2009)", ()),
        ("Lovvedtak 28 (2011-2012)", ()),
        (
            "Besl.O.nr.9 (2008-2009) og Besl.O.nr.3 (2008-2009)",
            (LawDecision("2008-2009", 3), LawDecision("2008-2009", 9)),
        ),
    ],
)
def test_besl_o_citation_shapes(misc: str, expected: tuple[LawDecision, ...]) -> None:
    assert cited_odelsting_decisions(_member("LOV-2009-06-19-107", misc)) == expected


def test_besl_o_reader_keeps_the_identity_check() -> None:
    member = _member("LOV-2009-06-19-107", "Besl.O.nr.87 (2008-2009)")
    wrong = LovtidendMember("LOV-2009-06-19-108", member.name, member.body, member.sha256)
    with pytest.raises(ParseError, match="identity mismatch"):
        cited_odelsting_decisions(wrong)


def test_besl_o_reader_ignores_statute_text_and_deduplicates_header_citations() -> None:
    member = _member(
        "LOV-2009-06-19-107",
        "Besl.O.nr.87 (2008-2009), Besl. O. nr. 87 (2008–2009)",  # noqa: RUF001
    )
    body = member.body.replace(
        b"<main>Lovvedtak 99 (2021-2022)</main>",
        b"<main>Besl.O.nr.12 (2007-2008)</main>",
    )
    member = LovtidendMember(member.law_id, member.name, body, sha256(body).hexdigest())
    assert cited_odelsting_decisions(member) == (LawDecision("2008-2009", 87),)


def test_batch_keeps_duplicate_member_names_as_separate_claims(tmp_path: Path) -> None:
    archive = tmp_path / "duplicates.tar.bz2"
    name = "lti/2026/nl-20260206-003.xml"
    bodies = [b"first capture", b"second capture"]
    with tarfile.open(archive, "w:bz2") as tar:
        for body in bodies:
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))

    found = read_lovtidend_members(archive, iter(["LOV-2026-02-06-3"]))

    assert found == {
        "LOV-2026-02-06-3": tuple(
            LovtidendMember("LOV-2026-02-06-3", name, body, sha256(body).hexdigest())
            for body in bodies
        )
    }


def test_batch_ignores_links_and_traversal_members(tmp_path: Path) -> None:
    archive = tmp_path / "unsafe.tar.bz2"
    name = "lti/2026/nl-20260206-003.xml"
    with tarfile.open(archive, "w:bz2") as tar:
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = "../../outside.xml"
            tar.addfile(info)
        for unsafe in (f"../{name}", f"/{name}", "lti/2026/../../nl-20260206-003.xml"):
            info = tarfile.TarInfo(unsafe)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))

    assert read_lovtidend_members(archive, ["LOV-2026-02-06-3"]) == {"LOV-2026-02-06-3": ()}
    assert list(tmp_path.iterdir()) == [archive]


def test_batch_accepts_member_at_the_byte_limit(tmp_path: Path) -> None:
    body = b"x" * 2_000_000
    name = "lti/2026/nl-20260206-003.xml"
    archive = _archive(tmp_path / "boundary.tar.bz2", {name: body})

    assert read_lovtidend_members(archive, ["LOV-2026-02-06-3"]) == {
        "LOV-2026-02-06-3": (
            LovtidendMember("LOV-2026-02-06-3", name, body, sha256(body).hexdigest()),
        )
    }


def test_batch_empty_archive_keeps_requested_acts(tmp_path: Path) -> None:
    archive = _archive(tmp_path / "empty.tar.bz2", {})
    assert read_lovtidend_members(archive, ["LOV-2026-02-06-3"]) == {"LOV-2026-02-06-3": ()}


@pytest.mark.parametrize("mode", ["w", "w:gz"])
def test_batch_refuses_archives_without_bzip2_compression(tmp_path: Path, mode: str) -> None:
    archive = tmp_path / "wrong.tar.bz2"
    with tarfile.open(archive, mode):
        pass
    with pytest.raises(ExtractionError, match="^Unreadable Lovtidend archive: wrong.tar.bz2$"):
        read_lovtidend_members(archive, ["LOV-2026-02-06-3"])


def test_batch_opens_archive_once_and_reads_only_requested_members(tmp_path: Path) -> None:
    first = "LOV-2026-02-06-3"
    second = "LOV-2026-06-23-74"
    names = ["lti/2026/nl-20260206-003.xml", "lti/2026/nl-20260623-074.xml"]
    archive = _archive(
        tmp_path / "batch.tar.bz2",
        {
            names[0]: b"first",
            "lti/2026/nl-20260206-004.xml": b"x" * 2_000_001,
            names[1]: b"second",
        },
    )
    with tarfile.open(archive, "r:bz2") as tar:  # noqa: SIM117
        with (
            patch("lovspor.legislative_chain.tarfile.open", return_value=tar) as opened,
            patch.object(tar, "extractfile", wraps=tar.extractfile) as read,
            patch.object(tar, "extract") as extract,
            patch.object(tar, "extractall") as extractall,
        ):
            found = read_lovtidend_members(archive, iter([first, second, first]))
            opened.assert_called_once_with(archive, "r:bz2")
            assert [call.args[0].name for call in read.call_args_list] == names
            extract.assert_not_called()
            extractall.assert_not_called()
    assert {law: tuple(m.body for m in members) for law, members in found.items()} == {
        first: (b"first",),
        second: (b"second",),
    }
    assert list(tmp_path.iterdir()) == [archive]


# -- #1059: the prefix does not say which kind of document a member is ----------
# In the real avd. I archives (2026-11-29) 5 `sf-` members are acts (legacyID
# LOV-) and 1 `nl-` member is a regulation (FOR-); `sf-20080111-0002` is
# FOR-2008-01-11-2, the same date and number as the act LOV-2008-01-11-2.


def _regulation(for_id: str) -> bytes:
    slug = for_id.removeprefix("FOR-")
    return (
        '<html lang="no"><head><title>F</title></head><body>'
        '<header class="documentHeader"><dl>'
        f'<dd class="legacyID">{for_id}</dd><dd class="dokid">LTI/forskrift/{slug}</dd>'
        f'<dd class="miscInformation">Hjemmel: lov.</dd><dd class="refid">forskrift/{slug}</dd>'
        "</dl></header><main>Forskrift.</main></body></html>"
    ).encode()


def _collision(tmp_path: Path) -> tuple[Path, bytes]:
    act = _document(
        "LOV-2008-01-11-2", "Ot.prp.nr.1 (2007\u20132008), Besl.O.nr.9 (2007\u20132008)."
    )
    archive = _archive(
        tmp_path / "a.tar.bz2",
        {
            "lti/2008/nl-20080111-002.xml": act,
            "lti/2008/sf-20080111-0002.xml": _regulation("FOR-2008-01-11-2"),
        },
    )
    return archive, act


def test_a_regulation_of_the_same_date_and_number_is_not_the_act(tmp_path: Path) -> None:
    archive, act = _collision(tmp_path)
    found = read_lovtidend_members(archive, ["LOV-2008-01-11-2"])
    assert found["LOV-2008-01-11-2"] == (
        LovtidendMember(
            "LOV-2008-01-11-2", "lti/2008/nl-20080111-002.xml", act, sha256(act).hexdigest()
        ),
    )


def test_the_single_reader_also_skips_the_regulation(tmp_path: Path) -> None:
    archive, _ = _collision(tmp_path)
    member = read_lovtidend_member(archive, "LOV-2008-01-11-2")
    assert member is not None and member.name == "lti/2008/nl-20080111-002.xml"


def test_an_act_published_as_a_sf_member_is_still_found(tmp_path: Path) -> None:
    act = _document("LOV-2014-04-04-634", "Lovvedtak 1 (2013\u20132014).")
    archive = _archive(tmp_path / "a.tar.bz2", {"lti/2014/sf-20140404-0634.xml": act})
    found = read_lovtidend_members(archive, ["LOV-2014-04-04-634"])
    assert [m.name for m in found["LOV-2014-04-04-634"]] == ["lti/2014/sf-20140404-0634.xml"]


def test_a_regulation_under_a_nl_name_is_not_an_act(tmp_path: Path) -> None:
    archive = _archive(
        tmp_path / "a.tar.bz2", {"lti/2022/nl-20221021-085.xml": _regulation("FOR-2022-10-21-85")}
    )
    assert read_lovtidend_members(archive, ["LOV-2022-10-21-85"])["LOV-2022-10-21-85"] == ()
    assert read_lovtidend_member(archive, "LOV-2022-10-21-85") is None


def test_a_member_whose_header_cannot_be_read_stays_a_candidate(tmp_path: Path) -> None:
    """Fail closed: only a readable header naming another document removes a member."""
    archive, _ = _collision(tmp_path)
    with tarfile.open(archive, "r:bz2") as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar}  # type: ignore[union-attr]
    members["lti/2008/sf-20080111-0002.xml"] = b"not a document"
    archive = _archive(tmp_path / "b.tar.bz2", members)
    names = [
        m.name for m in read_lovtidend_members(archive, ["LOV-2008-01-11-2"])["LOV-2008-01-11-2"]
    ]
    assert names == ["lti/2008/nl-20080111-002.xml", "lti/2008/sf-20080111-0002.xml"]


def test_a_member_naming_another_act_stays_for_the_identity_check(tmp_path: Path) -> None:
    """Not a regulation: the mismatch must stay visible (study-52 reports it)."""
    other = _document("LOV-2012-01-27-8", "Lovvedtak 1 (2011\u20132012).")
    archive = _archive(tmp_path / "a.tar.bz2", {"lti/2012/nl-20120127-009.xml": other})
    found = read_lovtidend_members(archive, ["LOV-2012-01-27-9"])["LOV-2012-01-27-9"]
    assert [m.name for m in found] == ["lti/2012/nl-20120127-009.xml"]
    with pytest.raises(ParseError, match="identity mismatch"):
        parse_law_publication(found[0])


def test_a_readable_header_without_a_legacy_id_stays_a_candidate(tmp_path: Path) -> None:
    """Fail closed: a header that names no document is not evidence of another kind."""
    nameless = (
        b'<html lang="no"><head><title>T</title></head><body>'
        b'<header class="documentHeader"><dl><dd class="dokid">LTI/x</dd></dl></header>'
        b"<main>x</main></body></html>"
    )
    archive, act = _collision(tmp_path)
    with tarfile.open(archive, "r:bz2") as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar}  # type: ignore[union-attr]
    members["lti/2008/sf-20080111-0002.xml"] = nameless
    archive = _archive(tmp_path / "c.tar.bz2", members)
    found = read_lovtidend_members(archive, ["LOV-2008-01-11-2"])["LOV-2008-01-11-2"]
    assert [m.name for m in found] == [
        "lti/2008/nl-20080111-002.xml",
        "lti/2008/sf-20080111-0002.xml",
    ]
    assert found[0].body == act
