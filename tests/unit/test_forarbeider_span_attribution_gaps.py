"""#1275: A1's sentence-level attribution gaps, closed before FC10 and D10 signing.

Review round 3 of A1 (#1270) named reporting paraphrases that the span filter let
through inside an own section. Each one now gives a view to whoever its subject is:
own authority only for the verified ministry or a single self-word, never for
anyone else. A positive twin shows the ministry's own use of each form still passes.
"""

import pytest

from lovspor.forarbeider.span_authorship import attribution, heading_kind
from tests.unit.test_forarbeider_span_authorship import AUTHORED, DEFAULT, verdict_of

MINISTRY = "Testdepartementet"

#: One sentence per gap in #1275, each reporting a party other than the ministry.
REPORTED = [
    "Ordningen er foreslått av politiet.",
    "Forslaget støttes av politiet.",
    "Det anbefales av kommunene at fristen forlenges.",
    "Forslaget fikk støtte fra flere kommuner.",
    "Datatilsynet stiller seg bak forslaget.",
    "Kommunesektorens organisasjon gir sin tilslutning til forslaget.",
    "Fagforbundet er imot en slik endring.",
    "Statsforvalteren varslet at fristen er for kort.",
    "Advokatforeningen tviler på at fristen er tilstrekkelig.",
    "Datatilsynet savner en nærmere vurdering av personvernet.",
    "Kommunene anslår at kostnadene blir høyere.",
    "Fagforbundet vil heller ha en lengre frist.",
]

#: Review of the first fix: close variants of the same families.
REPORTED_VARIANTS = [
    "Forslaget ble varslet av politiet.",
    "Kostnadene er anslått av kommunene.",
    "Forslaget tviles av kommunene.",
    "Forslaget savnes av kommunene.",
    "Forslaget støttes ikke av politiet.",
    "Forslaget har fått støtte av politiet.",
    "Forslaget har fått kritikk av kommunene.",
    "Forslaget møtte innvendinger fra kommunene.",
    "Anslagene fra kommunene er høyere.",
    "Kommunenes anslag er høyere.",
    "Kommunene har innvendinger til forslaget.",
    "Fagforbundet er mot forslaget.",
    "Fagforbundet går mot forslaget.",
    "Fagforbundet gikk mot forslaget.",
    "Kommunene gir sin godkjennelse til forslaget.",
    "Kommunene gir sin oppslutning til forslaget.",
    "Fagforbundet vil helst ha en lengre frist.",
    "Fagforbundet ville heller ha en lengre frist.",
    "Fagforbundet stiller seg kritisk til forslaget.",
    "Fagforbundet er skeptisk til forslaget.",
    "Fagforbundet tar avstand fra forslaget.",
    "Fagforbundet motsetter seg forslaget.",
    "Fagforbundet protesterer mot forslaget.",
    "Fagforbundet deler synet på fristen.",
    "Fagforbundet slår fast at fristen er for kort.",
]

#: The same forms with the ministry itself as subject: still its own text.
OWN = [
    "Forslaget fikk støtte fra departementet.",
    "Forslaget støttes av departementet.",
    "Departementet stiller seg bak forslaget.",
    "Regjeringen gir sin tilslutning til forslaget.",
    "Departementet er imot en slik endring.",
    "Departementet varslet at fristen ville bli forlenget.",
    "Departementet tviler på at fristen er tilstrekkelig.",
    "Departementet savner en nærmere vurdering av personvernet.",
    "Departementet anslår at kostnadene blir høyere.",
    "Departementet vil heller ha en lengre frist.",
]

#: Neutral uses of the same words, which must not lose the evidence.
NEUTRAL = [
    "Kostnadene er anslått til fem millioner kroner.",
    "Endringen vil heller ikke påvirke fristen.",
    "Vedtaket er varslet i forskriften.",
]


@pytest.mark.parametrize("sentence", REPORTED)
def test_a_reported_view_is_not_the_ministrys(sentence: str) -> None:
    assert attribution(sentence, MINISTRY) is None


@pytest.mark.parametrize("sentence", REPORTED)
def test_a_reported_view_keeps_the_default_rule_in_an_own_section(sentence: str) -> None:
    assert verdict_of(sentence) == DEFAULT


@pytest.mark.parametrize("sentence", REPORTED_VARIANTS)
def test_a_variant_of_a_reported_form_is_not_the_ministrys(sentence: str) -> None:
    assert attribution(sentence, MINISTRY) is None
    assert verdict_of(sentence) == DEFAULT


