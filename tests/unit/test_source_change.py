"""Which nights are new law and which are a new source format (#679)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.errors import MassReembedError
from lovspor.settings import Settings
from lovspor.storage.manifest import Manifest, ManifestRecord
from lovspor.sync.document_io import frontmatter_context, render_full_document
from lovspor.sync.source_change import stop_on_format_change

_LAWS, _REGULATIONS = "gjeldende-lover", "gjeldende-sentrale-forskrifter"
_PUBLISHED_AT = datetime(2026, 12, 23, tzinfo=UTC)
_SOURCE = (
    '<html lang="nb"><body><header><dl><dt class="title">Tittel</dt>'
    '<dd class="title">Skatteloven</dd><dt class="ministry">Departement</dt>'
    '<dd class="ministry"><ul><li>Olje- og energidepartementet</li></ul></dd></dl></header>'
    '<main id="dokument"><h1>Skatteloven</h1>'
    '<article class="legalArticle"><h2 class="legalArticleHeader">'
    '<span class="legalArticleValue">§ 1</span>.</h2>'
    '<article class="legalP">Loven gjelder i 10 år.</article></article></main></body></html>'
)
_ROW = _SOURCE.replace("</dl>", '<dt class="eli">ELI</dt><dd class="eli">lov/1</dd></dl>')
_DEEPER = _SOURCE.replace("h2", "h3")
_TABLE = _SOURCE.replace(
    "Loven gjelder i 10 år.",
    "<table><tbody><tr><td>Loven gjelder</td><td>i 10 år.</td></tr></tbody></table>",
)
_WORD = _SOURCE.replace("gjelder i", "gjelder ikke i")
_FIGURE = _SOURCE.replace("10 år", "11 år")
_ORDER = _SOURCE.replace("Loven gjelder", "gjelder Loven")
_MINISTRY = _SOURCE.replace("Olje- og energidepartementet", "Energidepartementet")
_IN_FORCE = _SOURCE.replace(
    "</dl>", '<dt class="dateInForce">I kraft</dt><dd class="dateInForce">2027-01-01</dd></dl>'
)
_TITLE = _SOURCE.replace(
    '<dd class="title">Skatteloven</dd>', '<dd class="title">Lov om skatt</dd>'
)
_BROKEN = "<html"


@dataclass(frozen=True)
class _Doc:
    doc_id: str
    slug: str
    source_dataset: str
    xml_bytes: bytes
    xml_hash: str


def _record(name: str, dataset: str, status: str) -> ManifestRecord:
    return ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path=f"lover/{name}.md",
        source_dataset=dataset,
        last_seen=_PUBLISHED_AT,
        status=status,
        slug=name,
        title="Act",
    )


class _Corpus:
    """``laws`` and ``regulations`` published from ``_SOURCE``, and a night's source."""

    def __init__(self, root: Path, laws: int, regulations: int = 0, removed: int = 0) -> None:
        self.settings = Settings(data_dir=root / "data", lovverk_repo_path=root)
        self.records = {
            **{f"lov-{n}": _record(f"lov-{n}", _LAWS, "current") for n in range(laws)},
            **{f"sf-{n}": _record(f"sf-{n}", _REGULATIONS, "current") for n in range(regulations)},
            **{f"old-{n}": _record(f"old-{n}", _LAWS, "removed") for n in range(removed)},
        }
        (root / "lover").mkdir()
        for name in self.records:
            doc = self._doc(name, name, None)
            published = render_full_document(doc.xml_bytes, frontmatter_context(doc, _PUBLISHED_AT))
            (root / "lover" / f"{name}.md").write_text(published, encoding="utf-8")

    def _doc(self, name: str, slug: str, change: str | None) -> _Doc:
        dataset = self.records[name].source_dataset if name in self.records else _LAWS
        source, xml_hash = (_SOURCE, "a" * 64) if change is None else (change, "b" * 64)
        return _Doc(name, slug, dataset, source.encode(), xml_hash)

    def night(self, changes: dict[str, str], *, allow: bool = False, **moved: str) -> None:
        """The check on a source where ``changes`` hold another text and ``moved`` another slug."""
        upstream = [
            self._doc(name, moved.get(name.replace("-", "_"), name), changes.get(name))
            for name in {**self.records, **changes}
        ]
        manifest = Manifest(generated_at=_PUBLISHED_AT, documents=self.records)
        stop_on_format_change(self.settings, manifest, upstream, allow=allow)


