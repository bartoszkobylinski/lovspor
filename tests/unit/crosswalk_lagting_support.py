"""Synthetic Lagting meetings and agendas in the real shapes (ADR-0032); never real bodies.

`lagting_dir` writes one body per file and a `capture-manifest.jsonl`, the layout
of the private E19.02 capture that `import-lagting` reads. The default scenario
confirms the two attested chains of `crosswalk_besl_o_support`:
Besl. O. nr. 45 (2001-2002) -> sak 23063 (Innst. O. nr. 30) and
Besl. O. nr. 48 (2005-2006) -> sak 32756 (Innst. O. nr. 41).
"""

import json
from hashlib import sha256
from pathlib import Path

NS = 'xmlns="http://data.stortinget.no"'
EKSPORT = "https://data.stortinget.no/eksport"
RETRIEVED = "2026-12-21T22:14:38Z"
Bodies = dict[str, bytes]


def moter(session: str, *meetings: tuple[int, str]) -> bytes:
    found = "".join(
        f"<mote><id>{mote_id}</id><mote_ting>{ting}</mote_ting></mote>"
        for mote_id, ting in meetings
    )
    return (
        f"<mote_oversikt {NS}><moter_liste>{found}</moter_liste>"
        f"<sesjon_id>{session}</sesjon_id></mote_oversikt>"
    ).encode()


def dagsorden(mote_id: int, *items: tuple[str, str, int], ting: str = "lagting") -> bytes:
    found = "".join(
        f"<dagsordensak><dagsordensak_henvisning>{ref}</dagsordensak_henvisning>"
        f"<dagsordensak_nummer>{n}</dagsordensak_nummer>"
        f"<dagsordensak_type>{kind}</dagsordensak_type><sak_id>{sak}</sak_id></dagsordensak>"
        for n, (kind, ref, sak) in enumerate(items, start=1)
    )
    return (
        f"<mote_dagsorden_oversikt {NS}><dagsordensak_liste>{found}</dagsordensak_liste>"
        f"<mote_id>{mote_id}</mote_id><mote_ting>{ting}</mote_ting></mote_dagsorden_oversikt>"
    ).encode()


def moter_url(session: str) -> str:
    return f"{EKSPORT}/moter?sesjonid={session}"


def agenda_url(mote_id: int) -> str:
    return f"{EKSPORT}/dagsorden?moteid={mote_id}"


def item(number: int, session: str, innst: int, sak: int) -> tuple[str, str, int]:
    ref = f"(Besl. O. nr. {number} ({session}), jf. Innst. O. nr. {innst} ({session}) og Ot.prp.)"
    return ("Besl.", ref, sak)


def scenario() -> Bodies:
    """Both sessions complete; each attested chain headed once by its own sak."""
    return {
        moter_url("2001-2002"): moter(
            "2001-2002", (1001, "storting"), (1002, "lagting"), (1003, "odelsting")
        ),
        agenda_url(1002): dagsorden(1002, ("REFERAT", "", -1), item(45, "2001-2002", 30, 23063)),
        moter_url("2005-2006"): moter("2005-2006", (2001, "lagting"), (2002, "lagting")),
        agenda_url(2001): dagsorden(2001, item(48, "2005-2006", 41, 32756)),
        agenda_url(2002): dagsorden(2002, ("REFERAT", "", -1)),
    }


def lagting_dir(directory: Path, bodies: Bodies) -> Path:
    """The private capture layout: one file per body and its manifest line."""
    directory.mkdir(parents=True)
    lines = []
    for index, (url, body) in enumerate(bodies.items()):
        name = f"body-{index}.xml"
        (directory / name).write_bytes(body)
        digest = sha256(body).hexdigest()
        line = {"file": name, "url": url, "sha256": digest, "size_bytes": len(body)}
        lines.append(json.dumps({**line, "retrieved_at": RETRIEVED}, sort_keys=True))
    (directory / "capture-manifest.jsonl").write_text("\n".join(lines) + "\n", "utf-8")
    return directory
