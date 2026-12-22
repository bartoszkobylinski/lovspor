"""A quotation proved by its announced wording, published and served (#1391, variant D).

Innst. 142 L (2024-2025) is the real served document; its utvalg quotation is said,
in a constructed variant, to be naturmangfoldloven § 5, and the announcement
staged for it holds the passage, so the quotation is proved by rule 2 only. The
operator path runs on the real Innst. 257 L with a constructed archive.
"""

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.innst_stage_commands import INNST_RULES_V2
from lovspor.forarbeider.policy_evaluation import parse_decision_v2
from lovspor.forarbeider.publication_policy import policy_text
from lovspor.forarbeider.quotation_announcement_models import (
    AnnouncedUnit,
    AnnouncementSources,
    announcements_text,
    parse_announcements,
)
from lovspor.forarbeider.quotation_models import sources_text
from lovspor.forarbeider.simple_publish import check_publishable, render
from lovspor.forarbeider.version_manifest import StortingetEvidence
from lovspor.mcp_forarbeider import ForarbeiderDataset
from lovspor.status_labels import origin_line
from tests.unit import test_forarbeider_innst_l_operator_path as operator_path
from tests.unit import test_forarbeider_innst_l_publish as innst
from tests.unit import test_forarbeider_simple_publish as simple
from tests.unit.forarbeider_mcp_fixtures import INNST_ID, write
from tests.unit.forarbeider_release_support import private
from tests.unit.test_forarbeider_innst_l_announcements import (
    NML,
    NML_LABEL,
    NML_MEMBER,
    fixture_members,
    packed,
)
from tests.unit.test_forarbeider_innst_l_fc5 import payload
from tests.unit.test_forarbeider_innst_l_fc6 import body
from tests.unit.test_forarbeider_innst_l_quotations import (
    ID,
    STATUTE_QUOTE,
    _cited_linked,
    _policy,
    checkout,
    sources,
    version,
)

LINKED = "inns-202425-142l"
QUOTED = f"stortinget-{LINKED}-ch4/region/25"
PASSAGE = (
    "En full informasjonstilgang kan bare sikres gjennom at en rekke offentlige organer får "
    "plikt til å utlevere dokumenter til kommisjonen, og til å bistå med å opplyse de sakene "
    "som kommisjonen undersøker."
)


def _said_to_be_statute() -> bytes:
    """Innst. 142 L with the utvalg quotation introduced as naturmangfoldloven § 5."""
    text, count = re.subn(
        r"og det vises til Prop\. 30 L \(2024\u20132025\), som skrev:",
        "og det vises til naturmangfoldloven § 5, som lyder:",
        _cited_linked().decode(),
    )
    assert count == 1
    return text.encode()


def _announcements() -> AnnouncementSources:
    unit = AnnouncedUnit(
        act_ref_id=NML,
        section="5",
        role="enacting",
        announcement=NML,
        member=NML_MEMBER,
        member_sha256="d" * 64,
        published_on=date(2009, 6, 19),
        text=f"§ 5. (konstruert)\nKonstruert første ledd. {PASSAGE}",
    )
    return AnnouncementSources(
        document_id=INNST_ID, archive_sha256="c" * 64, index_version="test", units=(unit,)
    )


def published(rules: Any = INNST_RULES_V2, announcements: bool = True) -> str:
    quoted = sources(version("nml-2017.md")).model_copy(update={"document_id": INNST_ID})
    staged_announcements = _announcements() if announcements else None
    source = StortingetEvidence(
        body(LINKED, _said_to_be_statute()),
        LINKED,
        innst.OFFICIAL_PDF,
        quoted,
        staged_announcements,
    )
    staged = innst.innst_staged(source, policy=innst.innst_policy(rights_rules=rules))._replace(
        quotations=sources_text(quoted).encode(),
        announcements=(
            None
            if staged_announcements is None
            else announcements_text(staged_announcements).encode()
        ),
    )
    checked = check_publishable(staged, innst.RECORD, innst.fake(innst.innst_binding(source)))
    return render(checked).decode()