def _some(source: str, count: int, of: str = "lov") -> dict[str, str]:
    return {f"{of}-{n}": source for n in range(count)}


# --- what one document did ---------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [_ROW, _DEEPER, _TABLE, _IN_FORCE, _TITLE],
    ids=["row", "heading", "table", "date", "title"],
)
def test_a_change_that_is_not_in_the_text_is_no_wave_of_new_law(
    tmp_path: Path, source: str
) -> None:
    """A field that Lovdata renames changes the header of every act that has it."""
    corpus = _Corpus(tmp_path, laws=100)

    corpus.night(_some(source, 2))
    with pytest.raises(MassReembedError, match="3 changed .* kept the words of their text"):
        corpus.night(_some(source, 3))


@pytest.mark.parametrize("source", [_WORD, _FIGURE, _ORDER], ids=["word", "figure", "order"])
def test_a_change_of_a_word_is_a_change_of_the_law(tmp_path: Path, source: str) -> None:
    corpus = _Corpus(tmp_path, laws=100)

    corpus.night(_some(source, 33))
    with pytest.raises(MassReembedError, match="34 changed .* have other words in the text"):
        corpus.night(_some(source, 34))


def test_a_ministry_is_renamed_in_all_its_acts_at_once(tmp_path: Path) -> None:
    """The largest stands in 791 regulations, and nothing else in them changes that night."""
    corpus = _Corpus(tmp_path, laws=100)

    corpus.night({**_some(_MINISTRY, 33), **{f"lov-{n}": _WORD for n in range(33, 66)}})
    with pytest.raises(MassReembedError, match="34 changed .* have another ministry"):
        corpus.night(_some(_MINISTRY, 34))


def test_the_share_of_a_ministry_is_one_of_its_dataset(tmp_path: Path) -> None:
    corpus = _Corpus(tmp_path, laws=100, regulations=300)

    with pytest.raises(MassReembedError, match="34 changed .* have another ministry"):
        corpus.night(_some(_MINISTRY, 34))


def test_every_ministry_of_an_act_is_read(tmp_path: Path) -> None:
    """144 current acts have more than one."""
    second = _SOURCE.replace("</li></ul>", "</li><li>Finansdepartementet</li></ul>")

    _Corpus(tmp_path, laws=100).night(_some(second, 33))


def test_an_act_with_new_words_and_another_ministry_counts_as_its_text(tmp_path: Path) -> None:
    both = _MINISTRY.replace("gjelder i", "gjelder ikke i")

    with pytest.raises(MassReembedError, match="34 changed .* have other words in the text"):
        _Corpus(tmp_path, laws=100).night(_some(both, 34))


def test_a_document_that_only_moves_keeps_its_words(tmp_path: Path) -> None:
    corpus = _Corpus(tmp_path, laws=100)

    corpus.night({}, lov_0="a", lov_1="b")
    with pytest.raises(MassReembedError, match="3 changed .* kept the words of their text"):
        corpus.night({}, lov_0="a", lov_1="b", lov_2="c")
    with pytest.raises(MassReembedError, match="3 changed .* kept the words of their text"):
        corpus.night(_some(_DEEPER, 3), lov_0="a", lov_1="b", lov_2="c")


def test_a_published_file_that_is_missing_has_no_words_to_keep(tmp_path: Path) -> None:
    corpus = _Corpus(tmp_path, laws=100)
    for n in range(3):
        (tmp_path / "lover" / f"lov-{n}.md").unlink()

    corpus.night(_some(_SOURCE, 3))


