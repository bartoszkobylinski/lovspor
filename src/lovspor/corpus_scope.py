"""The corpus scope statement every central MCP answer about coverage carries (#1238, #1311)."""

CORPUS_SCOPE_NOTE = (
    "Corpus scope: by default, acts (lover) and central regulations (forskrifter) from Lovdata's "
    "public data. Municipal and county regulations are not in the default scope: an incomplete set "
    "of local regulations, observed on the authorities' websites and not asserted to be in force "
    '(asserted: false), is only in the opt-in dataset "lokale-forskrifter", which search_body and '
    "semantic_search do not cover. Neither contains agency circulars (NAV/Helsedirektoratet "
    "rundskriv), Trygderetten or court decisions, or forarbeider: published forarbeider "
    "(preparatory works, not enacted law) are served only by list_forarbeider, get_forarbeider "
    "and search_forarbeider, and cover only what has been published. A rule can be binding and "
    "absent here — an empty result is not evidence that no such rule exists."
)
"""Scope disclaimer on empty results and every ``corpus_status`` answer, central or local (#1238).

An AI that searches a legal corpus, finds nothing, and reports "there is no such rule" has made a
claim the corpus cannot support. The gap is routine rather than exotic: the fees a Norwegian GP is
paid for issuing a sykmelding are set by L-takster in a NAV rundskriv whose hjemmel is
folketrygdloven § 21-4 — binding, in force, and outside every dataset this server ingests. Saying
so costs a sentence; the alternative is a confident denial."""
