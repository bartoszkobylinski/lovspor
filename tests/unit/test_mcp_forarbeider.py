"""The published-forarbeider dataset the MCP tools read (#1311).

Every document here is rendered by the real publication path
(``tests/unit/forarbeider_mcp_fixtures.py``), so a change to the published
format that this reader does not follow fails here, not in production.
"""

from pathlib import Path

import pytest

from lovspor.errors import ForarbeiderCorpusError, ForarbeiderRequestError
from lovspor.forarbeider.publication_render import RIGHTS
from lovspor.mcp_forarbeider import BASIS, DATASET, ForarbeiderDataset
from lovspor.status_labels import AMENDED_ACT_REPEALED, NEW_ACT_REPEALED, NOT_ADOPTED
from tests.unit.forarbeider_mcp_fixtures import FIRST, publish, published, published_with, write

#: The completeness the simple path publishes for the invented Prop. 901 L (#1311, C11):
#: the annex part omitted whole. It is no field this reader knows, so it is a label.
COMPLETENESS = {
    "omissions": [
        {"part": f"{FIRST}-ch4", "location": "part", "reason": "rights", "characters": 39}
    ],
    "omitted_count": 1,
    "omitted_characters": 39,
    "main_text_characters": 156,
    "omitted_share": 0.25,
    "coverage_warning": False,
}

SECOND = "regjeringen-9000002"


def test_a_corpus_without_the_folder_lists_nothing(tmp_path: Path) -> None:
    listing = ForarbeiderDataset(tmp_path).list_forarbeider()
    assert listing["documents"] == []
    assert listing["unreadable"] == []
    assert listing["dataset"] == DATASET
    assert listing["basis"] == BASIS == "åndsverkloven § 14"
    assert "NOT enacted law" in listing["notice"]
    assert "NLOD" not in str(listing)


def test_a_corpus_without_the_folder_names_the_missing_document(tmp_path: Path) -> None:
    with pytest.raises(ForarbeiderCorpusError, match="no forarbeid is published"):
        ForarbeiderDataset(tmp_path).get_forarbeider(FIRST)


def test_a_corpus_without_the_folder_finds_nothing(tmp_path: Path) -> None:
    found = ForarbeiderDataset(tmp_path).search_forarbeider("lov", 20)
    assert found["results"] == []
    assert found["unreadable"] == []


def test_the_listing_reads_the_rendered_front_matter(tmp_path: Path) -> None:
    publish(tmp_path, SECOND, title="Andre proposisjon")
    publish(tmp_path)
    documents = ForarbeiderDataset(tmp_path).list_forarbeider()["documents"]
    assert [row["document_id"] for row in documents] == [FIRST, SECOND]
    first = documents[0]
    assert first["title"] == "Strukturell testproposisjon om et oppdiktet lovforslag"
    assert first["document_type"] == "prop-l"
    assert first["session"] == "2099-2100"
    assert first["proposition_number"] == 901
    assert first["source_url"].startswith("https://www.regjeringen.no/")
    assert len(first["version_id"]) == 64
    assert documents[1]["title"] == "Andre proposisjon"


def test_a_malformed_file_is_named_and_never_hides_the_rest(tmp_path: Path) -> None:
    publish(tmp_path)
    write(tmp_path, "regjeringen-1", b"no front matter\n")
    publish(tmp_path, "regjeringen-9100000")
    listing = ForarbeiderDataset(tmp_path).list_forarbeider()
    assert [row["document_id"] for row in listing["documents"]] == [FIRST, "regjeringen-9100000"]
    assert [row["file"] for row in listing["unreadable"]] == [
        "forarbeider/documents/regjeringen-1.md"
    ]
    assert "front matter" in listing["unreadable"][0]["reason"]