def test_the_front_matter_carries_the_origin_proof_with_its_attribution() -> None:
    text = published()
    (proof,) = innst.front(text)["quotations"]
    assert proof["part"] == f"stortinget-{LINKED}-ch4"
    assert proof["location"] == QUOTED
    assert (proof["rule"], proof["kind"]) == ("verified-quotation/2", "statute_announcement")
    assert (proof["valid_on"], proof["in_force_claim"]) == (None, False)
    assert proof["attribution"] == {
        "source": "Norsk Lovtidend avd. I",
        "provider": "Lovdata",
        "licence": "NLOD 2.0",
    }
    fields = innst.front(text)
    assert (fields["basis"], fields["source_license"]) == ("åndsverkloven § 14", None)
    assert "Konstruert første ledd" not in text


def test_the_label_follows_the_quotation_outside_it() -> None:
    lines = innst.body_of(published()).split("\n")
    at = next(i for i, line in enumerate(lines) if "En full informasjonstilgang" in line)
    assert lines[at].startswith("> ")
    assert lines[at + 1 : at + 3] == ["", origin_line(NML_LABEL)]
    assert sum(line == origin_line(NML_LABEL) for line in lines) == 1


def test_a_quotation_proved_by_the_wording_in_force_carries_no_label() -> None:
    assert "Sitatets ordlyd" not in published(announcements=False)


def test_without_its_rule_in_the_policy_the_quotation_is_omitted_and_unlabelled() -> None:
    text = published(innst.innst_policy().rights_rules)
    assert "quotations" not in innst.front(text)
    assert "Sitatets ordlyd" not in text


def _served(tmp_path: Path, text: str | None = None) -> ForarbeiderDataset:
    write(tmp_path, INNST_ID, (text or published()).encode())
    return ForarbeiderDataset(tmp_path)


def test_every_answer_holding_the_quotation_holds_the_label(tmp_path: Path) -> None:
    served = _served(tmp_path)
    whole = served.get_forarbeider(INNST_ID)
    assert origin_line(NML_LABEL) in whole["body"]
    assert whole["labels"]["quotations"][0]["rule"] == "verified-quotation/2"
    parts = {p["part"] for p in whole["parts"]}
    holding = [
        n
        for n in sorted(parts)
        if "En full informasjonstilgang" in served.get_forarbeider(INNST_ID, n)["body"]
    ]
    assert holding and all(
        origin_line(NML_LABEL) in served.get_forarbeider(INNST_ID, n)["body"] for n in holding
    )
    (hit,) = served.search_forarbeider("full informasjonstilgang")["results"]
    assert hit["snippet"].endswith(f"\n\n{NML_LABEL}")
    assert hit["labels"]["quotations"] == whole["labels"]["quotations"]


def test_a_snippet_outside_the_quotation_carries_no_label(tmp_path: Path) -> None:
    (hit,) = _served(tmp_path).search_forarbeider("naturmangfoldloven § 5, som lyder")["results"]
    assert "Sitatets ordlyd" not in hit["snippet"]


@pytest.mark.parametrize("change", ["drop", "add"])
def test_a_file_whose_labels_do_not_match_its_proofs_is_refused(
    tmp_path: Path, change: str
) -> None:
    text = published() if change == "drop" else published(announcements=False)
    label = origin_line(NML_LABEL)
    if change == "drop":
        text = text.replace(f"\n\n{label}", "")
    else:
        text = text.replace("\nSource: ", f"\n{label}\n\nSource: ", 1)
    listing = _served(tmp_path, text).list_forarbeider()
    assert listing["documents"] == []
    assert "origin labels" in listing["unreadable"][0]["reason"]


# --- the operator's path -----------------------------------------------------------------


