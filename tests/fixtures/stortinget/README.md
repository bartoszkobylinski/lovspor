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

## Innst. L linking (`sak-100890.xml`, `voteringer-100890.xml`, `doc-vedtak-*.xml`, #1373)

`sak-100890.xml` and `voteringer-100890.xml` are **minimised from served XML,
not byte-identical** (D10 C6, #1391): the member records were cut out, every
other byte is as served (CRLF line ends kept). Never reformat them.

- `sak-100890.xml`: from `https://data.stortinget.no/eksport/sak?sakid=100890`,
  retrieved 2026-12-18T12:05:38Z. Served body: 16,508 bytes, SHA-256
  `54aa724de89b23f15bee5cb8409d73bd19e7261e82c7440714e631b7983937fa`. Removed:
  the one `saksordfoerer_liste/representant` element with all its children
  (`respons_dato_tid`, `versjon`, `doedsdato`, `etternavn`, `foedselsdato`,
  `fornavn`, `id`, `kjoenn`, `fylke` with `historisk_fylke`/`id`/`navn`, `parti`
  with `id`/`navn`/`representert_parti`, `vara_representant`); the list is left
  as the empty `<saksordfoerer_liste />`. Minimised: 15,580 bytes, SHA-256
  `6c61f767d9ffa820b3c624210070baa82c4cffb852a6ccdd139810023149cbdf`.
- `voteringer-100890.xml`: from
  `https://data.stortinget.no/eksport/voteringer?sakid=100890`, retrieved
  2026-12-18T12:06:07Z. Served body: 8,175 bytes, SHA-256
  `758f4a221eb7b42fbf1876dea93359e854f67c3b2c427fc81e450e8ae170a8fe`. Removed:
  the `president` element of each of the four `sak_votering` records, with the
  same children as above, and its line. Minimised: 4,343 bytes, SHA-256
  `5044fe2d7d2e5e3d7ddffce743bfc6447d07aa9c2d1b4d9dffee9a024e8d33f8`. The test
  proving no member data reaches a link puts an invented member record back in.

Served bytes, never reformat them:

- `doc-vedtak-202425-034.xml`:
  `https://data.stortinget.no/eksport/publikasjon?publikasjonid=vedtak-202425-034`,
  retrieved 2026-12-18T12:06:44Z, SHA-256
  `c34eb1f0163faf2aa81de21d1fd6e321813ae3d2aa1628304bfd503a2ba4d48e`.
- `doc-vedtak-202425-028.xml`: the body of
  `https://data.stortinget.no/eksport/publikasjon?publikasjonid=vedtak-202425-028`
  as saved by the Innst. L feasibility study on 2026-12-18; its retrieval time
  was not logged. SHA-256
  `aa1377753493b4379281de45ee918cbd6351c2030d1d01f2e19c0553c5c55610`.

## Constructed (`constructed/`, #1373)

**Not served bytes.** For sak 100678 (Innst. 78 L 2024-2025), 77395 (Innst. 296 L
2019-2020), 68175 (Innst. 257 L 2016-2017), 103102 (Innst. 37 L 2025-2026) and
101397 (Innst. 144 L 2024-2025) only the API's JSON answers
(`sak?sakid=…&format=json`, `voteringer?sakid=…&format=json`, retrieved
2026-12-18) were on hand. Each `sak-*.xml` and `voteringer-*.xml` here is a
minimal XML document in the API's namespace and element names, built by a
script from that JSON, holding only the fields the linking reads:

- case: `henvisning`, `id`, `komite/id`, `komite/navn`, every
  `publikasjon_referanse` (`eksport_id`, `lenke_tekst`, `lenke_url`, `type`,
  `undertype`), `sak_sesjon`, `vedtakstekst`;
- vote: `sak_id` and, per `sak_votering`, `alternativ_votering_id`,
  `antall_for`, `antall_mot`, `sak_id`, `vedtatt`, `votering_id`,
  `votering_resultat_type`, `votering_resultat_type_tekst`, `votering_tema`,
  `votering_tid`. No president or member record.

Values are copied as given, except where JSON and XML encode them differently:
`null` becomes `i:nil="true"`; booleans `true`/`false`; the JSON integer `type`
becomes its XML name (1 `regjering`, 6 `innstilling`, 8 `lovvedtak`, 10
`referat`, read from served XML of other cases with the same link texts; 2
`dok8` and 9 `lovanmerkning`, from the documented value list and the link
texts "Dokument 8:…" and "Lovanmerkning …"); `votering_resultat_type` 0 becomes
`ikke_spesifisert` and 5 `enstemmig_vedtatt`; `/Date(ms+hhmm)/` becomes the
local time `yyyy-mm-ddThh:mm:ss.fff` with trailing zeros of the fraction
dropped, as the served `voteringer-100890.xml` writes it. None of them holds a
member record (no `president`, `representant`, `foedselsdato`, `kjoenn`,
`fylke`, `doedsdato`, `fornavn`, `etternavn` or `parti` element; checked
2026-12-19).
