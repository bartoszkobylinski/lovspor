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

Kilde: Stortinget (data.stortinget.no).
