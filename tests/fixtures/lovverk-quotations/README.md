# Constructed lovverk corpus files for quotation checks (#1391)

**Constructed, not served.** These files imitate the lovverk Markdown form
(front matter, `### §` headings, an amendment note in a `>` line, a lettered
list rendered as a numbered one) so the quotation verifier and the source
gatherer can be tested without the live lovverk checkout. They are not Lovdata
XML and not a copy of any lovverk file.

- `nml-2016.md` and `nml-2017.md`: two versions of naturmangfoldloven § 18.
  The 2016 one (last change in force 2016-11-18, retrieved 2017-05-02) carries
  § 18 first to third paragraph in the wording Innst. 257 L (2016-2017),
  signed 2017-04-19, quotes in `Subsek2[4]/Subsek3[1]/Sitat[1]`. The 2017 one
  (last change in force 2017-06-16, retrieved 2017-07-03) carries a changed
  wording, so a quotation of it is not the text in force on 2017-04-19.
- `prop-63-l.md`: a published forarbeid citing itself as Prop. 63 L
  (2016-2017), holding the passage Innst. 257 L quotes in
  `Subsek2[3]/Sitat[2]`. Its id and `version_id` are invented.
