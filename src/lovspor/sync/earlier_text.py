"""The text a waiting document's sidecar was made from, out of the corpus history.

A document published without new vectors keeps its older sidecar. Its rows still
hold for every section whose words did not change, but which row belongs to
which words is known only from the older text. That text stands in the history,
in the commit that last wrote the sidecar.
"""

from functools import lru_cache
from pathlib import Path

from lovspor.storage.manifest import ManifestRecord
from lovspor.sync.document_io import embeddings_path
from lovspor.sync.git_commit import GitCommandError, head_commit, last_writes, read_at


def earlier_text(repo: Path, record: ManifestRecord) -> str | None:
    """The document as it stood when its sidecar was last written; ``None`` if unknown.

    The caller proves by the stored input hash that the sidecar was made from it.
    """
    sidecar = embeddings_path(repo, record.source_dataset, str(record.slug)).relative_to(repo)
    writes = _sidecar_commits(repo, sidecar.parent.as_posix(), head_commit(repo))
    commit = writes.get(sidecar.as_posix())
    if commit is None:
        return None
    try:
        return read_at(repo, commit, record.markdown_path)
    except GitCommandError:
        return None  # the document stood at another address then


@lru_cache(maxsize=2)
def _sidecar_commits(repo: Path, folder: str, head: str) -> dict[str, str]:
    """One walk for all documents of a dataset, for as long as ``head`` stands."""
    return last_writes(repo, folder)
