"""#1106 option B, an experiment OFF by default: an amendment of an amendment, one level deep.

``lov/2024-06-21-47`` (M) part V: "I lov 29. april 2022 nr. 26 om endringer i grenseloven,
utlendingsloven og politiregisterloven (…) skal utlendingsloven ny § 9 a i del I lyde:". Lov
2022-04-29-26 (L) inserts utlendingsloven § 9 a ("Ny § 9 a skal lyde:"). M part V took effect
2025-09-19 and L's § 9 a on 2025-10-12 (``forskrift/2025-09-19-1876``), so the legislature changed
a text not yet in force. With ``LOVSPOR_LEGALTIME_AMENDED_AMENDMENTS=1``, L's instruction is
replayed with M's wording at L's own date, only when the address names L, a part of L, the act
and one whole section, when exactly one instruction of L matches, and when M's proven date is
strictly before L's proven date. Anything else leaves #1107's act-level problem in place. The
markup is synthetic; the sentence shapes are the archive's.
"""

from datetime import date
from hashlib import sha256

import pytest

from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.run import REPLAY_VERSION, build_report, events_for, state_at
from lovspor.legaltime.silence import AMENDMENT
from tests.unit.test_legaltime_893_nested_timing import _doc, _future, _header, _ledd, _p, _part
from tests.unit.test_legaltime_1106_amending_law import BASE

ACT = "lov/2008-05-15-35"
L_REFID, L_MEMBER = "lov/2022-04-29-26", "lti/2022/nl-20220429-026.xml"
M_REFID, M_MEMBER = "lov/2024-06-21-47", "lti/2024/nl-20240621-047.xml"
DEEPER = "lov/2025-06-20-85"
SWITCH = "LOVSPOR_LEGALTIME_AMENDED_AMENDMENTS"
OWN_INTRO = "I lov 15. mai 2008 nr. 35 om utlendingers adgang til riket og deres opphold her"
L_TITLE = "I lov 29. april 2022 nr. 26 om endringer i grenseloven, utlendingsloven og politiregisterloven (etablering av systemer for inn- og utreise mv.)"  # noqa: E501
CHAIN = f"{L_TITLE} skal utlendingsloven ny § 9 a i del I lyde:"
OLD = "Forordning (EU) 2018/1240 gjelder som lov."
NEW = "Forordning (EU) 2018/1240, som endret ved forordning (EU) 2021/1152, gjelder som lov."
KONGEN = "Loven gjelder fra den tiden Kongen bestemmer."
STRAKS = "Loven trer i kraft straks."
DIRECT = (_p(f"{OWN_INTRO} skal § 1 lyde:"), _future("§1", "Formål", "Loven gjelder fortsatt."))


def _law(refid: str, member: str, changes: tuple[str, ...], clause: str, *parts: tuple) -> Document:
    labels = ("I", "II", "III", "IV", "V")[: len(parts) + 1]
    chunks = (*parts, (_p(clause),))
    body = "".join(_part(n, *nodes) for n, nodes in zip(labels, chunks, strict=True))
    published = "-".join(refid.split("/")[1].split("-")[:3])
    header = _header(refid, published, f"{published} 12:00", "Lov om endringer", changes)
    return _doc(member, header, body)


def _l(clause: str = KONGEN) -> Document:
    inserts = (_p(f"{OWN_INTRO} gjøres følgende endringer:"), _p("Ny § 9 a skal lyde:"))
    return _law(L_REFID, L_MEMBER, (ACT,), clause, (*inserts, _future("§9a", "ETIAS", OLD)))


def _m(*chained: tuple, clause: str = STRAKS, refid: str = M_REFID) -> Document:
    return _law(refid, M_MEMBER, (ACT, L_REFID), clause, DIRECT, *chained)


def _chained(address: str = CHAIN, key: str = "§9a") -> tuple:
    return (_p(address), _future(key, "ETIAS", NEW))


def _decision(when: date, refid: str = L_REFID) -> Document:
    """``forskrift/2025-09-19-1876`` in the shape of a full commencement decision."""
    title = "Ikraftsetting av lov 29. april 2022 nr. 26 om endringer i grenseloven mv."
    stated = f"{when.day}. {MONTHS[when.month - 1]} {when.year}"
    header = _header("forskrift/2025-09-19-1876", when.isoformat(), "2025-09-19 14:45", title,
                     (refid,))  # fmt: skip
    return _doc("lti/2025/sf-20250919-1876.xml", header, _p(f"Loven trer i kraft {stated}."))


