"""#1311 decision B: attachments are published as references only, never as content.

Synthetic pages only (the invented Prop. 901 L); attachment bytes are invented.
The D10 binding is the stand-in of ``test_forarbeider_simple_publish``.
"""

import hashlib
import json

import pytest

from lovspor.forarbeider.document_extract import extract_document
from lovspor.forarbeider.errors import RefusalReason
from lovspor.forarbeider.legal_assessment import _coverage
from lovspor.forarbeider.policy_evaluation import (
    REFERENCE_ONLY,
    REFERENCE_RULE,
    evaluate_policy_v2,
)
from lovspor.forarbeider.publication_render import render_published
from lovspor.forarbeider.simple_publish import check_publishable, render
from lovspor.forarbeider.version_manifest import Evidence
from lovspor.forarbeider.version_release_models import PolicyReference
from lovspor.mcp_forarbeider import _parse, _row
from tests.unit.forarbeider_version_support import (
    ASSETS,
    PDF,
    PDF_URL,
    capture,
    evidence,
    landing,
    pages,
    with_body,
)
from tests.unit.test_forarbeider_legal_assessment import assessment
from tests.unit.test_forarbeider_legal_assessment import policy_v2 as bound_policy
from tests.unit.test_forarbeider_policy_evaluation import renamed
from tests.unit.test_forarbeider_policy_v2 import policy_v2
from tests.unit.test_forarbeider_simple_publish import (
    DOCUMENT,
    RECORD,
    binding,
    clean_evidence,
    fake,
    refused_with,
    staged,
)

HOST = "https://www.regjeringen.no"
SECOND_URL = ASSETS + "/vedlegg/vedlegg-2.pdf"
THIRD_URL = ASSETS + "/vedlegg/vedlegg-3.pdf"
#: render_published of clean_evidence() with PROVENANCE and its completeness, under
#: publication-render/2 (#1311, owner decision 2026-12-15: the annex part is now a marker
#: and the front matter carries completeness); decision B itself moved no byte.
GOLDEN_SHA256 = "175d2cff0633d4e80a988358171bd3799d2a46766755bb1cdd9ab9414dc65855"
PROVENANCE: dict[str, object] = {"publication_path": "simple/1", "source_sha256s": ["b" * 64]}
POLICY = PolicyReference(policy_id="p", policy_version=1, policy_sha256="f" * 64)


def link(url: str, text: str) -> str:
    return f'<a href="{url.removeprefix(HOST)}">{text}</a>'


def attached(links: dict[int, str], *urls: str) -> Evidence:
    """Clean evidence whose chapters hold ``links`` (by chapter), every URL captured."""
    given = [
        with_body(n, f"<p>Se {links[n]}.</p>") if n in links else pages(n)[0] for n in (1, 2, 3, 4)
    ]
    caught = tuple(capture(url, PDF + url.encode()) for url in urls)
    return evidence([renamed(page) for page in given], renamed(landing()), caught)


def published(source: Evidence) -> str:
    return render(check_publishable(staged(source), RECORD, fake(binding(source)))).decode()


def front(text: str) -> dict[str, object]:
    block = text.split("---\n")[1]
    pairs = (line.partition(": ") for line in block.strip().split("\n"))
    return {key: json.loads(value) for key, _, value in pairs}


# --- the decision -----------------------------------------------------------------


def test_a_captured_attachment_is_allowed_as_a_reference_only() -> None:
    decision = evaluate_policy_v2(attached({2: link(PDF_URL, "Høring")}, PDF_URL), policy_v2())
    (item,) = decision.attachments
    assert (item.decision, item.rule, item.reasons) == ("allow", REFERENCE_RULE, (REFERENCE_ONLY,))
    assert decision.document.blockers == ()


def test_an_uncaptured_attachment_is_still_denied() -> None:
    decision = evaluate_policy_v2(attached({2: link(PDF_URL, "Høring")}), policy_v2())
    (item,) = decision.attachments
    assert (item.decision, item.rule) == ("deny", "attachment:attachment")
    assert "attachments_deny:1" in decision.document.blockers


def test_an_embedded_figure_is_still_denied() -> None:
    source = attached({2: '<img src="/bilde/figur.png">'})
    (item,) = evaluate_policy_v2(source, policy_v2()).attachments
    assert item.decision == "deny"
    assert "third_party_work_never_cleared" in item.reasons


def test_a_reference_only_attachment_needs_no_d10_coverage() -> None:
    source = attached({2: link(PDF_URL, "Høring")}, PDF_URL)
    chosen = bound_policy("a" * 64)
    decision = evaluate_policy_v2(source, chosen)
    found = _coverage(source, chosen, decision, assessment())
    assert not [reason for reason in found if "attachment" in reason]
    content = decision.attachments[0].model_copy(update={"rule": "attachment:attachment"})
    with_content = decision.model_copy(update={"attachments": (content,)})
    found = _coverage(source, chosen, with_content, assessment())
    assert "legal_assessment_attachment_not_covered:attachment" in found


# --- the bytes --------------------------------------------------------------------


def test_a_document_without_attachments_renders_as_before() -> None:
    source = clean_evidence()
    checked = check_publishable(staged(source), RECORD, fake(binding(source)))
    given = {**PROVENANCE, "completeness": checked.completeness.model_dump(mode="json")}
    rendered = render_published(checked.extraction, "a" * 64, POLICY, given)
    assert hashlib.sha256(rendered).hexdigest() == GOLDEN_SHA256
    assert "Vedlegg" not in published(clean_evidence())
    assert "attachments" not in front(published(clean_evidence()))


