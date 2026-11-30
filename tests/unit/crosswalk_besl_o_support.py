"""A synthetic Besl. O. capture scenario in the real shapes (E18); no real bytes.

Each act exercises one outcome: an exact single case, two cases typing the same
decision, no Innst. O. in the header, a case opened in the session before, a link
that names another decision, and a hinted case that types nothing.
"""

from typing import Any

from tests.unit.crosswalk_support import API, EKSPORT, NS, document, saker, tar_bytes

D = "\u2013"
LINK = "//www.stortinget.no/no/Saker-og-publikasjoner/Vedtak/Beslutninger/Odelstinget"
ACTS = {
    "LOV-2001-12-21-112": (
        "lti/2001/nl-20011221-112.xml",
        f"Ot.prp.nr.1 (2001{D}2002), Innst.O.nr.3 (2001{D}2002), "
        f"Besl.O.nr.15 (2001{D}2002) og Besl.O.nr.28 (2001{D}2002).",
    ),
    "LOV-2002-06-07-18": (
        "lti/2002/nl-20020607-018.xml",
        f"Ot.prp.nr.35 (2001{D}2002), Innst.O.nr.30 (2001{D}2002) og Besl.O.nr.45 (2001{D}2002).",
    ),
    "LOV-2005-12-09-107": (
        "lti/2005/nl-20051209-107.xml",
        f"Ot.prp.nr.1 (2005{D}2006), Innst.O.nr.1 (2005{D}2006) og Besl.O.nr.1 (2005{D}2006).",
    ),
    "LOV-2003-05-23-34": (
        "lti/2003/nl-20030523-034.xml",
        f"Ot.prp.nr.9 (2002{D}2003) og Besl.O.nr.80 (2002{D}2003).",
    ),
    "LOV-2006-05-19-16": (
        "lti/2006/nl-20060519-016.xml",
        f"Ot.prp.nr.20 (2004{D}2005), Innst.O.nr.41 (2005{D}2006) og Besl.O.nr.48 (2005{D}2006).",
    ),
    "LOV-2007-06-29-93": (
        "lti/2007/nl-20070629-093.xml",
        f"Ot.prp.nr.66 (2006{D}2007), Innst.O.nr.100 (2006{D}2007) og Besl.O.nr.139 (2006{D}2007).",
    ),
    "LOV-2008-12-12-99": (
        "lti/2008/nl-20081212-099.xml",
        f"Ot.prp.nr.1 (2008{D}2009), Innst.O.nr.1 (2008{D}2009) og Besl.O.nr.29 (2008{D}2009).",
    ),
}
LAWS = sorted(ACTS)
# The first act again, its header naming two Innst. O. of the same session (#1074).
SEVERAL_INNST_O = {
    **ACTS,
    "LOV-2002-06-07-18": (
        ACTS["LOV-2002-06-07-18"][0],
        f"Ot.prp.nr.35 (2001{D}2002), Innst.O.nr.30 (2001{D}2002), Innst.O.nr.31 (2001{D}2002)"
        f" og Besl.O.nr.45 (2001{D}2002).",
    ),
}
EXPECTED = {
    "LOV-2001-12-21-112": ("ambiguous", "multiple_candidates", None),
    "LOV-2002-06-07-18": ("attested", None, 23063),
    "LOV-2005-12-09-107": ("ambiguous", "multiple_candidates", None),
    "LOV-2003-05-23-34": ("unresolved", "case_not_found", None),
    "LOV-2006-05-19-16": ("attested", None, 32756),
    "LOV-2007-06-29-93": ("contradicted", "source_disagreement", None),
    "LOV-2008-12-12-99": ("unresolved", "case_not_found", None),
}


def link(session: str, number: int) -> str:
    first, last = session.split("-")
    return f"{LINK}/{session}/beso-{first}{last[2:]}-{number:03d}/"


