"""#1134 closed template list: the pinned prose that names a title and changes none.

Owner decision 2026-12-04 (#1134): prose is never matched by a pattern. A clause outside the
heading templates counts as prose only when, after whitespace normalisation, it equals one of
these sentences, read from the pinned Lovtidend members (2026-12-01 pins). Each entry is
(member(s) it was read from, sentence): the enacting laws' prose about professional and academic
titles, valgloven's list headings, a work's or publication's title, and the pinned heading lines.
None is an own-title sentence.
"""

PINNED_PROSE: tuple[tuple[str, str], ...] = (
    (
        "2001/nl-20010615-075, 2008/nl-20081219-120",
        "Andre må ikke benytte titler eller annonsere virksomhet på en slik måte at det gir "
        "eller er egnet til å gi inntrykk av at vedkommende har en bestemt autorisasjon, lisens"
        " eller spesialistgodkjenning.",
    ),
    (
        "2001/nl-20010615-075",
        "Bare den som har autorisasjon, lisens eller spesialistgodkjenning i medhold av denne "
        "loven har, med det unntaket som fremgår av § 11, rett til å benytte slik tittel som er"
        " fastsatt for vedkommende gruppe av dyrehelsepersonell.",
    ),
    (
        "2001/nl-20010615-075",
        "§ 16. Bruk av beskyttet tittel",
    ),
    (
        "2002/nl-20020628-057",
        "Det må ha en overskrift som angir det parti eller den gruppe som har fremsatt forslaget.",
    ),
    (
        "2002/nl-20020628-057",
        "Hvis listeforslaget er satt frem av et registrert politisk parti, skal overskriften "
        "være enslydende med partiets registrerte navn.",
    ),
    (
        "2002/nl-20020628-057",
        "Klage med krav om endring av valgstyrets eller fylkesvalgstyrets vedtak om å godkjenne"
        " eller forkaste et listeforslag, må fremsettes innen sju dager etter "
        "offentliggjøringen av overskriftene på de godkjente valglistene.",
    ),
    (
        "2002/nl-20020628-057",
        "Overskriften må ellers ikke kunne forveksles med navnet på et registrert politisk "
        "parti, registrert samepolitisk enhet eller med overskriften på andre listeforslag i "
        "valgdistriktet.",
    ),
    (
        "2002/nl-20020628-057",
        "Valgmyndighetene kunngjør overskriftene på de godkjente valglistene og opplyser om "
        "hvor de er lagt ut.",
    ),
    (
        "2002/nl-20020628-062",
        "Godkjenning etter denne bestemmelsen gir rett til å bruke tittel som er fastsatt for "
        "den grad eller yrkesutdanning som det er jevnført med.",
    ),
    (
        "2002/nl-20020628-062",
        "Kongen bestemmer hvilke grader og yrkesutdanninger institusjonen kan gi, den tid det "
        "enkelte studium skal kunne gjennomføres på, og hvilken tittel graden eller "
        "yrkesutdanningen gir rett til.",
    ),
    (
        "2002/nl-20020628-062",
        "Titler",
    ),
    (
        "2002/nl-20021213-076",
        "(4) Bare den som har eiendomsmeglerbrev, har rett til å bruke titlene «statsautorisert"
        " eiendomsmegler» og «eiendomsmegler»:",
    ),
    (
        "2002/nl-20021213-076",
        "Eiendomsmeglerbrev og titlene statsautorisert eiendomsmegler og eiendomsmegler",
    ),
    (
        "2003/nl-20030523-035",
        "Ved yrkesvirksomhet som direkte eller indirekte ved lov eller forskrift er betinget av"
        " at vedkommende er innehaver av et diplom eller utdanningsbevis skal tjenesteyteren "
        "dessuten opplyse om: sin yrkestittel og i hvilken medlemsstat den er gitt, hvilke "
        "regler for yrkesmessig opptreden som gjelder for tjenesteyteren, og hvor "
        "tjenestemottakeren kan få tilgang til reglene nevnt i bokstav b.",
    ),
    (
        "2003/nl-20030620-045",
        "Departementet kan gi institusjoner som driver høgre utdanning og forskning/kunstnerisk"
        " utviklingsarbeid, løyve til å bruke tittel som er vernet etter nr. 1 og 2.",
    ),
    (
        "2003/nl-20030620-045",
        "Ikke-statlig institusjon som er godkjent etter reglene i lov 11. juni 1986 nr. 53 om "
        "private høyskoler kan bruke tittel som er vernet etter nr. 1.",
    ),
    (
        "2003/nl-20030627-064",
        "Ingen må uriktig benytte titler eller markedsføre virksomhet på en slik måte at det "
        "kan gis inntrykk av at vedkommende har autorisasjon, lisens eller "
        "spesialistgodkjenning etter helsepersonelloven, jf. første ledd, eller er registrert "
        "utøver av alternativ behandling, jf. andre ledd.",
    ),
    (
        "2003/nl-20030627-064",
        "§ 8. Beskyttet tittel og markedsføring",
    ),
    (
        "2003/nl-20030905-091",
        "Såfremt det ikke foreligger samtykke fra vedkommende rettighetshaver, må et "
        "foretaksnavn ikke: inneholde noe som er egnet til å oppfattes som annens navn, "
        "kunstnernavn eller lignende, med mindre det åpenbart siktes til en forlengst avdød "
        "person; inneholde noe som er egnet til å oppfattes som alminnelig kjent navn på en "
        "stiftelse, ideell forening eller lignende sammenslutning; inneholde noe som er egnet "
        "til å oppfattes som den særpregede tittel på en annens vernede åndsverk, eller som "
        "særskilt laget navn i slikt verk, hvis navnet er blitt alminnelig kjent; være egnet "
        "til å forveksles med et varekjennetegn som etter lov 3. mars 1961 nr. 4 om varemerker "
        "eller lov 3. mars 1961 nr. 5 om fellesmerker har vern med eldre rett, eller med "
        "foretaksnavn eller sekundært forretningskjennetegn som har vern etter loven her; "
        "inneholde særegent navn på annens faste eiendom, eller noe som kan forveksles med det.",
    ),
    (
        "2005/nl-20050401-014",
        "Denne meldingen skal inneholde SE-selskapets navn, nummer og registreringsdato og "
        "-sted, offentliggjøringsdato og -sted og publikasjonens tittel, SE-selskapets "
        "forretningskontor og dets virksomhetssektor.",
    ),
    (
        "2005/nl-20050401-015, 2008/nl-20081212-105",
        "(1) Kongen bestemmer hvilke grader og yrkesutdanninger en institusjon kan gi, den tid "
        "det enkelte studium skal kunne gjennomføres på, og hvilken tittel graden eller "
        "yrkesutdanningen gir rett til.",
    ),
    (
        "2005/nl-20050401-015",
        "(2) Den som i strid med bestemmelsen i første ledd forsettlig eller uaktsomt bruker "
        "slik tittel, alene eller som del av tittel, kan straffes med bøter.",
    ),
    (
        "2005/nl-20050401-015",
        "(3) Den som har hatt stilling med vernet tittel etter første ledd i minst ti år, eller"
        " som etter kortere tjenestetid blir pensjonert fra slik stilling, har rett til å bruke"
        " tittelen.",
    ),
    (
        "2005/nl-20050401-015",
        "(4) Den som er avskjediget eller fradømt sin stilling, har ikke rett til å bruke "
        "vernet tittel.",
    ),
    (
        "2005/nl-20050401-015",
        "(5) Den som forsettlig eller uaktsomt bruker en vernet tittel, alene eller som del av "
        "tittel, kan straffes med bøter.",
    ),
    (
        "2005/nl-20050401-015",
        "(5) Departementet kan, ved forskrift eller enkeltvedtak, forby bruk av titler som "
        "uriktig gir inntrykk av å være av samme karakter som titler som er beskyttet etter "
        "første eller fjerde ledd, eller som på en misvisende måte er egnet til å forveksles "
        "med disse.",
    ),
    (
        "2005/nl-20050401-015",
        "(6) Den som forsettlig eller uaktsomt tildeler eller bruker en tittel, alene eller som"
        " del av en annen tittel, uten å ha rett til dette etter første eller fjerde ledd, "
        "eller i strid med bestemmelse gitt i medhold av femte ledd, straffes med bøter.",
    ),
    (
        "2005/nl-20050401-015",
        "Departementet kan bestemme at andre titler på undervisnings- og forskerstillinger skal"
        " gis tilsvarende beskyttelse.",
    ),
    (
        "2005/nl-20050401-015",
        "Godkjenning etter denne bestemmelsen gir rett til å bruke den tittel som er fastsatt "
        "for den utdanningen det er jevnført med.",
    ),
    (
        "2005/nl-20050401-015",
        "Tittelen statsautorisert translatør kan bare benyttes av den som er gitt bevilling i "
        "henhold til denne bestemmelse.",
    ),
    (
        "2005/nl-20050401-015",
        "§ 3-2. Grader, yrkesutdanninger og titler",
    ),
    (
        "2005/nl-20050401-015",
        "§ 6-7. Enerett til bruk av visse stillingstitler",
    ),
    (
        "2005/nl-20050617-062",
        "Dersom det ikke eksisterer noen fast arbeidsplass eller hovedarbeidsplass skal "
        "arbeidsavtalen gi opplysning om at arbeidstakeren arbeider på forskjellige steder, og "
        "oppgi forretningsadressen eller eventuelt hjemstedet til arbeidsgiver, en beskrivelse "
        "av arbeidet eller arbeidstakerens tittel, stilling eller arbeidskategori, tidspunktet "
        "for arbeidsforholdets begynnelse, forventet varighet dersom arbeidsforholdet er "
        "midlertidig, eventuelle prøvetidsbestemmelser, jf.",
    ),
    (
        "2006/nl-20060519-016",
        "Organet skal snarast etter at søknadsfristen er gått ut, setje opp ei søkjarliste som "
        "skal innehalde namn, alder, stilling eller yrkestittel og bustad- eller arbeidskommune"
        " for kvar søkjar.",
    ),
    (
        "2006/nl-20060630-050",
        "Denne meldingen skal inneholde SCE-foretakets firma, nummer og registreringsdato og "
        "-sted, offentliggjøringsdato og -sted og publikasjonens tittel, SCE-foretakets "
        "forretningskontor og dets virksomhetssektor.",
    ),
    (
        "2007/nl-20070629-073",
        "(1) Tittelen «eiendomsmegler» kan bare benyttes av personer som har "
        "eiendomsmeglerbrev, jf.",
    ),
    (
        "2007/nl-20070629-073",
        "(3) Tittelen «eiendomsmeglerfullmektig» kan bare benyttes av personer med "
        "eiendomsmeglereksamen, jf.",
    ),
    (
        "2007/nl-20070629-073",
        "§ 4-5. Tittel",
    ),
    (
        "2008/nl-20080509-033",
        "Personell som har rett til å utøve yrke som helsepersonell midlertidig i Norge uten "
        "norsk autorisasjon, lisens eller spesialistgodkjenning, kan benytte den "
        "yrkesbetegnelsen de benytter i det landet de er etablert, på en slik måte at tittelen "
        "ikke forveksles med tilsvarende norsk tittel.",
    ),
    (
        "2008/nl-20080509-033",
        "Rett til å bruke norsk tittel har også annet personell som har rett til å utøve yrke "
        "som helsepersonell midlertidig i Norge uten norsk autorisasjon, lisens eller "
        "spesialistgodkjenning, dersom norsk autorisasjonsmyndighet har kontrollert "
        "vedkommendes yrkeskvalifikasjoner.",
    ),
    (
        "2008/nl-20081219-120",
        "Bare den som har autorisasjon, lisens eller spesialistgodkjenning i medhold av denne "
        "loven, har rett til å benytte slik tittel som er fastsatt for vedkommende gruppe av "
        "dyrehelsepersonell.",
    ),
    (
        "2008/nl-20081219-120",
        "Dyrehelsepersonell som ikke er veterinærer, men som har rett til å arbeide midlertidig"
        " som dyrehelsepersonell uten norsk autorisasjon, skal benytte sine utenlandske titler.",
    ),
    (
        "2009/nl-20090619-071",
        "Den tilsatte bestyreren skal anses som apoteker for filialapoteket og ha tittelen "
        "apoteker, dersom vilkårene i § 3-2 første ledd er oppfylt.",
    ),
    (
        "2009/nl-20090619-071",
        "Kommersiell bruk av ordsammensetninger som inneholder denne tittelen, er ikke tillatt.",
    ),
    (
        "2009/nl-20090619-071",
        "Tittelen apoteker må ikke brukes av noen som ikke er apoteker etter denne loven.",
    ),
    (
        "2010/nl-20100326-008",
        "Et varemerke kan ikke registreres uten samtykke av vedkommende rettighetshaver hvis: "
        "bruk av merket ville krenke en annens rett her i riket til et varemerke eller "
        "foretaksnavn eller annet forretningskjennetegn, merket er egnet til å forveksles med "
        "et varemerke, foretaksnavn eller annet forretningskjennetegn som en annen har tatt i "
        "bruk som kjennetegn for varer eller tjenester før søkeren og fortsatt bruker, og "
        "søkeren kjente til bruken da søknaden om registrering ble innlevert, slik at "
        "leveringen dermed må anses å ha skjedd i strid med god forretningsskikk, merket "
        "inneholder noe som er egnet til å oppfattes som en annens navn, kunstnernavn eller "
        "portrett, med mindre det åpenbart siktes til en forlengst avdød person, merket "
        "inneholder noe som er egnet til å oppfattes som den særpregede tittelen på en annens "
        "beskyttede åndsverk, eller krenker en annens rett her i riket til et åndsverk eller et"
        " fotografisk bilde eller en design, eller merket krenker en annens rett her i riket "
        "til en betegnelse som er beskyttet i forskrift etter lov 17. juni 1932 nr. 6 om "
        "kvalitetskontroll med landbruksvarer m.v. eller lov 19. desember 2003 nr. 124 om "
        "matproduksjon og mattrygghet mv.",
    ),
    (
        "2015/nl-20150213-009",
        "Departementet fastsetter forskrift om bruk av titlene ambassadør, ministerråd, "
        "ambassaderåd, ambassadesekretær, attaché, generalkonsul, konsul, visekonsul og "
        "konsularagent.",
    ),
    (
        "2016/nl-20160617-069",
        "(7) Den som forsettlig eller uaktsomt tildeler eller bruker en tittel, alene eller som"
        " en del av en annen tittel, uten å ha rett til dette etter første eller femte ledd i "
        "denne paragrafen, eller i strid med forbud gitt i medhold av sjette ledd, kan ilegges "
        "overtredelsesgebyr av departementet.",
    ),
    (
        "2017/nl-20170616-069",
        "Departementet kan gi forskrift om bruk av akademisk tittel, yrkestittel og unntak fra "
        "regelen.",
    ),
    (
        "2017/nl-20170616-069",
        "Departementet kan gi forskrift om midlertidig tjenesteytelse, herunder bruk av "
        "lovbeskyttet tittel, informasjon til tjenestebrukere og delvis adgang til yrker.",
    ),
    (
        "2017/nl-20170616-069",
        "En yrkesutøver som er godkjent etter denne loven skal ha rett til å benytte "
        "hjemstatens akademiske tittel.",
    ),
    (
        "2017/nl-20170616-069",
        "Er yrkestittelen beskyttet i Norge, kan yrkesutøveren som er godkjent etter loven, "
        "bruke yrkestittelen og eventuelle forkortelser som gjelder i Norge.",
    ),
    (
        "2017/nl-20170616-069",
        "Hvis yrkesutøveren kun har fått delvis adgang til et yrke, må yrkesutøveren benytte "
        "hjemstatens yrkestittel.",
    ),
    (
        "2017/nl-20170616-069",
        "I denne loven betyr lovregulert yrke: en eller flere former for yrkesvirksomhet som er"
        " underlagt lov- eller forskriftsfestede krav om bestemte yrkeskvalifikasjoner, eller "
        "hvor bruken av en yrkestittel ved lov eller forskrift er begrenset til innehavere av "
        "en gitt yrkeskvalifikasjon yrkeskvalifikasjoner: kvalifikasjoner bekreftet ved et "
        "kvalifikasjonsbevis, et kursbevis eller yrkeserfaring kvalifikasjonsbevis: vitnemål, "
        "attester og annen dokumentasjon utstedt av en myndighet utpekt i henhold til lover "
        "eller forskrifter i vedkommende medlemsstat, og som dokumenterer en bestått "
        "yrkesrettet opplæring som i hovedsak er ervervet i en EØS-stat eller Sveits ansvarlig "
        "myndighet: myndighet eller organ som er særlig bemyndiget til å utstede eller motta "
        "kvalifikasjonsbevis og andre dokumenter eller opplysninger, og til å motta søknader og"
        " treffe beslutninger som nevnt i denne loven lovregulert utdanning: utdanning som er "
        "særlig rettet mot utøvelsen av et bestemt yrke og som omfatter ett eller flere kurs, "
        "eventuelt supplert med yrkesrettet opplæring, en praktisk prøveperiode eller "
        "yrkespraksis hvis nivå og struktur er fastsatt ved lov eller forskrift yrkeserfaring: "
        "faktisk og lovlig utøvelse av det aktuelle yrket i annen EØS-stat eller Sveits "
        "prøveperiode: utøvelse av et lovregulert yrke under tilsyn av en kvalifisert utøver av"
        " dette yrket og eventuelt etterfulgt av videreutdanning egnethetsprøve: en prøve "
        "avgrenset til søkerens faglige kunnskaper som gjennomføres av ansvarlig myndighet i "
        "vertsstaten med sikte på å vurdere søkerens evne til å utøve et lovregulert yrke i "
        "nevnte EØS-stat eller Sveits etableringsstat: den staten hvor yrkesutøveren utøver "
        "eller har utøvd sitt yrke vertsstat: den staten hvor yrkesutøveren har søkt om å utøve"
        " sitt yrke enten ved midlertidig tjenesteytelse eller ved etablering hjemstat: den "
        "staten hvor yrkesutøveren har ervervet sine yrkeskvalifikasjoner europeisk "
        "profesjonskort: et elektronisk sertifikat som dokumenterer at yrkesutøveren enten "
        "oppfyller alle nødvendige betingelser for midlertidig tjenesteytelse i vertsstaten, "
        "eller godkjenning av yrkeskvalifikasjoner for etablering i vertsstaten Det indre "
        "markeds informasjonssystem (IMI): EUs database til informasjonsutveksling mellom "
        "ansvarlige myndigheter i EØS-statene.",
    ),
    (
        "2017/nl-20170616-069",
        "§ 16. Bruk av akademisk tittel og yrkestittel",
    ),
    (
        "2018/nl-20180615-040",
        "§ 106. Forbud mot å bruke tittel mv. som kan forveksles med annet åndsverk",
    ),
    (
        "2018/nl-20180622-076",
        "Hvis filialapotekets bestyrer ikke oppfyller vilkårene for egen driftskonsesjon, skal "
        "filialapoteket anses å ligge under driftskonsesjonen til den apoteker som ved lovens "
        "ikrafttredelse var bevillingshaver til filialapoteket, og bestyreren skal ha tittelen "
        "apotekbestyrer.",
    ),
    (
        "2020/nl-20201120-128",
        "Dokumentasjon for strukturert opplæring skal være utarbeidet av den som arrangerer "
        "opplæringen og skal inneholde navn på arrangøren og den som står for opplæringen, "
        "tittelen på opplæringen, en kort beskrivelse av det faglige innholdet, dato for "
        "gjennomføring, antall timer deltakelse og opplæringsformen.",
    ),
    (
        "2020/nl-20201120-128",
        "For strukturert opplæring skal oversikten angi arrangør, tittelen på opplæringen og "
        "dato for gjennomføring.",
    ),
    (
        "2020/nl-20201120-128",
        "Tittelen statsautorisert revisor kan bare benyttes av godkjente revisorer.",
    ),
    (
        "2020/nl-20201120-128",
        "§ 3-7. Revisortitler",
    ),
    (
        "2021/nl-20210528-049",
        "Opplysningene skal så langt det er mulig omfatte tittel på verk eller arbeider, navn "
        "på rettighetshaveren, forlegger og utgiver samt andre relevante opplysninger som kan "
        "bidra til å finne frem til rettighetshaveren.",
    ),
    (
        "2021/nl-20210611-079",
        "Bevillingen gir rett til å bruke tittelen statsautorisert tolk.",
    ),
    (
        "2021/nl-20210611-079",
        "Tittelen skal ikke brukes om tolking på andre språk enn det språket bevillingen "
        "gjelder for.",
    ),
    (
        "2022/nl-20220325-014",
        "De som på det tidspunktet loven trer i kraft, bruker titlene manuellterapeut, "
        "naprapat, osteopat eller paramedisiner, kan fortsatt bruke titlene inntil de eventuelt"
        " får endelig avslag på søknad om autorisasjon som manuellterapeut, naprapat, osteopat "
        "eller paramedisiner.",
    ),
    (
        "2022/nl-20220325-014",
        "Retten til å bruke titlene faller likevel bort dersom det ikke er søkt om autorisasjon"
        " som manuellterapeut, naprapat, osteopat eller paramedisiner innen 12 måneder etter at"
        " det er åpnet for slik søknad.",
    ),
    (
        "2022/nl-20220512-028",
        "(1) Bare personer med norsk advokatbevilling har rett til å benytte tittelen advokat.",
    ),
    (
        "2022/nl-20220512-028",
        "(1) Den som har juridisk embetseksamen eller mastergrad i rettsvitenskap, kan bruke "
        "tittelen jurist.",
    ),
    (
        "2022/nl-20220512-028",
        "(2) Personer med utenlandsk advokatbevilling som utøver advokatvirksomhet i Norge "
        "etter §§ 8 eller 9, kan benytte sin utenlandske advokattittel.",
    ),
    (
        "2022/nl-20220512-028",
        "(2) Personer med yrkeskvalifikasjoner fra en annen EØS-stat eller Sveits kan søke om "
        "godkjenning av sine yrkeskvalifikasjoner etter reglene i yrkeskvalifikasjonsloven og "
        "benytte tittelen jurist når vedkommende er godkjent av Advokattilsynet.",
    ),
    (
        "2022/nl-20220512-028",
        "(3) Personer med juridisk utdanning fra en stat utenfor EØS kan oppgi sin utenlandske "
        "tittel.",
    ),
    (
        "2022/nl-20220512-028",
        "(4) Departementet kan gi forskrift om adgangen til å bruke tittelen jurist på grunnlag"
        " av juridisk utdanning fra en annen stat.",
    ),
    (
        "2022/nl-20220512-028",
        "Det skal fremgå at tittelen ikke er norsk.",
    ),
    (
        "2022/nl-20220512-028",
        "Tittelen skal angis på språket i landet der bevillingen er utstedt, og det skal fremgå"
        " klart at bevillingen ikke er norsk.",
    ),
    (
        "2022/nl-20220512-028",
        "§ 67. Bruk av juristtittelen",
    ),
    (
        "2022/nl-20220512-028",
        "§ 7. Bruk av advokattittelen",
    ),
    (
        "2022/nl-20221216-090",
        "Dokumentasjon for strukturert opplæring skal være utarbeidet av den som arrangerer "
        "opplæringen, og skal inneholde navn på arrangøren og den som står for opplæringen, "
        "tittelen på opplæringen, en kort beskrivelse av det faglige innholdet, dato for "
        "gjennomføring, antall timer deltakelse og opplæringsformen.",
    ),
    (
        "2022/nl-20221216-090",
        "Tittelen statsautorisert regnskapsfører kan bare benyttes av person som har "
        "godkjenning etter første ledd.",
    ),
    (
        "2023/nl-20230616-062",
        "(1) Et listeforslag skal ha en overskrift og må inneholde opplysninger om hvilket valg"
        " listeforslaget gjelder for hvilke kandidater som stiller til valg på listeforslaget "
        "hvem som har skrevet under på listeforslaget.",
    ),
    (
        "2023/nl-20230616-062",
        "(2) Overskriften på listeforslaget skal angi det partiet eller den gruppen som har "
        "satt frem forslaget.",
    ),
    (
        "2023/nl-20230616-062",
        "(3) Fristen for å klage på distriktsvalgstyrets, fylkesvalgstyrets eller valgstyrets "
        "vedtak om å godkjenne eller forkaste et listeforslag er syv dager etter at "
        "overskriftene på de godkjente valglistene er kunngjort.",
    ),
    (
        "2023/nl-20230616-062",
        "Hvis listeforslaget er satt frem av et registrert politisk parti, skal overskriften "
        "være partiets registrerte navn.",
    ),
    (
        "2023/nl-20230616-062",
        "Overskriften må ellers ikke kunne forveksles med navnet på et registrert politisk "
        "parti eller en registrert samepolitisk enhet eller med overskriften på andre "
        "listeforslag i samme valgdistrikt.",
    ),
    (
        "2023/nl-20230616-062",
        "Valgmyndighetene skal kunngjøre hva som er overskriftene på valglistene og hvor "
        "listene er lagt ut.",
    ),
    (
        "2024/nl-20240308-009",
        "Den som er avskjediget eller fradømt sin stilling som professor, har ikke rett til å "
        "bruke stillingstittelen professor.",
    ),
    (
        "2024/nl-20240308-009",
        "Den som forsettlig eller uaktsomt bruker tittelen professor i strid med denne "
        "paragrafen, alene eller som del av en tittel, kan straffes med bøter.",
    ),
    (
        "2024/nl-20240308-009",
        "Den som har hatt stilling som professor i minst ti år, eller som etter kortere "
        "tjenestetid blir pensjonert fra en slik stilling, har rett til å bruke tittelen etter "
        "fratreden fra stillingen.",
    ),
    (
        "2024/nl-20240308-009",
        "Den som i strid med paragrafen forsettlig eller uaktsomt bruker en slik tittel, alene "
        "eller som en del av en tittel, kan straffes med bøter.",
    ),
    (
        "2024/nl-20240308-009",
        "Departementet gir forskrift om hvilke grader og yrkesutdanninger en institusjon kan "
        "gi, om omfanget av studier som fører til en grad eller yrkesutdanning, og hvilken "
        "tittel graden eller yrkesutdanningen gir rett til.",
    ),
    (
        "2024/nl-20240308-009",
        "Departementet kan gi forskrift om at andre titler på undervisnings- og "
        "forskningsstillinger skal gis tilsvarende beskyttelse.",
    ),
    (
        "2024/nl-20240308-009",
        "Departementet kan ilegge overtredelsesgebyr til den som forsettlig eller uaktsomt "
        "tildeler eller bruker en tittel alene eller som en del av en annen tittel uten å ha "
        "rett til det.",
    ),
    (
        "2024/nl-20240308-009",
        "Dersom graden blir godkjent, har søkeren rett til å bruke tittelen som er fastsatt for"
        " studiet som den utenlandske utdanningen er jevngod med.",
    ),
    (
        "2024/nl-20240308-009",
        "Stillingstittelen professor kan bare brukes om stillinger på høyeste vitenskapelige "
        "eller kunstneriske nivå ved universiteter og høyskoler.",
    ),
    (
        "2024/nl-20240308-009",
        "Titler etter §§ 3-7 til 3-9 kan bare brukes ved oppnådd grad eller ved godkjenning av "
        "utenlandsk utdanning som er faglig jevngod med norsk grad etter § 9-4. Det er forbudt "
        "å bruke titler som uriktig gir inntrykk av å være av samme karakter som disse titlene,"
        " eller som kan forveksles med dem.",
    ),
    (
        "2024/nl-20240308-009",
        "Tittelen statsautorisert translatør kan bare brukes av den som er gitt bevilling etter"
        " første ledd, og kan bare brukes i forbindelse med oversettelse til og fra de språkene"
        " som bevillingen gjelder for.",
    ),
    (
        "2024/nl-20240308-009",
        "§ 3-10. Forbud mot misbruk av gradstitler",
    ),
    (
        "2024/nl-20240308-009",
        "§ 3-8. Grader, titler og yrkesutdanninger",
    ),
    (
        "2024/nl-20240308-009",
        "§ 7-9. Enerett til bruk av visse stillingstitler",
    ),
    (
        "2024/nl-20240621-042",
        "Tittelen bærekraftsrevisor kan bare benyttes av statsautorisert revisor med "
        "tilleggsgodkjenning etter § 3-1 annet ledd.",
    ),
    (
        "2025/nl-20250620-101",
        "Departementet kan gi forskrift om hvilke titler som er beskyttet.",
    ),
    (
        "2025/nl-20250620-101",
        "Titler etter §§ 3-7 til 3-9 kan bare brukes ved oppnådd grad eller ved godkjenning av "
        "utenlandsk utdanning som faglig jevngod med norsk grad etter § 9-4. Det er forbudt å "
        "bruke titler som uriktig gir inntrykk av å være av samme karakter som disse titlene, "
        "eller som kan forveksles med dem.",
    ),
)
PINNED_SENTENCES = frozenset(sentence for _, sentence in PINNED_PROSE)