MONTHS = ("januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september",
          "oktober", "november", "desember")  # fmt: skip
L_IN_FORCE = _decision(date(2025, 10, 12))


def _evidence(*amenders: Document, decisions: tuple[Document, ...] = (L_IN_FORCE,)) -> Evidence:
    return Evidence(act=ACT, archives=(), baseline=BASE, amenders=amenders, decisions=decisions)


def _owed(text: str, part: str = "II", member: str = M_MEMBER, refid: str = M_REFID) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()
    return f"{refid}#{part}:0: {AMENDMENT} ({member}; quote sha256 {digest})"


def _at(evidence: Evidence, at: date) -> tuple[tuple[str, ...], str | None]:
    """(act-level problems, § 9 a's first ledd text) at ``at``."""
    state = state_at(evidence, events_for(evidence), at)
    section = [p for p in state.provisions if p.key == "§9a"]
    return state.act_level_problems, section[0].ledd[0].text if section else None


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SWITCH, "1")


AFTER = date(2025, 10, 12)


# ------------------------------------------------------------------------------------ positive


@pytest.mark.usefixtures("on")
def test_an_amendment_in_force_before_the_amended_part_is_replayed_with_its_wording() -> None:
    problems, text = _at(_evidence(_l(), _m(_chained())), AFTER)
    assert problems == ()
    assert text == NEW


@pytest.mark.usefixtures("on")
def test_the_reworded_instruction_keeps_its_own_date() -> None:
    evidence = _evidence(_l(), _m(_chained()))
    assert _at(evidence, date(2025, 10, 11)) == ((), None)
    assert _at(evidence, date(2024, 6, 21)) == ((), None)


@pytest.mark.usefixtures("on")
def test_the_report_names_the_experiment_and_both_proofs() -> None:
    report = build_report(_evidence(_l(), _m(_chained())), [AFTER], None, [])
    assert report["replay_version"] == f"{REPLAY_VERSION}+amended-amendments-1"
    digest = sha256(CHAIN.encode("utf-8")).hexdigest()
    target = f"{L_REFID}#0:I:1.0"
    assert report["amended_amendments"] == {
        "applied": [
            {"source": f"{M_REFID}#II:0", "target": target, "member": M_MEMBER,
             "quote_sha256": digest}
        ],
        "refused": [],
    }  # fmt: skip
    event = next(e for e in report["events"] if e["operation"]["id"] == target)
    assert [p["refid"] for p in event["timing"]["proofs"]] == [
        "forskrift/2025-09-19-1876",
        M_REFID,
    ]
    assert event["timing"]["effective"] == "2025-10-12"


# ------------------------------------------------------------------------------- mode off


def test_off_by_default_nothing_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SWITCH, raising=False)
    evidence = _evidence(_l(), _m(_chained()))
    assert _at(evidence, AFTER) == ((_owed(CHAIN),), OLD)
    report = build_report(evidence, [AFTER], None, [])
    assert report["replay_version"] == REPLAY_VERSION
    assert "amended_amendments" not in report


def test_only_exactly_one_switches_it_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SWITCH, "true")
    assert _at(_evidence(_l(), _m(_chained())), AFTER) == ((_owed(CHAIN),), OLD)


# ------------------------------------------------------------------------------- negatives


def _refused(evidence: Evidence) -> list[dict[str, str]]:
    refused: list[dict[str, str]] = build_report(evidence, [AFTER], None, [])["amended_amendments"][
        "refused"
    ]
    return refused


@pytest.mark.usefixtures("on")
def test_an_amendment_taking_effect_after_the_amended_part_is_refused() -> None:
    evidence = _evidence(_l(), _m(_chained()), decisions=(_decision(date(2023, 1, 1)),))
    assert _at(evidence, AFTER) == ((_owed(CHAIN),), OLD)
    assert _refused(evidence) == [
        {
            "source": f"{M_REFID}#II:0",
            "reason": "the amending instruction does not take effect strictly before the "
            "amended one",
        }
    ]