@pytest.mark.parametrize(
    "sentence",
    [
        "Departementet går mot forslaget.",
        "Departementet tar avstand fra forslaget.",
        "Departementet slår fast at fristen er for kort.",
        "Regjeringen motsetter seg forslaget.",
        "Departementet vil helst ha en lengre frist.",
        "Forslaget fikk støtte fra departementets fagavdeling.",
    ],
)
def test_the_ministrys_own_use_of_each_variant_is_authored(sentence: str) -> None:
    assert verdict_of(sentence) == AUTHORED


@pytest.mark.parametrize("sentence", OWN)
def test_the_ministrys_own_use_of_each_form_is_authored(sentence: str) -> None:
    assert attribution(sentence, MINISTRY) is not None
    assert verdict_of(sentence) == AUTHORED


@pytest.mark.parametrize("sentence", NEUTRAL)
def test_neutral_uses_of_the_new_words_stay_authored(sentence: str) -> None:
    assert verdict_of(sentence) == AUTHORED


def test_departementets_vurderinger_og_forslag_is_the_ministrys_evaluation() -> None:
    assert heading_kind("4.3 Departementets vurderinger og forslag") == "evaluative"
    assert heading_kind("4.3 Regjeringens vurdering og forslag") == "evaluative"
    assert heading_kind("4.3 Utvalgets vurderinger og forslag") == "reported"


@pytest.mark.parametrize(
    "sentence",
    [
        "Det er av stor betydning at fristen forlenges.",
        "Endringen har vært av begrenset omfang.",
        "Saken er omtalt av hensyn til oversikten i kapittel 3.",
        "Ordningen omfattes av loven.",
    ],
)
def test_an_av_phrase_that_is_no_reporting_agent_stays_authored(sentence: str) -> None:
    assert verdict_of(sentence) == AUTHORED


#: Review of the second fix: one step further in each family.
REPORTED_ROUND_3 = [
    "Forslaget har fått støtten fra kommunene.",
    "Forslaget har fått oppslutningen fra kommunene.",
    "Forslaget har fått godkjenningen fra kommunene.",
    "Forslaget møtte kritikken fra Datatilsynet.",
    "Forslaget møtte innvendingene fra kommunene.",
    "Forslaget støttes også av politiet.",
    "Forslaget støttes derfor av kommunene.",
    "Forslaget støttes sterkt av kommunene.",
    "Forslaget støttes nå av Fagforbundet.",
    "Forslaget støttes av departementet og politiet.",
    "Forslaget ble varslet av departementet og Statsforvalteren.",
    "Fagforbundet er for forslaget.",
    "Kommunene var for endringen.",
    "Fagforbundet er ikke mot forslaget.",
    "Fagforbundet er motstander av forslaget.",
    "Fagforbundet er tilhenger av forslaget.",
    "Fagforbundet har en innvending mot forslaget.",
    "Fagforbundet har møtt motstand mot forslaget.",
    "Fagforbundet stemte mot forslaget.",
]


@pytest.mark.parametrize("sentence", REPORTED_ROUND_3)
def test_a_round_3_variant_is_not_the_ministrys(sentence: str) -> None:
    assert attribution(sentence, MINISTRY) is None
    assert verdict_of(sentence) == DEFAULT


@pytest.mark.parametrize(
    "sentence",
    [
        "Fristen er for kort til å gjennomføre endringen.",
        "Forslaget støttes også av departementet.",
        "Forslaget støttes av departementet i denne saken.",
        "Departementet er for forslaget.",
        "Departementet har en innvending mot forslaget.",
        "Eksempelet er tatt med av pedagogiske hensyn.",
    ],
)
def test_round_3_neutral_and_own_uses_stay_authored(sentence: str) -> None:
    assert verdict_of(sentence) == AUTHORED


@pytest.mark.parametrize(
    "sentence",
    [
        "Forslaget støttes ikke lenger av politiet.",
        "Forslaget ble varslet svært tydelig av kommunene.",
        "Forslaget støttes av politiet og departementet.",
        "Forslaget fikk tilslutning hos kommunene.",
        "Kommunenes innvendinger gjelder fristen.",
    ],
)
def test_reported_forms_cover_intervening_words_and_agent_order(sentence: str) -> None:
    assert attribution(sentence, MINISTRY) is None
    assert verdict_of(sentence) == DEFAULT


@pytest.mark.parametrize(
    "sentence",
    [
        "Forslaget støttes ikke lenger av departementet.",
        "Forslaget støttes av departementet og regjeringen.",
        "Forslaget fikk tilslutning hos regjeringen.",
        "Dokumentet er savnet i arkivet.",
    ],
)
def test_own_and_agentless_forms_keep_authorship(sentence: str) -> None:
    assert verdict_of(sentence) == AUTHORED