def test_a_file_named_for_another_document_is_unreadable(tmp_path: Path) -> None:
    write(tmp_path, SECOND, published(document_id=FIRST))
    listing = ForarbeiderDataset(tmp_path).list_forarbeider()
    assert listing["documents"] == []
    assert "document_id" in listing["unreadable"][0]["reason"]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('basis: "åndsverkloven § 14"', 'basis: "NLOD 2.0"'),
        ("source_license: null", 'source_license: "NLOD 2.0"'),
        ("normative: false", "normative: true"),
        ("d10_record_sha256: ", "d10_record: "),
    ],
)
def test_a_file_without_the_contracted_basis_or_provenance_is_never_served(
    tmp_path: Path, before: str, after: str
) -> None:
    text = published(document_id=FIRST).decode()
    assert before in text
    write(tmp_path, FIRST, text.replace(before, after, 1).encode())
    dataset = ForarbeiderDataset(tmp_path)
    assert dataset.list_forarbeider()["documents"] == []
    with pytest.raises(ForarbeiderCorpusError, match=FIRST):
        dataset.get_forarbeider(FIRST)


def test_a_document_carries_its_body_and_every_provenance_digest(tmp_path: Path) -> None:
    payload = published(document_id=FIRST)
    write(tmp_path, FIRST, payload)
    served = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST)
    front = served["front_matter"]
    assert front["basis"] == "åndsverkloven § 14"
    assert front["source_license"] is None
    for key in ("manifest_sha256", "decision_sha256", "d10_record_sha256"):
        assert len(front[key]) == 64
    assert len(front["source_sha256s"]) == 4
    assert front["publication_path"] == "simple/1"
    assert served["basis"] == BASIS
    assert RIGHTS in served["body"]
    assert payload.decode().endswith(served["body"])
    assert served["part"] is None
    assert "NLOD" not in str(served)


def test_a_document_outlines_its_parts(tmp_path: Path) -> None:
    publish(tmp_path)
    parts = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST)["parts"]
    # publication-render/2 (#1311, C11): the annex is a part holding only its rights marker.
    assert [part["part"] for part in parts] == [1, 2, 3, 4]
    assert parts[0]["heading"] == "Forslag til lov om a"
    assert parts[1]["source_url"].endswith("?ch=2")


def test_one_part_is_served_alone(tmp_path: Path) -> None:
    publish(tmp_path)
    served = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST, 2)
    assert served["part"] == 2
    assert served["body"].startswith("Source: <https://")
    assert "Tekst i kapittel 2." in served["body"]
    assert "kapittel 1" not in served["body"]
    assert "kapittel 3" not in served["body"]
    assert served["front_matter"]["basis"] == BASIS


@pytest.mark.parametrize("part", [0, 5, -1])
def test_a_part_the_document_does_not_have_is_refused(tmp_path: Path, part: int) -> None:
    publish(tmp_path)
    with pytest.raises(ForarbeiderRequestError, match="parts 1-4"):
        ForarbeiderDataset(tmp_path).get_forarbeider(FIRST, part)


def test_an_unknown_document_names_the_published_ones(tmp_path: Path) -> None:
    publish(tmp_path)
    with pytest.raises(ForarbeiderCorpusError, match=FIRST):
        ForarbeiderDataset(tmp_path).get_forarbeider("regjeringen-1")


@pytest.mark.parametrize("document_id", ["../manifest", "a/b", "", "Regjeringen-1", "x.md"])
def test_an_id_that_cannot_name_a_document_is_refused(tmp_path: Path, document_id: str) -> None:
    with pytest.raises(ForarbeiderRequestError, match="document_id"):
        ForarbeiderDataset(tmp_path).get_forarbeider(document_id)


