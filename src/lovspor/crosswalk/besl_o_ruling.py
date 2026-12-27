"""The owner's Besl. O. publication ruling, pinned in code (ADR-0032 C2, O-C1).

ADR-0030 O3 and O5 kept Besl. O. research only. ADR-0032, accepted by the owner
on 2026-12-21, rules what may be published and on what terms. This module pins
that ruling as one immutable value. `second_confirmation_parser_sha256` is the
digest of the parser's source modules: the agenda parser, the D-A2
classification, the Lagting import and the gate's admissibility rule. The
ruling's canonical JSON digest is what an owner approval of a 2.0.0-rc input must
sign (`besl_o_ruling_sha256`), so any change to the ADR text, the parser, the
endpoint scope, the sessions or a decision gives another digest, and every
earlier approval stops matching it.

The value is set here, in a reviewed change, and nowhere else: no environment
variable, CLI option or configuration file reads or overrides it. The digest of
the ADR is of the file exactly as merged to lovspor-notebook; the ADR cannot
hold its own digest, so it lives here (ADR-0032 "Binding of consent").

The two confirmations it admits are two records of Stortinget's one system (the
case export and the Lagting agenda), not two independent institutions; the
accepted correlation risk is stated in ADR-0032 A1 and in the manifest.
"""

from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lovspor import lagting_agenda
from lovspor.crosswalk.canonical import canonical_json

_SHA256 = r"^[0-9a-f]{64}$"
EKSPORT = "https://data.stortinget.no/eksport/"


class BeslORuling(BaseModel):
    """What the owner ruled (ADR-0032 C2): its text, parser, endpoints and sessions."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    adr: Literal["ADR-0032"]
    adr_path: str
    adr_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    adr_text_sha256: str = Field(pattern=_SHA256)
    accepted_on: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    rulings: tuple[str, ...]
    decision_kind: Literal["besl_o"]
    second_confirmation_parser: str
    second_confirmation_parser_sha256: str = Field(pattern=_SHA256)
    endpoints: tuple[str, ...]
    sessions: tuple[str, ...]


def ruling_sha256(ruling: BeslORuling) -> str:
    """The digest an owner approval signs: SHA-256 of the ruling's canonical JSON."""
    return sha256(canonical_json(ruling.model_dump(mode="json")).encode()).hexdigest()


# The second-confirmation reading is these modules together: the agenda parser,
# the D-A2 classification (completeness, sak, Innst. O., session), the import that
# scopes the URLs, and the gate's admissibility rule.
PARSER_MODULES = (
    "lovspor/crosswalk/besl_o_gate.py",
    "lovspor/crosswalk/confirmation.py",
    "lovspor/crosswalk/lagting_import.py",
    "lovspor/lagting_agenda.py",
)
_PACKAGE_ROOT = Path(lagting_agenda.__file__).resolve().parent.parent


def parser_source_sha256() -> str:
    """The digest of the running second-confirmation parser's source modules (ADR-0032 C2).

    SHA-256 of the canonical JSON of the sorted (module path, SHA-256 of its source)
    pairs of `PARSER_MODULES`: a change to any of them gives another digest.
    """
    pairs = [
        [name, sha256((_PACKAGE_ROOT / name).read_bytes()).hexdigest()]
        for name in sorted(PARSER_MODULES)
    ]
    return sha256(canonical_json(pairs).encode()).hexdigest()


BESL_O_PUBLICATION_RULING: BeslORuling | None = BeslORuling(
    adr="ADR-0032",
    adr_path="docs/adr/ADR-0032-besl-o-publication-second-confirmation-and-rights.md",
    adr_commit="01f62149d70d972a2058bed1fbe4989d410dd055",
    adr_text_sha256="da5cd904a804e0ff85375fba4f8264de7424fde309ae7848bcd90ec4902f9686",
    accepted_on="2026-12-21",
    rulings=("O-A1", "O-A2", "O-B1", "O-B2", "O-C1", "O-D1"),
    decision_kind="besl_o",
    second_confirmation_parser=lagting_agenda.LAGTING_AGENDA_PARSER_VERSION,
    second_confirmation_parser_sha256="4b76452188132357412135563b6b275b7959bddb8c8364fcda1d34fd376b9ed5",
    # O-B1: eksport/saker and eksport/sak; O-B2: eksport/moter and eksport/dagsorden.
    endpoints=tuple(f"{EKSPORT}{name}" for name in ("saker", "sak", "moter", "dagsorden")),
    sessions=tuple(f"{year}-{year + 1}" for year in range(2000, 2009)),
)


def pinned() -> BeslORuling | None:
    """The ruling in force for the code that runs; read at every call, set only above."""
    return BESL_O_PUBLICATION_RULING