@pytest.mark.usefixtures("on")
def test_an_amendment_taking_effect_the_same_day_is_refused() -> None:
    evidence = _evidence(_l(), _m(_chained()), decisions=(_decision(date(2024, 6, 21)),))
    assert _at(evidence, AFTER) == ((_owed(CHAIN),), OLD)


@pytest.mark.usefixtures("on")
def test_an_amended_part_without_a_proven_date_is_refused() -> None:
    evidence = _evidence(_l(), _m(_chained()), decisions=())
    problems, text = _at(evidence, AFTER)
    assert problems == (_owed(CHAIN),)
    assert text is None
    assert _refused(evidence)[0]["reason"] == "the amended instruction's commencement is not proven"


@pytest.mark.usefixtures("on")
def test_an_amendment_without_a_proven_date_is_refused() -> None:
    evidence = _evidence(_l(), _m(_chained(), clause=KONGEN))
    assert _at(evidence, AFTER) == ((_owed(CHAIN),), OLD)
    reason = "the amending instruction's commencement is not proven"
    assert _refused(evidence)[0]["reason"] == reason


@pytest.mark.usefixtures("on")
def test_a_chain_two_levels_deep_is_refused() -> None:
    deeper_address = "I lov 21. juni 2024 nr. 47 om endringer i grenseloven skal del V lyde:"
    deeper = _law(DEEPER, "lti/2025/nl-20250620-085.xml", (ACT, M_REFID), STRAKS,
                  (_p(deeper_address), _ledd("Ny tekst.")))  # fmt: skip
    evidence = _evidence(_l(), _m(_chained()), deeper)
    problems, text = _at(evidence, AFTER)
    assert _owed(CHAIN) in problems
    assert text == OLD
    reason = "the amending law is itself amended (deeper than one level)"
    assert {"source": f"{M_REFID}#II:0", "reason": reason} in _refused(evidence)


@pytest.mark.usefixtures("on")
@pytest.mark.parametrize(
    ("address", "key", "reason"),
    [
        (f"{L_TITLE} skal utlendingsloven ny § 9 b i del I lyde:", "§9b",
         "not exactly one instruction of the amended law for that section"),
        (f"{L_TITLE} skal utlendingsloven ny § 9 a i del II lyde:", "§9a",
         "the instruction found is not a whole-section instruction in the named part"),
        (f"{L_TITLE} skal utlendingsloven ny § 9 a første ledd i del I lyde:", "§9a",
         "address changes a unit below the section"),
        (f"{L_TITLE} skal utlendingsloven ny § 9 a lyde:", "§9a",
         "address names no single part of the amended law"),
        (f"{L_TITLE} skal utlendingsloven ny § 9 a i del I lyde:", "§9b",
         "no whole-provision wording for the named section"),
    ],
)  # fmt: skip
def test_an_address_naming_a_different_or_no_single_instruction_is_refused(
    address: str, key: str, reason: str
) -> None:
    evidence = _evidence(_l(), _m(_chained(address, key)))
    problems, text = _at(evidence, AFTER)
    assert _owed(address) in problems
    assert text == OLD
    assert _refused(evidence) == [{"source": f"{M_REFID}#II:0", "reason": reason}]


@pytest.mark.usefixtures("on")
def test_two_amendments_of_one_instruction_are_both_refused() -> None:
    evidence = _evidence(_l(), _m(_chained(), _chained()))
    problems, text = _at(evidence, AFTER)
    assert problems == (_owed(CHAIN), _owed(CHAIN, "III"))
    assert text == OLD
    reasons = {r["reason"] for r in _refused(evidence)}
    assert reasons == {"several instructions amend the same instruction"}


def test_a_payload_quoting_the_amended_law_only_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    quoting = (
        _p(f"{OWN_INTRO} skal § 9 lyde:"),
        _future("§9", "Visum", "Etter lov 29. april 2022 nr. 26 del I gjelder ny § 9 a."),
    )
    evidence = _evidence(_l(), _m(quoting))
    monkeypatch.delenv(SWITCH, raising=False)
    off = _at(evidence, AFTER), build_report(evidence, [AFTER], None, [])["states"]
    monkeypatch.setenv(SWITCH, "1")
    on = _at(evidence, AFTER), build_report(evidence, [AFTER], None, [])["states"]
    assert on == off
    assert _refused(evidence) == []