def test_a_symlinked_document_is_unreadable(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_bytes(published(document_id=FIRST))
    folder = tmp_path / "forarbeider" / "documents"
    folder.mkdir(parents=True)
    (folder / f"{FIRST}.md").symlink_to(outside)
    dataset = ForarbeiderDataset(tmp_path)
    assert dataset.list_forarbeider()["unreadable"][0]["reason"] == "not a regular file"
    with pytest.raises(ForarbeiderCorpusError, match="not a regular file"):
        dataset.get_forarbeider(FIRST)


def test_search_counts_matches_and_names_the_part(tmp_path: Path) -> None:
    publish(tmp_path)
    publish(tmp_path, SECOND, title="Annen")
    found = ForarbeiderDataset(tmp_path).search_forarbeider("KAPITTEL 2", 20)
    assert [hit["document_id"] for hit in found["results"]] == [FIRST, SECOND]
    hit = found["results"][0]
    assert hit["match_count"] == 1
    assert hit["part"] == 2
    assert hit["source_url"].endswith("?ch=2")
    assert "Tekst i kapittel 2." in hit["snippet"]
    assert found["basis"] == BASIS


def test_search_matches_the_text_not_its_markdown_escapes(tmp_path: Path) -> None:
    publish(tmp_path, title="Lov om [klammer] & tegn")
    found = ForarbeiderDataset(tmp_path).search_forarbeider("[klammer] & tegn", 20)
    assert found["results"][0]["snippet"].count("\\") == 0
    assert found["results"][0]["part"] is None


def test_search_is_bounded_and_reports_unreadable_files(tmp_path: Path) -> None:
    publish(tmp_path)
    publish(tmp_path, SECOND)
    write(tmp_path, "regjeringen-1", b"---\nbroken\n---\n")
    found = ForarbeiderDataset(tmp_path).search_forarbeider("kapittel", 1)
    assert len(found["results"]) == 1
    assert found["unreadable"][0]["file"].endswith("regjeringen-1.md")


def test_a_blank_query_finds_nothing(tmp_path: Path) -> None:
    publish(tmp_path)
    assert ForarbeiderDataset(tmp_path).search_forarbeider("   ", 20)["results"] == []


@pytest.mark.parametrize("limit", [-1, 101])
def test_a_limit_out_of_range_is_refused(tmp_path: Path, limit: int) -> None:
    with pytest.raises(ForarbeiderRequestError, match="limit"):
        ForarbeiderDataset(tmp_path).search_forarbeider("lov", limit)


def test_a_folder_that_cannot_be_listed_is_a_corpus_error(tmp_path: Path) -> None:
    publish(tmp_path)
    folder = tmp_path / "forarbeider" / "documents"
    folder.chmod(0o000)
    try:
        with pytest.raises(ForarbeiderCorpusError, match="cannot be listed"):
            ForarbeiderDataset(tmp_path).list_forarbeider()
    finally:
        folder.chmod(0o755)


def test_the_published_bytes_are_the_simple_path_s_own(tmp_path: Path) -> None:
    assert published_with({}) == published(document_id=FIRST)


def test_the_earlier_assessment_digest_name_is_served_as_published(tmp_path: Path) -> None:
    earlier = {"d10_assessment_text_sha256": None, "d10_assessment_sha256": "c" * 64}
    write(tmp_path, FIRST, published_with(earlier))
    served = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST)
    assert served["front_matter"]["d10_assessment_sha256"] == "c" * 64
    assert "d10_assessment_text_sha256" not in served["front_matter"]
    assert served["labels"] == {"completeness": COMPLETENESS}


def test_a_file_without_any_assessment_digest_is_unreadable(tmp_path: Path) -> None:
    write(tmp_path, FIRST, published_with({"d10_assessment_text_sha256": None}))
    listing = ForarbeiderDataset(tmp_path).list_forarbeider()
    assert listing["documents"] == []
    assert "no D10 assessment digest" in listing["unreadable"][0]["reason"]


def test_a_field_this_reader_does_not_know_is_passed_through_as_a_label(tmp_path: Path) -> None:
    label = {"historical": True, "repealed_act": "lov-2000-01-01-1", "repealed_on": "2020-01-01"}
    write(tmp_path, FIRST, published_with(label))
    row = ForarbeiderDataset(tmp_path).list_forarbeider()["documents"][0]
    assert row["labels"] == {**label, "completeness": COMPLETENESS}
    served = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST)
    assert served["labels"] == {**label, "completeness": COMPLETENESS}
    assert served["front_matter"]["repealed_on"] == "2020-01-01"
    hit = ForarbeiderDataset(tmp_path).search_forarbeider("kapittel 1", 20)["results"][0]
    assert hit["labels"] == {**label, "completeness": COMPLETENESS}


