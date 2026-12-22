# Constructed Lovtidend avd. I members for origin-only quotation checks (#1391, variant D)

**Constructed, not served.** CLAUDE.md forbids committing Lovdata XML, so these
files imitate the shape of a Lovtidend avd. I member (the `documentHeader`
key-info list, `legalArticle` provisions with `legalArticleValue` /
`legalArticleTitle` headings, `legalP` ledd, a lettered list in a `ul`) without
copying any Lovdata markup or text. The provision wording is the wording the
Innst. quotes, taken from the Stortinget fixtures in `tests/fixtures/stortinget`;
every other ledd is invented and says so. The tests pack them into a
`lovtidend-avd1-2001-2025.tar.bz2` of their own.

- `nl-20090619-100.xml`: naturmangfoldloven as enacted (lov 19. juni 2009 nr.
  100), with § 5 first ledd and § 18 first to third ledd in the wording Innst.
  257 L (2016-2017) quotes in `Subsek2[4]/Subsek3[1]/Sitat[1]` and in the
  remarks after "naturmangfoldloven § 5 som sier:". A fourth ledd of § 18 and a
  second ledd of § 5 are invented, so the quotations are partial matches, as
  they are against the real member.
- `nl-20031205-100.xml`: bioteknologiloven as enacted (lov 5. desember 2003 nr.
  100), § 1-1 in the wording Innst. 296 L (2019-2020) quotes after
  "bioteknologilovens formål, jf. § 1-1:".

The measurement on the real pinned archive (`lovtidend-avd1-2001-2025.tar.bz2`,
sha256 `1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1`) is in
the PR description: the same quotations verify there against
`lti/2009/nl-20090619-100.xml` and `lti/2003/nl-20031205-100.xml`.