@pytest.mark.parametrize(
    ("changes", "removed"),
    [
        ({}, 0),
        (_some(_SOURCE, 400, of="new"), 0),
        (_some(_SOURCE, 100, of="old"), 100),
        (_some(_BROKEN, 100), 0),
    ],
    ids=["nothing", "new", "returned", "cannot be rendered"],
)
def test_what_changes_nothing_published_does_not_count(
    tmp_path: Path, changes: dict[str, str], removed: int
) -> None:
    _Corpus(tmp_path, laws=100, removed=removed).night(changes)


# --- the night ---------------------------------------------------------------


def test_a_night_of_new_law_goes_out(tmp_path: Path) -> None:
    """Two per cent keep their words and a third gets others: each at its limit."""
    changes = {**_some(_WORD, 35), **_some(_ROW, 2)}

    _Corpus(tmp_path, laws=100).night(changes)


def test_the_refusal_says_what_happened_and_what_to_do(tmp_path: Path) -> None:
    corpus = _Corpus(tmp_path, laws=60, regulations=40)
    changes = {**_some(_ROW, 1), **_some(_ROW, 2, of="sf")}

    with pytest.raises(MassReembedError) as stopped:
        corpus.night(changes)

    message = str(stopped.value)
    assert message.startswith(
        "3 changed document(s) (3.0% of 100 current documents) kept the words of their text "
        "and their ministry (lov-0, sf-0, sf-1): that looks like a change of the source "
        "format and not of the law"
    )
    assert "No provider call was made and nothing was written." in message
    assert "lovspor sync --allow-mass-reembed" in message
    assert "LOVSPOR_REEMBED_GUARD" not in message  # raising the cost guard lifts nothing here
    corpus.night(changes, allow=True)


def test_new_words_in_more_than_a_third_of_the_laws_stop_the_run(tmp_path: Path) -> None:
    """782 laws would drown among 5,347 regulations if the shares were taken together."""
    corpus = _Corpus(tmp_path, laws=100, regulations=300)

    corpus.night({**_some(_WORD, 33), **_some(_WORD, 30, of="sf")})
    with pytest.raises(MassReembedError) as stopped:
        corpus.night(_some(_WORD, 34))

    assert str(stopped.value).startswith(
        "34 changed document(s) (34.0% of 100 current documents in gjeldende-lover) "
        "have other words in the text (lov-0, lov-1, lov-2, lov-3, lov-4, …): "
    )


def test_a_tenth_of_the_regulations_is_as_much_as_a_wave_of_law_changes(tmp_path: Path) -> None:
    """The largest wave so far changed 1.9 % of them; a third would be 1,782 regulations."""
    corpus = _Corpus(tmp_path, laws=1, regulations=300)

    corpus.night({**_some(_WORD, 30, of="sf"), **{f"sf-{n}": _MINISTRY for n in range(30, 130)}})
    with pytest.raises(MassReembedError, match="31 changed .* gjeldende-sentrale-forskrifter"):
        corpus.night(_some(_WORD, 31, of="sf"))


@pytest.mark.parametrize("removed", [0, 50], ids=["small", "small but for what is removed"])
def test_a_share_of_a_small_corpus_means_nothing(tmp_path: Path, removed: int) -> None:
    corpus = _Corpus(tmp_path, laws=99, removed=removed)

    corpus.night(_some(_ROW, 99))
    corpus.night(_some(_WORD, 99))


def test_a_small_dataset_in_a_large_corpus_is_not_measured_by_its_own_share(
    tmp_path: Path,
) -> None:
    corpus = _Corpus(tmp_path, laws=50, regulations=200)

    corpus.night(_some(_WORD, 50))
    with pytest.raises(MassReembedError, match="6 changed document"):
        corpus.night(_some(_ROW, 6))