def test_search_ranks_by_match_count_before_document_id(tmp_path: Path) -> None:
    publish(tmp_path)
    payload = published(document_id=SECOND)
    assert b"Tekst i kapittel 2." in payload
    write(
        tmp_path,
        SECOND,
        payload.replace(b"Tekst i kapittel 2.", b"Tekst i kapittel 2. kapittel 2."),
    )
    results = ForarbeiderDataset(tmp_path).search_forarbeider("kapittel 2")["results"]
    assert [(hit["document_id"], hit["match_count"]) for hit in results] == [
        (SECOND, 2),
        (FIRST, 1),
    ]


def test_search_zero_limit_still_reports_unreadable_files(tmp_path: Path) -> None:
    publish(tmp_path)
    write(tmp_path, "regjeringen-1", b"\xff")
    result = ForarbeiderDataset(tmp_path).search_forarbeider("kapittel", 0)
    assert result["results"] == []
    assert [item["file"] for item in result["unreadable"]] == [
        "forarbeider/documents/regjeringen-1.md"
    ]
    listing = ForarbeiderDataset(tmp_path).list_forarbeider()
    assert [row["document_id"] for row in listing["documents"]] == [FIRST]
    with pytest.raises(ForarbeiderCorpusError, match="regjeringen-1"):
        ForarbeiderDataset(tmp_path).get_forarbeider("regjeringen-1")


MARKED = {"historical_repealed_act": "LOV-1999-01-01-9", "historical_repealed_on": "2025-09-15"}
REPEAL = {"act": "LOV-1999-01-01-9", "on": "15.09.2025"}
LABEL = AMENDED_ACT_REPEALED.format(**REPEAL)
LABELLED = [
    pytest.param(MARKED, LABEL, id="amended-act-repealed"),
    pytest.param(
        {**MARKED, "historical_proposal": "new_act"},
        NEW_ACT_REPEALED.format(**REPEAL),
        id="new-act-repealed",
    ),
    pytest.param({"historical_outcome": "not_adopted"}, NOT_ADOPTED, id="not-adopted"),
]


@pytest.mark.parametrize(("fields", "label"), LABELLED)
def test_every_answer_states_the_label_before_the_text(
    tmp_path: Path, fields: dict[str, object], label: str
) -> None:
    write(tmp_path, FIRST, published_with(fields))
    dataset = ForarbeiderDataset(tmp_path)
    row = dataset.list_forarbeider()["documents"][0]
    hit = dataset.search_forarbeider("kapittel 2", 20)["results"][0]
    for answer in (row, hit):
        assert next(iter(answer.items())) == ("historical_label", label)
    for part in (None, 1, 2, 3):
        served = dataset.get_forarbeider(FIRST, part)
        assert served["historical_label"] == label
        keys = list(served)
        assert keys.index("historical_label") < keys.index("title") < keys.index("body")
        assert f"> {label}\n\n" in served["body"].split("Source: <https://")[0]


def test_an_unmarked_document_says_so_in_the_listing_and_in_search(tmp_path: Path) -> None:
    publish(tmp_path)
    dataset = ForarbeiderDataset(tmp_path)
    assert dataset.list_forarbeider()["documents"][0]["historical_label"] is None
    hits = dataset.search_forarbeider("kapittel 2", 20)["results"]
    assert [hit["historical_label"] for hit in hits] == [None]


@pytest.mark.parametrize("replacement", ["", "> Historisk dokument: noe annet.\n"])
def test_a_marked_document_without_a_known_label_is_never_served(
    tmp_path: Path, replacement: str
) -> None:
    payload = published_with(MARKED).decode()
    write(tmp_path, FIRST, payload.replace(f"> {LABEL}\n", replacement).encode())
    publish(tmp_path, SECOND)
    dataset = ForarbeiderDataset(tmp_path)
    listing = dataset.list_forarbeider()
    assert [row["document_id"] for row in listing["documents"]] == [SECOND]
    assert "no known status label" in listing["unreadable"][0]["reason"]
    search = dataset.search_forarbeider("kapittel 2")
    assert [hit["document_id"] for hit in search["results"]] == [SECOND]
    assert search["unreadable"] == listing["unreadable"]
    with pytest.raises(ForarbeiderCorpusError, match="no known status label"):
        dataset.get_forarbeider(FIRST)


