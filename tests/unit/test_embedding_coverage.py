"""Coverage notices describe both excluded and stale indexed documents."""

from datetime import UTC, datetime

from lovspor.embeddings.coverage import coverage_notice
from lovspor.storage.manifest import Manifest, ManifestRecord


def _record(slug: str, *, status: str = "current", stale: bool = True) -> ManifestRecord:
    return ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        embedding_hash="b" * 64 if stale else "a" * 64,
        markdown_path=f"lover/{slug}.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime(2026, 12, 23, tzinfo=UTC),
        status=status,
        slug=slug,
        title=slug,
    )


def test_notice_combines_exclusions_and_only_current_stale_indexed_records() -> None:
    manifest = Manifest(
        generated_at=datetime(2026, 12, 23, tzinfo=UTC),
        documents={
            "stale": _record("stale"),
            "fresh": _record("fresh", stale=False),
            "not-indexed": _record("not-indexed"),
            "removed": _record("removed", status="removed"),
        },
    )

    notice = coverage_notice({"missing": 2, "corrupt": 1}, manifest, {"stale", "fresh", "removed"})

    assert notice is not None
    assert "coverage is incomplete" in notice
    assert "1 document(s) could not be read" in notice
    assert "2 document(s) have no embedding sidecar yet" in notice
    assert "1 document(s) are ranked by vectors of an earlier text" in notice
    assert "get_section and search_body read the current text" in notice


def test_no_notice_when_only_unindexed_or_removed_records_are_stale() -> None:
    manifest = Manifest(
        generated_at=datetime(2026, 12, 23, tzinfo=UTC),
        documents={
            "unindexed": _record("unindexed"),
            "removed": _record("removed", status="removed"),
            "fresh": _record("fresh", stale=False),
        },
    )

    assert coverage_notice({}, manifest, {"removed", "fresh"}) is None