def besl_sak(sak_id: int, session: str, *refs: tuple[str, str]) -> bytes:
    found = "".join(
        f"<publikasjon_referanse><eksport_id /><lenke_tekst>{text}</lenke_tekst>"
        f"<lenke_url>{url}</lenke_url><type>vedtak</type><undertype>odelsting</undertype>"
        "</publikasjon_referanse>"
        for text, url in refs
    )
    return (
        f"<detaljert_sak {NS}><id>{sak_id}</id><sak_sesjon>{session}</sak_sesjon>"
        f"<publikasjon_referanse_liste>{found}</publikasjon_referanse_liste></detaljert_sak>"
    ).encode()


def archives(acts: dict[str, tuple[str, str]] | None = None) -> dict[str, bytes]:
    members = {path: document(law, misc) for law, (path, misc) in (acts or ACTS).items()}
    return {
        "lovtidend-avd1-2001-2025.tar.bz2": tar_bytes(members),
        "lovtidend-avd1-2026.tar.bz2": tar_bytes({}),
    }


def listings() -> dict[str, bytes]:
    s = f"{EKSPORT}/saker?sesjonid="
    return {
        f"{s}2000-2001": saker(),
        f"{s}2001-2002": saker(
            (23063, "Ot.prp. nr. 35 (2001-2002), Innst. O. nr. 30 (2001-2002)"),
            (23064, "Innst. O. nr. 31 (2001-2002)"),
        ),
        f"{s}2002-2003": saker(),
        f"{s}2004-2005": saker((32756, "Ot.prp. nr. 20 (2004-2005), Innst. O. nr. 41 (2005-2006)")),
        f"{s}2005-2006": saker(
            (32779, "Innst. O. nr. 1 (2005-2006)"), (33039, "Innst. O. nr. 1 (2005-2006)")
        ),
        f"{s}2006-2007": saker((37340, "Innst. O. nr. 100 (2006-2007)")),
        f"{s}2007-2008": saker(),
        f"{s}2008-2009": saker((41360, "Innst. O. nr. 1 (2008-2009)")),
    }


def cases() -> dict[str, bytes]:
    c = f"{EKSPORT}/sak?sakid="
    return {
        f"{c}23063": besl_sak(
            23063, "2001-2002", ("Besl. O. nr. 45 (2001-2002)", link("2001-2002", 45))
        ),
        f"{c}32756": besl_sak(
            32756, "2004-2005", ("Besl. O. nr. 48 (2005-2006)", link("2005-2006", 48))
        ),
        f"{c}32779": besl_sak(
            32779, "2005-2006", ("Besl. O. nr. 1 (2005-2006)", link("2005-2006", 1))
        ),
        f"{c}33039": besl_sak(
            33039, "2005-2006", ("Besl. O. nr. 1 (2005-2006)", link("2005-2006", 1))
        ),
        f"{c}37340": besl_sak(
            37340, "2006-2007", ("Besl. O. nr. 139 (2006-2007)", link("2006-2007", 140))
        ),
        f"{c}41360": besl_sak(
            41360, "2008-2009", ("Besl. O. nr. 33 (2008-2009)", link("2008-2009", 33))
        ),
    }


def mock_besl_o_scenario(
    httpx_mock: Any, *, stortinget: bool = True, acts: dict[str, tuple[str, str]] | None = None
) -> None:
    """Mock the scenario; `acts` replaces the headers, keeping the same act ids."""
    found = archives(acts)
    httpx_mock.add_response(
        url=f"{API}/list",
        json=[
            {
                "filename": n,
                "description": "d",
                "sizeBytes": len(b),
                "lastModified": "2026-10-01T00:00:00Z",
            }
            for n, b in found.items()
        ],
    )
    for name, body in found.items():
        httpx_mock.add_response(url=f"{API}/get/{name}", content=body)
    if stortinget:
        for url, body in {**listings(), **cases()}.items():
            httpx_mock.add_response(url=url, content=body, headers={"Content-Type": "text/xml"})