def test_the_operator_stages_the_announcements_and_the_decision_reads_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stage, quotations, announcements, decide, with supported commands only."""
    monkeypatch.setitem(
        operator_path.BODIES,
        f"doc-{ID}.xml",
        f"{operator_path.EXPORT}publikasjon?publikasjonid={ID}",
    )
    desk = operator_path.Desk(tmp_path / "desk")
    operator_path.stage(desk, ID)
    staged = desk.staged(ID)
    lovverk = checkout(tmp_path / "lovverk")
    said = desk.ops(
        "forarbeider-innst-quotations", "--staged", str(staged), "--lovverk", str(lovverk)
    )
    assert said.exit_code == 0, said.output
    pin = packed(tmp_path / "pins" / "lovtidend-avd1-2001-2025.tar.bz2", fixture_members())
    args = ["--archive", str(pin.archive), "--archive-sha256", pin.sha256]
    said = desk.ops(
        "forarbeider-innst-announcements", "--staged", str(staged), *args,
        "--cache", str(tmp_path / "cache"),
    )  # fmt: skip
    assert said.exit_code == 0, said.output
    assert "verified 11 spans (verified-quotation/1 10, verified-quotation/2 1)" in said.output
    written = staged / "announcements.json"
    assert written.stat().st_mode & 0o777 == 0o600
    assert parse_announcements(written.read_bytes()).archive_sha256 == pin.sha256
    chosen = private(tmp_path / "policy.json", policy_text(_policy(*INNST_RULES_V2)).encode())
    operator_path.decide(desk, ID, chosen)
    decision = parse_decision_v2((staged / "decision.json").read_bytes())
    decided = {e.entry_id: e.decision for e in decision.entries}
    assert {decided[i] for i in STATUTE_QUOTE} == {"allow"}
    section_5 = next(e for e in decision.entries if e.entry_id == f"stortinget-{ID}-ch3/region/27")
    assert section_5.reasons == ("rule_matched:verified_quotation", "privacy_review_required")


@pytest.mark.parametrize(
    ("archive", "sha", "expected"),
    [
        ("lovtidend-avd1-2026.tar.bz2", None, "only"),
        ("lovtidend-avd1-2001-2025.tar.bz2", "0" * 64, "is not"),
        ("lovtidend-avd1-2001-2025.tar.bz2", "not-a-digest", "archive sha256"),
    ],
)
def test_the_announcements_command_refuses_an_unpinned_archive(
    tmp_path: Path, archive: str, sha: str | None, expected: str
) -> None:
    desk = operator_path.Desk(tmp_path / "desk")
    operator_path.stage(desk, operator_path.LINKED)
    staged = desk.staged(operator_path.LINKED)
    quotations = sources().model_copy(update={"document_id": INNST_ID})
    private(staged / "quotations.json", sources_text(quotations).encode())
    pin = packed(tmp_path / "pins" / archive, fixture_members())
    said = desk.ops(
        "forarbeider-innst-announcements", "--staged", str(staged), "--archive",
        str(pin.archive), "--archive-sha256", sha or pin.sha256, "--cache", str(tmp_path / "c"),
    )  # fmt: skip
    assert said.exit_code == 1
    assert expected in said.output
    assert not (staged / "announcements.json").exists()


def test_the_announcements_command_needs_the_quotation_sources(tmp_path: Path) -> None:
    desk = operator_path.Desk(tmp_path / "desk")
    operator_path.stage(desk, operator_path.LINKED)
    pin = packed(tmp_path / "pins" / "lovtidend-avd1-2001-2025.tar.bz2", fixture_members())
    said = desk.ops(
        "forarbeider-innst-announcements", "--staged", str(desk.staged(operator_path.LINKED)),
        "--archive", str(pin.archive), "--archive-sha256", pin.sha256,
        "--cache", str(tmp_path / "c"),
    )  # fmt: skip
    assert said.exit_code == 1
    assert "stage quotations first" in said.output


def test_a_prop_never_takes_announcements() -> None:
    source = simple.clean_evidence()
    staged = simple.staged(source)._replace(
        announcements=announcements_text(_announcements()).encode()
    )
    with pytest.raises(ForarbeiderRefusedError, match="quotations:prop-l"):
        check_publishable(staged, simple.RECORD, simple.fake(simple.binding(source)))


def test_the_published_proof_is_json_in_one_front_matter_line() -> None:
    line = next(line for line in published().split("\n") if line.startswith("quotations: "))
    assert json.loads(line.removeprefix("quotations: "))[0]["member"] == NML_MEMBER
    assert payload(LINKED) != _said_to_be_statute()
