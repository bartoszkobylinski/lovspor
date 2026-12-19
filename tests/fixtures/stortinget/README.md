# Real Stortinget sak XML

Exact response bodies of `https://data.stortinget.no/eksport/sak?sakid={id}`,
captured once by `scripts/pilot_e4.py` for the E4 pilot (ADR-0017, #610). URL,
retrieval time and SHA-256 of each file are in
`docs/research/data/pilot-e4-evidence-2026-11-01.json`. Never reformat these
files: the test suite compares their bytes to the recorded digests.

Source: Stortinget, data.stortinget.no, under the Norwegian Licence for Open
Government Data (NLOD). A digest proves which bytes were read, not their legal
effect. Raw Lovdata XML is not stored here or anywhere else in this repository.

## Innstillinger (`doc-inns-*.xml`, #1373)

Exact response bodies of
`https://data.stortinget.no/eksport/publikasjon?publikasjonid=<id>`, where
`<id>` is the file name without `doc-` and `.xml` (for example
`inns-202425-142l`), retrieved 2026-12-18. Byte-identical copies of the
samples of the Innst. L source audit; the Innst. L extractor tests read them
as served. Never reformat them.

`doc-inns-201617-257l.xml`, `doc-inns-201920-296l.xml` and
`doc-inns-202526-037l.xml` (#1390) are byte-identical copies of the Innst. L
first-ten selection, served by the same URL on 2026-12-18 (20:45:54Z,
20:46:52Z and 20:46:04Z, 99,369, 278,126 and 35,610 bytes, as logged by that
retrieval). They hold a tilråding `VedtakS` with `BokstavSeksjon` and
`RomertallSeksjon`, and `Seksjon3`/`Seksjon4` sections; their SHA-256 is
pinned in `tests/unit/test_forarbeider_stortinget_sections.py`.

Kilde: Stortinget (data.stortinget.no).
