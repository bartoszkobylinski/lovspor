"""What the simple path reads for an Innst. L beside its text (#1373, D10 C5, C6, C10, Q6).

- **linking** (:class:`LinkingInput`): the stored case, vote and Lovvedtak
  bodies, as served, linked offline by
  :func:`~lovspor.forarbeider.innst_linking.link_innstilling`. Publication
  never depends on them (C10): with none staged the link is empty and the
  adoption ``ikke fastslått``. A staged body that cannot be read refuses the
  document, as any unreadable staged input does;
- **front matter** (:func:`link_fields`): the case id, the committee FC5 proved
  from ``Doktit`` and ``Ingress``, the proposals by citation and URL as the
  Storting gives them, the Lovvedtak, the adoption state with the vote ids and
  references it rests on, the amended acts as candidates, and the Innst.'s
  stortinget.no page as the case's typed reference gives it (C2), or null. Only C6 fields:
  no vote count per member and no MP metadata reach the file;
- **vedlegg** (:func:`vedlegg_references`): each vedlegg the FC7 decision
  allows as a reference, numbered in source order, at the URL the manifest
  gives it (the official PDF, or the API body). Its text is never read.
"""

from typing import NamedTuple

from lovspor.forarbeider.attachment_references import AttachmentReference
from lovspor.forarbeider.document_models import DocumentExtraction
from lovspor.forarbeider.innst_case_reader import read_case, read_votes
from lovspor.forarbeider.innst_link_models import InnstillingLink
from lovspor.forarbeider.innst_linking import link_innstilling
from lovspor.forarbeider.innst_lovvedtak import read_lovvedtak
from lovspor.forarbeider.policy_evaluation import REFERENCE_RULE, PolicyDecisionV2
from lovspor.forarbeider.span_assessment_innst import committee_authorship


class LinkingInput(NamedTuple):
    """Stored API bodies: ``sak`` cases, their ``voteringer`` and the Lovvedtak documents."""

    cases: tuple[bytes, ...] = ()
    votes: tuple[bytes, ...] = ()
    lovvedtak: tuple[bytes, ...] = ()


def innstilling_link(publication_id: str, linking: LinkingInput | None) -> InnstillingLink:
    """The link of the Innst.; an empty one, adoption ``ikke fastslått``, without input.

    Raises:
        ForarbeiderRefusedError: a staged body the case, vote or Lovvedtak reader refuses.
    """
    given = linking or LinkingInput()
    cases = [read_case(raw) for raw in given.cases]
    votes = [read_votes(raw) for raw in given.votes]
    texts = [read_lovvedtak(raw) for raw in given.lovvedtak]
    return link_innstilling(publication_id, cases, votes, texts)


def link_fields(link: InnstillingLink, extraction: DocumentExtraction) -> dict[str, object]:
    """The front matter an Innst. L carries beside its text; C6 fields only."""
    authorship = committee_authorship(extraction)
    return {
        "parliamentary_case": link.parliamentary_case,
        "committee": None if authorship is None else authorship.committee,
        "proposals": [p.model_dump(include={"kind", "citation", "url"}) for p in link.proposals],
        "law_decisions": [decision.model_dump() for decision in link.law_decisions],
        "adoption": link.adoption.model_dump(
            include={"state", "vote_ids", "references", "votes", "record"}
        ),
        "amended_acts": list(link.amended_acts),
        "stortinget_page_url": link.stortinget_page_url,
        "link_sources": [source.model_dump() for source in link.sources],
    }


def vedlegg_references(decision: PolicyDecisionV2) -> tuple[AttachmentReference, ...]:
    """Every vedlegg the decision allows as a reference only, numbered in source order."""
    urls = [
        item.url
        for item in decision.attachments
        if item.decision == "allow" and item.rule == REFERENCE_RULE
    ]
    return tuple(
        AttachmentReference(number=number, title=None, url=url)
        for number, url in enumerate(urls, start=1)
    )