def test_a_label_quoted_only_in_a_part_does_not_make_a_marked_document_servable(
    tmp_path: Path,
) -> None:
    payload = published_with(MARKED).decode().replace(f"> {LABEL}\n", "")
    payload = payload.replace("Tekst i kapittel 2.", f"> {LABEL}")
    write(tmp_path, FIRST, payload.encode())
    dataset = ForarbeiderDataset(tmp_path)
    assert dataset.list_forarbeider()["documents"] == []
    with pytest.raises(ForarbeiderCorpusError, match="no known status label"):
        dataset.get_forarbeider(FIRST, 2)


def test_every_answer_tells_the_client_to_repeat_the_label(tmp_path: Path) -> None:
    notice = ForarbeiderDataset(tmp_path).list_forarbeider()["notice"]
    assert "historical_label" in notice
    assert "repeat it" in notice


@pytest.mark.parametrize("part", [None, 1, 3])
def test_a_marked_document_names_its_published_historical_label(
    tmp_path: Path, part: int | None
) -> None:
    payload = published_with(MARKED)
    assert f"\n> {LABEL}\n" in payload.decode()
    write(tmp_path, FIRST, payload)
    served = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST, part)
    assert served["historical_label"] == LABEL
    assert served["labels"] == {**MARKED, "completeness": COMPLETENESS}


def test_a_part_opens_with_the_label_and_then_its_published_slice(tmp_path: Path) -> None:
    write(tmp_path, FIRST, published_with(MARKED))
    served = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST, 2)
    assert served["body"].startswith(f"> {LABEL}\n\nSource: <https://")
    assert served["body"].count("Historisk dokument") == 1
    whole = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST)
    assert f"> {LABEL}" in whole["body"]


@pytest.mark.parametrize("part", [None, 2])
def test_an_unmarked_document_has_no_historical_label(tmp_path: Path, part: int | None) -> None:
    publish(tmp_path)
    served = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST, part)
    assert served["historical_label"] is None


def test_body_text_quoting_the_label_is_not_the_document_label(tmp_path: Path) -> None:
    payload = published(document_id=FIRST)
    assert b"Tekst i kapittel 2." in payload
    quoted = payload.replace(b"Tekst i kapittel 2.", f"> {LABEL}".encode())
    write(tmp_path, FIRST, quoted)
    assert ForarbeiderDataset(tmp_path).get_forarbeider(FIRST)["historical_label"] is None


@pytest.mark.parametrize("marked", [False, True])
def test_quoted_part_label_does_not_change_metadata_or_published_slices(
    tmp_path: Path, marked: bool
) -> None:
    payload = published_with(MARKED if marked else {}, document_id=FIRST)
    quoted_label = "Historisk dokument: Et sitat i teksten."
    assert b"Tekst i kapittel 2." in payload
    payload = payload.replace(b"Tekst i kapittel 2.", f"> {quoted_label}".encode())
    path = write(tmp_path, FIRST, payload)
    dataset = ForarbeiderDataset(tmp_path)

    whole = dataset.get_forarbeider(FIRST)
    expected_label = LABEL if marked else None
    assert whole["historical_label"] == expected_label
    assert whole["body"] == payload.decode().split("\n---\n", 1)[1].lstrip("\n")
    slices = whole["body"].split("Source: <https://")
    assert len(slices) == 5
    for part in (1, 2, 3, 4):
        served = dataset.get_forarbeider(FIRST, part)
        assert served["historical_label"] == expected_label
        expected_slice = "Source: <https://" + slices[part]
        if part < 4:
            expected_slice = expected_slice.removesuffix("\n")
        opening = f"> {LABEL}\n\n" if marked else ""
        assert served["body"] == opening + expected_slice
    assert f"> {quoted_label}" in dataset.get_forarbeider(FIRST, 2)["body"]
    assert path.read_bytes() == payload