def test_one_attachment_is_listed_after_the_main_text_with_its_link() -> None:
    text = published(attached({2: link(PDF_URL, "Høringsnotat")}, PDF_URL))
    assert text.endswith(f"\n\n## Vedlegg\n\n1. [Høringsnotat](<{PDF_URL}>)\n")
    assert front(text)["attachments"] == [{"number": 1, "title": "Høringsnotat", "url": PDF_URL}]
    assert "invented attachment" not in text


def test_several_attachments_are_numbered_in_reading_order() -> None:
    links = {2: link(THIRD_URL, "Først") + link(PDF_URL, "Igjen"), 3: link(SECOND_URL, "Sist")}
    text = published(
        attached({**links, 1: link(PDF_URL, "Tidligst")}, PDF_URL, SECOND_URL, THIRD_URL)
    )
    assert text.split("## Vedlegg\n\n")[1] == (
        f"1. [Tidligst](<{PDF_URL}>)\n2. [Først](<{THIRD_URL}>)\n3. [Sist](<{SECOND_URL}>)\n"
    )
    assert [item["number"] for item in front(text)["attachments"]] == [1, 2, 3]  # type: ignore[union-attr,index]


def test_a_title_with_markup_is_escaped() -> None:
    title = "*Vedlegg* [1] &lt;b&gt;x&lt;/b&gt; _a_ `c` #"
    text = published(attached({2: link(PDF_URL, title)}, PDF_URL))
    expected = r"\*Vedlegg\* \[1\] \<b\>x\</b\> \_a\_ \`c\` \#"
    assert text.endswith(f"1. [{expected}](<{PDF_URL}>)\n")
    assert front(text)["attachments"][0]["title"] == "*Vedlegg* [1] <b>x</b> _a_ `c` #"  # type: ignore[index]


def test_a_missing_title_becomes_vedlegg_n_with_its_link() -> None:
    text = published(attached({2: link(PDF_URL, " ") + link(SECOND_URL, "")}, PDF_URL, SECOND_URL))
    assert text.endswith(f"1. [Vedlegg 1](<{PDF_URL}>)\n2. [Vedlegg 2](<{SECOND_URL}>)\n")
    assert front(text)["attachments"][1] == {"number": 2, "title": None, "url": SECOND_URL}  # type: ignore[index]


def test_an_attachment_outside_regjeringen_is_refused() -> None:
    url = "https://example.invalid/vedlegg.pdf"
    source = attached({2: f'<a href="{url}">Utenfor</a>'}, url)
    with refused_with(RefusalReason.RENDER_UNSAFE):
        published(source)


def test_an_unsafe_title_is_refused() -> None:
    source = attached({2: link(PDF_URL, "Vedlegg " + chr(0x202E) + "1")}, PDF_URL)
    with refused_with(RefusalReason.RENDER_UNSAFE):
        published(source)


@pytest.mark.parametrize("given", [[{"number": 0, "title": None, "url": PDF_URL}], "x", [{}]])
def test_an_unreadable_attachment_list_is_refused(given: object) -> None:
    extraction = extract_document(clean_evidence().pages)
    with refused_with(RefusalReason.RENDER_UNSAFE):
        render_published(extraction, "a" * 64, POLICY, {"attachments": given})


def test_the_vedlegg_section_is_deterministic() -> None:
    source = attached({2: link(PDF_URL, "A"), 3: link(SECOND_URL, "B")}, PDF_URL, SECOND_URL)
    assert published(source) == published(source)


def test_mcp_serves_the_attachment_list_as_a_label() -> None:
    text = published(attached({2: link(PDF_URL, "Høringsnotat")}, PDF_URL))
    served = _parse(DOCUMENT, text.encode())
    expected = [{"number": 1, "title": "Høringsnotat", "url": PDF_URL}]
    assert _row(served)["labels"]["attachments"] == expected


@pytest.mark.parametrize(
    ("payloads", "reason"),
    [
        ((b"not a supported attachment",), "attachment_unsupported"),
        ((PDF, PDF + b"changed"), "attachment_capture_conflicting"),
    ],
)
def test_v2_reference_rule_does_not_clear_unsafe_capture(
    payloads: tuple[bytes, ...], reason: str
) -> None:
    source = attached({2: link(PDF_URL, "Vedlegg")})
    source = source._replace(captures=tuple(capture(PDF_URL, payload) for payload in payloads))
    decision = evaluate_policy_v2(source, policy_v2())
    (item,) = decision.attachments
    assert (item.decision, item.rule) == ("deny", "attachment:attachment")
    assert reason in item.reasons
    assert "attachments_deny:1" in decision.document.blockers


def test_first_reference_title_collapses_whitespace_even_when_repeated() -> None:
    source = attached(
        {2: link(PDF_URL, " Første  <em>tittel</em> \n her "), 3: link(PDF_URL, "Senere")},
        PDF_URL,
    )
    text = published(source)
    assert text.endswith(f"1. [Første tittel her](<{PDF_URL}>)\n")
    assert front(text)["attachments"] == [
        {"number": 1, "title": "Første tittel her", "url": PDF_URL}
    ]
