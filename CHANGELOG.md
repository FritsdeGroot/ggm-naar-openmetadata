# Changelog

Alle noemenswaardige wijzigingen aan dit project worden in dit bestand vastgelegd.

Het formaat is gebaseerd op [Keep a Changelog](https://keepachangelog.com/nl/1.1.0/)
en dit project volgt [Semantic Versioning](https://semver.org/lang/nl/).

## [Unreleased]

## [1.3.1] - 2026-12-18

Correctie op v1.3.0, gevonden bij de upgrade van de demo naar GGM 3.0.0.

### Gecorrigeerd
- `data/v3.0.0/ggm_pad_naar_domain.json`: GGM 3.0.0 heeft **Jeugdbescherming en
  reclassering** als eigen subdomein van Sociaal domein. De regel voor
  `6 Sociaal Domein > Jeugdbescherming en reclassering` verwees nog naar
  Wmo en Jeugd (uit de tijd van 2.5.1), waardoor het nieuwe domein leeg bleef. De
  vier objecttypen (Informering, Leefgebied, Zorgelijke Situatie, Zorgmelding)
  komen nu in het eigen domein.

### Toegevoegd
- `ggm_naar_openmetadata_domains.py`: na het aanmaken een controle op subdomeinen
  uit de SKOS waar geen regel in `ggm_pad_naar_domain.json` naar verwijst (die
  blijven leeg). Alleen een melding; nieuwe optie `--mapping`. In GGM 3.0.0 meldt
  hij daarna alleen nog Burgerzaken (Bestuur, Politiek en Ondersteuning), waar het
  GGM geen objecttypen in heeft.

Getest op OpenMetadata 2.1.1 (test-VM en demo, 18-12-2026): de vier objecttypen
in het eigen domein, 0 fouten; 25 tests.

## [1.3.0] - 2026-12-18

Voor de officiële release van GGM 3.0.0 (tag `v3.0.0`, 16-12-2026). De aantallen
zijn gemeten op OpenMetadata 2.1.1 (test-VM, 18-12-2026).

### Toegevoegd
- `extract_ggm_qea.py`: extractie uit de EA-repository (`.qea`, een
  SQLite-database) in plaats van de XMI-export. Het GGM-team leest zijn eigen
  pijplijn sinds 29-10-2026 uit de `.qea`; de XMI is daar "alleen nog een
  download" en kan achterlopen. Het script schrijft dezelfde
  bestanden in `data/<versie>/` als `extract_ggm.py`; de loaders werken
  ongewijzigd. De `.qea` en `mkdocs.yml` worden uit de GGM-repo gedownload
  (`--versie`, `--branch`) of lokaal gelezen (`--qea`, `--mkdocs`).
  Pariteit met de XMI (GGM 2.5.1): dezelfde 947 objecttypen (EAID, naam, pad,
  definitie, volgorde) en 1.381 relaties in alle velden. De verschillen zijn
  verklaard en op elk punt schoner:
  - 28 rolnamen van associaties worden geen attribuut meer (de XMI zet ze als
    `ownedAttribute` in de klasse, bijv. "Besluit zaak", "Betrokkene rol");
  - de toelichting van 130 objecttypen zonder `#NOTES#`-resten of ruis uit de
    profieltoepassing;
  - de 265 attributen zonder GUID krijgen hun type, 109 een waardelijst en 2
    een definitie (de XMI leverde die niet);
  - 31 waardelijsten en 9 types die door een spatie of regeleinde in een
    enumeratie- of typenaam werden gemist.
- `data/v3.0.0/`: handmatige bestanden voor GGM 3.0.0. In
  `ggm_naam_disambiguatie.json` twee regels voor Team (nieuw: Team in Model
  Samenwerkomgeving naast Team in Model Jeugd en Wmo Generiek); de regel voor
  Vordering in Model VTH vervalt.

- **Omschrijvingen volgen het GGM zonder lokale aanpassingen te overschrijven.**
  Nieuwe optie `--omschrijvingen` met drie standen: `behouden`, `ggm-volgen`
  (standaard) en `overschrijven` (= `--forceer-omschrijving`). Bij `ggm-volgen`
  wordt een omschrijving bijgewerkt naar het GGM, tenzij hij lokaal is aangepast.
  Die blijft staan; is het GGM sindsdien gewijzigd, dan komt de term met de
  lokale, vorige en nieuwe tekst in het runrapport
  (`omschrijving_lokaal_ggm_gewijzigd`), zodat de gemeente kan kiezen. Lokale
  aanpassingen worden herkend aan de nieuwe custom property
  `ggmOmschrijvingHash`; in bestaande catalogi eenmalig via de
  versiegeschiedenis (wie zette de omschrijving het laatst: een pipeline-account
  of iemand anders; `--pipeline-accounts`).

- **Verweesde termen afhandelen (`--verweesd`, #23).** Een term waarvan de
  `ggmEaId` niet meer in het GGM staat, bleef tot nu toe als gewone term staan
  (bij GGM 3.0.0: 378, onder meer in IMBOR 2025 verwijderde attributen). Nieuwe
  optie, alleen bij `--alle`:
  - `deprecated` (standaard): `entityStatus` Deprecated. De term blijft met zijn
    aanvullingen en classificaties, is in de UI en de zoekresultaten als
    vervallen te herkennen en kan niet meer nieuw aan een asset worden
    gekoppeld;
  - `verwijderen`: definitief verwijderen (hard delete, met attributen), voor
    een omgeving zonder lokale gegevens zoals een demo. Een objecttype met een
    attribuut dat nog in het GGM staat, blijft staan (melding);
  - `laten`: alleen melden (gedrag t/m v1.2.0).
  De correctie voor attribuutnamen in "oude stijl" (van vóór v1.1) slaat termen
  met een `ggmEaId` voortaan over. Anders hernoemde een volgende lading de
  verweesde attributen van een hernoemd objecttype (bijv. "Overbruggingsobject
  aanleghoogte" onder Overbrugging), en zette de workflow hun status terug naar
  Approved.
  Runrapport: `verweesd_deprecated`, `verweesd_al_deprecated`,
  `verweesd_verwijderd`, `verweesd_niet_gemarkeerd`, `verweesd_niet_verwijderd`.
- **Controle op de goedkeuringsworkflow (OpenMetadata 2.1).** De loader meldt de
  stand van `GlossaryTermApprovalWorkflow` en de reviewers van de woordenlijst.
  In OpenMetadata 2.1 is de lifecycle-status van een term eigendom van die
  workflow: Deprecated zetten kan alleen met de workflow opgeschort (anders
  403). Bovendien start elke bijgewerkte term de workflow; met reviewers wordt
  dat per term een goedkeuringstaak (bij GGM 3.0.0 ruim 3.000). Heeft de
  woordenlijst reviewers en is de workflow actief, dan stopt de lading vooraf,
  tenzij `--workflow-actief-toestaan`. Laad een nieuwe GGM-versie daarom in een
  servicewindow met de workflow opgeschort (zie de wiki, upgradeprocedure).

### Gewijzigd
- **Standaardgedrag omschrijvingen.** Tot en met v1.2.0 bleef de omschrijving
  van een bestaande term zonder `--forceer-omschrijving` ongewijzigd, ook als het
  GGM hem had gewijzigd; alleen `ggmInhoudHash` en het runrapport lieten de
  wijziging zien. Nu is `ggm-volgen` de standaard. Wie het oude gedrag wil:
  `--omschrijvingen behouden`.
- **Herstelde EAID's (GGM 3.0.0).** In GGM 2.5.1 was de GUID van 58
  IMBOR-objecttypen één teken te kort; in 3.0.0 is er een `0` achter gezet. De
  loader herkent die vorm (`om_ggm_metadata.afgekapte_eaid`), behandelt beide als
  hetzelfde element en zet `ggmEaId` op de nieuwe waarde (runrapport:
  `eaid_hersteld`). Ook de relatie-administratie in `ggmRelatiesData` wordt zo
  gelezen. Zonder deze regel gaven de 58 een naamconflict, werden hun 668
  attributen overgeslagen en verwijderde de relatiestap 64 lijnen ten onrechte.
- **Hernoemen naar een bezette naam (#18).** Wordt een element via zijn EAID
  hernoemd naar een naam die nog door een verweesde term wordt gebruikt (zijn
  EAID staat niet meer in het GGM), dan krijgt die term eerst de toevoeging
  ` (vervallen)`; bij een objecttype gaan zijn attributen mee
  (`<naam> (vervallen) <attribuut>`). De term wordt niet verwijderd. Staat de
  andere term nog in het GGM, dan blijft het een fout om handmatig te beoordelen.
  GGM 3.0.0: Bemiddelingstraject → Bemiddelingsactiviteit (GGM-issue #57).
- Fouten worden niet meer stil overgeslagen (#18): het runrapport heeft
  `fouten`, `hernoemen_mislukt` en `attributen_overgeslagen` (attributen van een
  objecttype dat niet verwerkt kon worden), en de samenvatting telt ze.
- `verweesd` in het runrapport betekent nu: de `ggmEaId` staat niet in de
  bronbestanden van deze lading (#18). Wat wel in de bron staat maar door een
  fout niet is verwerkt, staat apart onder `niet_verwerkt`. Verweesd wordt ook
  bij `--domein` bepaald.
- De correctie-pass voor de disambiguatie hernoemt een term alleen als hij bij
  hetzelfde GGM-element hoort (EAID), en slaat regels over voor objecttypen die
  niet in de release staan. Zo hangt het hernoemen van Team niet af van de
  volgorde in het mappingbestand.
- **Beschrijving van custom properties wordt bijgewerkt.** Tot en met v1.2.0
  maakte de pipeline een custom property alleen aan als die ontbrak; een
  aangepaste beschrijving kwam dus alleen in nieuwe catalogi. Nu werkt
  `ensure_custom_properties` de beschrijving van een bestaande property bij als
  die afwijkt (melding in de uitvoer; mislukt het, dan een waarschuwing en gaat
  de lading door). Eerste toepassing: `ggmEaId` noemt niet meer alleen de
  GGM-XMI, maar "het GGM (uit de XMI-export of het EA-bestand .qea)".
- **`extract_ggm.py` stopt vanaf GGM 3.0.0.** Bij een versie of branch vanaf
  3.0.0 stopt het script vóór het downloaden en verwijst het naar
  `extract_ggm_qea.py`. Zonder deze controle zou `--versie v3.0.0` zonder
  waarschuwing de XMI uit `v3.0.0/` laden, die op 22-11-2026 nog van
  21-01-2026 was. Met `--xmi-toestaan` (of een lokaal bestand via `--xmi`) kan
  het toch, met een waarschuwing. Bij een ref zonder versienummer (zoals
  `master`) volgt alleen een melding.
- Tagged values op relaties worden gelezen via dezelfde normalisatie als
  objecttypen en attributen (hoofdletters, koppeltekens, spaties). Voorbereiding
  op GGM 3.0.0, waarin tagnamen worden gelijkgetrokken (#16).
- Memo-tags in de XMI: de inhoud wordt uit het notitieveld gelezen in plaats van
  de waarde `<memo>`. Lege waarden, `-`, `nan` en de omschrijving van de tag uit
  het MIM-profiel tellen als geen waarde (#16).
- `data/*/relaties.json` staat in `.gitignore`,
  net als de andere gegenereerde bronbestanden.

### Opgelost
- **Naamconflict bij een nieuw objecttype (#22).** In de testlading van GGM
  3.0.0 werden twee nieuwe IMBOR-objecttypen niet aangemaakt, met hun
  attributen:
  - *Verkeerslicht*: de oude term (Beheer Openbare Ruimte, vervallen in 3.0.0)
    was verweesd, maar de naam werd alleen vrijgemaakt als een bestaand element
    werd hernoemd (#18), niet voor een nieuw element. Nu krijgt een verweesde
    term die een nieuw element in de weg zit ook " (vervallen)" (attributen
    gaan mee).
  - *Geo-object*: OpenMetadata behandelt termnamen hoofdletterongevoelig, de
    index van de loader niet. "Geo-object" botste met "Geo-Object", dat in 3.0.0
    "IMGeo-object" heet maar pas later in de run werd hernoemd. De index
    vergelijkt namen nu hoofdletterongevoelig, en een term die in het GGM al een
    andere naam heeft, wordt vooraf hernoemd als een ander element zijn naam
    nodig heeft (runrapport: `hernoemd_via_eaid` met `"vooraf": true`).
  - Een soft-verwijderde term houdt in OpenMetadata zijn naam bezet. De loader
    haalt die termen nu ook op en meldt zo'n geval als conflict ("definitief
    verwijderen of herstellen") in plaats van een 400 bij het aanmaken.
  Een echt conflict (de bezettende term staat onder die naam in het GGM) blijft
  een fout, met de reden in `eaid_conflicten`.
- **Attribuut naar een ander objecttype verplaatst (#21).** In GGM 3.0.0 zijn
  34 attributen met behoud van hun EAID naar een ander objecttype verplaatst,
  vooral binnen de hiërarchie van IMBOR 2025 (bijv. Pomp model → Installatie
  modelnaam, Beheerobject jaarVanAanleg → FysiekObject aanlegjaar) en in HR
  (Dienstverband → Aanstellingscontract). Tot nu toe meldde de loader een fout
  en liet het attribuut onder het oude objecttype staan. Nu verplaatst hij de
  term met `PUT /api/v1/glossaryTerms/{id}/moveAsync`, wacht tot OpenMetadata
  de verplaatsing heeft doorgevoerd (asynchroon; `VERPLAATS_TIMEOUT` 120 s) en
  hernoemt hem daarna via de EAID. Id, `ggmEaId`, versiegeschiedenis en lokale
  aanvullingen blijven behouden (getest op OpenMetadata 2.1.1). Runrapport:
  `verplaatst` (van/naar) en `verplaatsen_mislukt` (met reden); alleen een
  mislukte verplaatsing telt als fout.
- `tests/`: nagebootste OpenMetadata (`fake_om.py`) en tests voor deze
  scenario's (`python3 -m unittest discover -s tests -v`).

### Verwijderd
- De conceptpagina's in `docs/wiki/` zijn
  verwijderd; de wiki van de repository is leidend.

### Gevolgen bij herladen
- **GGM 3.0.0 na 2.5.1** (officiële release, test-VM met OpenMetadata 2.1.1,
  18-12-2026; catalogus zoals na een lading van 2.5.1 met v1.2.0). In de bron
  staan 1.472 objecttypen en 5.824 attributen; IMBOR 2025 is volledig
  opgenomen (Model Basis IMBOR: 58 → 563 objecttypen).
  - 58 EAID's hersteld (IMBOR-klassen met een afgekapte GUID in 2.5.1);
  - 159 termen hernoemd via de EAID, onder meer Dienstverband →
    Arbeidsovereenkomst, Overbruggingsobject → Overbrugging, de 34 verplaatste
    attributen en de zes bestaande termen die door nieuwe naamcollisies een
    toevoeging krijgen (Contact (Economie), Container (Afval), Gebouw (Bouwen
    en Wonen), Kunstwerkdeel (RSGB), Object (RGBZ), Tunneldeel (RSGB));
  - 34 attributen naar een ander objecttype verplaatst (#21);
  - 13 namen vrijgemaakt (` (vervallen)`), onder meer het oude Verkeerslicht;
    Geo-Object werd vooraf IMGeo-object, zodat het nieuwe Geo-object kon
    worden aangemaakt (#22);
  - 3.833 termen inhoudelijk gewijzigd, vooral attributen door de
    MIM-datatypen (bijv. AN80 → CharacterString) en bijgewerkte definities;
  - 378 termen verweesd: 14 vervallen objecttypen met hun attributen, in IMBOR
    2025 verwijderde attributen, restanten van samengevoegde attributen en de
    28 rolnamen die alleen de XMI als attribuut gaf. Controle: 364 verweesde
    attributen − 28 rolnamen = 336, gelijk aan "Attributen −336" in
    `GGM_Changes.md` van het GGM-team. Met `--verweesd deprecated` op
    Deprecated gezet, met `--verweesd verwijderen` definitief verwijderd;
  - relaties: 2.380 lijnen, 1.086 erbij, 50 vervallen;
  - 0 conflicten en 0 fouten; een tweede lading doet 0 schrijfacties.
  - Duur: 1:30 uur met de goedkeuringsworkflow opgeschort, ongeveer 2:25 uur
    zonder (gemiddeld 237 tegen 411 ms per aanroep). Een lading zonder
    wijzigingen duurt ongeveer 2,5 minuut.
- **Eerste lading met deze versie:** `ggmOmschrijvingHash` wordt op elke term
  gezet (eenmalig één schrijfactie per term). Voor omschrijvingen die afwijken
  van het GGM vraagt de loader eenmalig de versiegeschiedenis op. Op de test-VM
  (GGM 3.0.0 na 2.5.1): 3.283 omschrijvingen bijgewerkt en evenzo vaak de
  versiegeschiedenis opgevraagd. Bij de proef met de werkversie van 3.0.0
  bleven drie handmatig aangepaste omschrijvingen staan: twee kwamen in het
  runrapport (het GGM wijzigde ze), één niet (ongewijzigd in het GGM).
- **Bronwissel alleen** (XMI → `.qea`, GGM 2.5.1, nagebootste OpenMetadata): 209
  objecttypen en 305 attributen inhoudelijk gewijzigd, 28 attribuuttermen
  verweesd (de rolnamen); verder niets. 517 schrijfacties, 0 fouten.
- **Alleen #16** (XMI, GGM 2.5.1): 314 attributen krijgen een toelichting uit
  het GGM. Hun `ggmInhoudHash` wijzigt en het runrapport meldt ze als
  inhoudelijk gewijzigd. Dit is geen wijziging in het GGM, maar het gevolg van
  het lezen van memo-tags. `relaties.json`: 39 relaties met een toelichting (was
  1, die onterecht `<memo>` bevatte) en een nieuw veld `tags` met alle tagged
  values per relatie. Niet zichtbaar in OpenMetadata.

### Upgraden vanaf 1.2.0
Maak eerst een back-up, zie de wikipagina *Back-up en restore*. Laad een nieuwe
GGM-versie in een **servicewindow**; zie de wikipagina over de upgradeprocedure.

1. Genereer de bronbestanden uit de `.qea`:
   `python3 extract_ggm_qea.py --versie v3.0.0`. `extract_ggm.py` stopt vanaf
   GGM 3.0.0, omdat de XMI kan achterlopen.
2. De handmatige bestanden voor 3.0.0 staan in `data/v3.0.0/`. Heb je die van
   2.5.1 zelf aangepast, neem je aanpassingen dan over.
3. Ga na onder welk account de pipeline eerder heeft geladen, bijvoorbeeld in de
   versiegeschiedenis van een GGM-term. Is dat een ander account dan het account
   waarmee je nu laadt, geef het dan op met `--pipeline-accounts`. Anders telt
   elke omschrijving die afwijkt van het GGM als lokale aanpassing en blijft die
   staan. De loader toont bij de start welke accounts hij gebruikt.
4. Begin het servicewindow: voorkom dat gebruikers inloggen, maak een back-up of
   snapshot en schort in OpenMetadata 2.1 de workflow
   `GlossaryTermApprovalWorkflow` op (Govern → workflows → menu → Opschorten).
   Zonder opschorten kunnen verweesde termen niet op Deprecated worden gezet en
   start elke bijgewerkte term de workflow; heeft de woordenlijst reviewers, dan
   stopt de lading vooraf.
5. Laad de domeinen: `python3 ggm_naar_openmetadata_domains.py --versie v3.0.0`.
6. Laad de termen:
   `python3 ggm_objecttypen_naar_openmetadata.py --versie v3.0.0 --alle
   --met-attributen --met-relaties --verweesd deprecated` (eventueel met
   `--pipeline-accounts`). Gebruik `--verweesd verwijderen` alleen in een
   omgeving zonder lokale gegevens, zoals een demo. Reken op ruim 1,5 uur.
7. Hervat de workflow en controleer de lading (tweede lading: 0 schrijfacties).
8. Beoordeel het runrapport: `omschrijving_lokaal_ggm_gewijzigd` (lokale
   omschrijving, terwijl het GGM de tekst wijzigde), `verplaatst`,
   `verweesd` en `verweesd_deprecated`/`verweesd_verwijderd`, en termen met de
   toevoeging ` (vervallen)`.
9. Beëindig het servicewindow.

Wil je de omschrijvingen houden zoals ze zijn (gedrag van v1.2.0), gebruik dan
`--omschrijvingen behouden`.

Getest op OpenMetadata 2.1.1 met GGM 2.5.1 → 3.0.0 (officiële release),
`--verweesd deprecated` en `--verweesd verwijderen` (18-12-2026); de
wijzigingen uit #16 ook op OpenMetadata 2.0.5.

## [1.2.0] - 2026-10-27

### Toegevoegd
- **Getypeerde relaties tussen objecttypen** (#1). Relaties worden geladen met
  de systeemtypen van OpenMetadata: generalisatie als `broader`/`narrower`,
  aggregatie en compositie als `partOf`/`hasPart`, associaties als `relatedTo`.
  Er worden geen eigen relatietypen aangemaakt en de relatietype-instellingen
  worden niet gewijzigd. GGM 2.5.1: 1.381 relaties, 1.344 lijnen in OpenMetadata.
- `relaties.json` (extract_ggm.py): alle relaties uit de GGM-XMI op EAID, met
  OpenMetadata-type en per uiteinde naam, rol en multipliciteit, plus de
  relaties die niet geladen kunnen worden en de reden.
- `om_ggm_relaties.py`: synchronisatie van de relaties als aparte stap na het
  laden van alle termen.
- Custom properties op glossaryTerm:
  - `ggmRelaties` (tabel): Relatie | Objecttype | Multipliciteit, voor de
    interface;
  - `ggmRelatiesData` (JSON): alle GGM-gegevens per relatie, en de administratie
    van de lijnen die de pipeline beheert.
- Optie `--ggm-leidend`: lokale afwijkingen in relaties herstellen volgens het
  GGM. Standaard worden ze alleen gemeld.
- Runrapport: blok `relaties` met aantallen, omgezette en vervallen lijnen,
  lokale afwijkingen en fouten.
### Gewijzigd
- `--met-relaties` gebruikt `relaties.json`. De pipeline beheert alleen haar
  eigen lijnen: relaties die een gemeente zelf toevoegt of wijzigt, blijven
  staan.
- De beschrijving van een objecttype toont relaties in secties: Supertype,
  Subtypen, Relaties en Relaties vanuit andere objecttypen, in de leesrichting
  van het GGM. Bestaande beschrijvingen worden bijgewerkt met
  `--forceer-omschrijving`.
### Opgelost
- De extractie las alleen associaties waarvan beide uiteinden als `ownedEnd`
  in de associatie stonden (ca. 39% in GGM 2.5.1) en geen generalisaties.
  Enterprise Architect zet navigeerbare uiteinden in de class.
- Het clone-commando in de README verwees naar een niet-bestaande repository
  (`ggm-naar-openmetadata-.git`).
### Verouderd
- `ggm_relaties_per_object.json` wordt nog gemaakt maar niet meer gebruikt als
  `relaties.json` aanwezig is. Het verdwijnt in een volgende versie.
### Documentatie
- Wikipagina's *Relaties tussen objecttypen* en *Back-up en restore*. Maak
  back-ups met een losse MySQL-client 8.3 of hoger: de mysqldump in de
  containers van OpenMetadata 2.0.2 is daarvoor ongeschikt (OpenMetadata
  #35194 en #18909). De README verwijst ernaar onder Vereisten.
- `docs/inventaris/relaties_inventaris_GGM_2.5.1.md`: inventarisatie van de
  relaties in GGM 2.5.1, met bevindingen per domein als vragen voor het
  GGM-team.
### Upgraden vanaf 1.1.0
1. Draai `extract_ggm.py` opnieuw, zodat `relaties.json` ontstaat.
2. Draai de loader met `--met-relaties`. De eerste run zet bestaande
   `relatedTo`-lijnen om waar het GGM een ander type geeft (65 in GGM 2.5.1),
   legt de ontbrekende relaties en vult de properties. Dit kost ongeveer
   2.100 extra API-aanroepen.
3. Een herlading zonder wijzigingen schrijft daarna niets.
Getest op OpenMetadata 2.0.2 met GGM 2.5.1.
 

## [1.1.0] - 2026-10-01

Getest op een lege OpenMetadata 2.0.2-omgeving: eerste lading ~17 min (~14.100 API-aanroepen), herlading zonder wijzigingen ~10 s, 0 fouten. Eén run volstaat; OpenMetadata toont relaties tweezijdig.

### Toegevoegd

- **EAID als matchsleutel**: `extract_ggm.py` neemt per objecttype en attribuut
  de Enterprise Architect-GUID (`ea_id`) op. Het laadscript zoekt bestaande
  termen eerst op `ggmEaId` en pas daarna op naam; is een element in het GGM
  hernoemd, dan wordt de term hernoemd met behoud van tags, classificaties en
  eigen aanpassingen.
- **Custom properties op glossaryTerm** (`om_ggm_metadata.py`): `ggmEaId`,
  `ggmRelease`, `ggmEersteRelease`, `ggmInhoudHash`, `ggmToelichting`,
  `ggmAuteur`, `gemmaType`. Worden idempotent aangemaakt bij de eerste run.
- **GEMMA-link** in het standaardveld References (naam `GEMMA: <naam>`) voor 502
  objecttypen; **synoniemen** uit het GGM in Synonyms (alleen toevoegen).
- **Inhoud-hash** per objecttype en attribuut, als betrouwbaar wijzigingssignaal.
  EA's eigen `version`/`modified` zijn daarvoor ongeschikt: in GGM 2.5.0 zijn ze
  voor 951 van de 953 objecttypen tegelijk gewijzigd door een bulkbewerking.
- **Runrapport** `data/<versie>/run_ggm_metadata_<tijd>.json`: hernoemingen via
  EAID, inhoudelijk gewijzigde elementen, naamconflicten, verplaatste attributen
  en (bij `--alle`) verweesde termen. Verweesde termen worden niet verwijderd.
- **Extractierapport** `ggm_extractie_rapport.json`: uitgesloten classes,
  duplicaten, definitiebron, attributen zonder EAID (265) en tagged-value-
  conflicten tussen spellingen (130, bijv. `GEMMA naam` vs `GEMMA-naam`).
- `ggm_modellen.json`: EA-packages met hun documentatie (korte domeindefinities).
- `ggm_xmi_metadata.py`: leest EA-extensie en profieltoepassingen uit en voegt
  tagspellingen samen (`GEMMA url`/`GEMMA-URL`/`GEMMA_url`).
- `ggm_eaid_migratie.py`: eenmalige migratie van v1.0.0-termen, standaard als
  droogloop.
- **Voortgang en hartslag** (`voortgang.py`): fasen met tijdstempel, een
  prefix per objecttype (`[ 123/947  13% | 05:12 | nog ~31m]`), een
  hartslagregel na 60 seconden zonder uitvoer (fase, positie, aantal
  API-aanroepen, eventueel lang lopende aanroep) en aan het eind de duur en
  het aantal API-aanroepen per fase. Uitvoer wordt per regel doorgegeven, ook
  bij `| tee`.
- API-aanroepen krijgen een time-out (10 s verbinden, 180 s lezen); GET-aanroepen
  worden bij 502/503/504 of een verbroken verbinding tot drie keer herhaald.
- `--glossary <naam>`: laden in een andere glossary, bijv. om naast een
  bestaande te testen. `--release`, `--zonder-ggm-metadata`.

### Gewijzigd

- **Definitiebron objecttypen**: de EA-documentatie is leidend (dit toont ook
  gemeentelijkgegevensmodel.nl), met terugval op `GEMMA definitie`.
- `list_all_glossary_terms` haalt alle termen gepagineerd op (was maximaal 1000).
- Bestaande termen worden één keer opgehaald voor zowel de correctie-pass als
  de EAID-index (was twee keer); pagina's van 500 termen met voortgang per pagina.

### Opgelost

- `extract_ggm.py` las alleen `GEMMA definitie`, waardoor opnieuw gegenereerde
  bronbestanden 546 van de 947 objecttypen zonder definitie opleverden. Met
  `--forceer-omschrijving` zou dat bestaande definities overschrijven. Nu nog 9
  objecttypen zonder definitie (ontbreekt in het GGM zelf).
- `OBSOLETE_TERMS` bevatte `Fractie` en `Rol`, bestaande GGM-objecttypen (Afval,
  HR). Verwijderd, en een term met `ggmEaId` of een actuele GGM-naam wordt nooit
  meer door de correctie-pass verwijderd.
- `clean_naam` zocht `REVERSE_CLEAN` pas op na het verwijderen van `/` en `.`,
  waardoor o.a. `Periodiek dienst Bijz. bijstand` niet werd omgezet.
- Verschil 947 vs 959 objecttypen (bekende beperking v1.0.0) verklaard: de 12
  extra termen zijn diagram-artefacten uit een oudere extractie
  (`ObjecttypeA`–`G`, `Detaillering...`, `OverigImgeo`). Toegevoegd aan
  `OBSOLETE_TERMS`.

## [1.0.0] - 2026-09-24

Eerste openbare release. Volledige pipeline voor het laden van GGM v2.5.1 in
OpenMetadata Community Edition.

### Toegevoegd

#### Domeinstructuur
- `ggm_naar_openmetadata_domains.py`: laadt 49 (sub)domeinen als OpenMetadata
  Domains met parent-hiërarchie, ontleend aan de GGM mkdocs.yml-navigatie
- `ggm_domeinen_naar_skos.py`: genereert `ggm_domeinen_skos.jsonld` (SKOS
  concept scheme) uit de GGM mkdocs.yml + domeindefinities
- `ggm_domeinen_skos.jsonld`: SKOS concept scheme voor 49 GGM-domeinen
- `ggm_definities.json`: domeindefinities afgeleid uit de GGM README.md

#### Objecttypen (glossary terms)
- `ggm_objecttypen_naar_openmetadata.py`: hoofdscript voor het laden van 959
  objecttypen als GlossaryTerms in glossary `GGM_Objecttypen`, elk gekoppeld aan
  hun laagste (sub)domein en getagd met hun hoofddomein
- `ggm_objecttypen.json`: 959 opgeschoonde objecttypen met naam, definitie, pad,
  attributen en domein
- `ggm_pad_naar_domain.json`: mapping van XMI-packagepad naar OpenMetadata
  Domain FQN
- `ggm_naam_disambiguatie.json`: disambiguatie van 136 objecttypen met
  niet-unieke namen (bijv. `Pand (BAG)` vs `Pand (RSGB)`)
- Classification `GGM_Hoofddomein` met 12 hoofddomein-tags
- Idempotente correctieronde: `rename_old_style_attribute_terms`,
  `rename_top_level_term`, `delete_term` voor OBSOLETE_TERMS en EXTRA_RENAMES

#### Attributen (child glossary terms)
- `ggm_attributen.json`: 4534 attributen verdeeld over 824 objecttypen, met naam,
  type, definitie, waardelijst (voor `uml:Enumeration`-types) en
  objecttype-referentie (voor `uml:Class`-types)
- `--met-attributen`-vlag: laadt attributen als child GlossaryTerms onder elk
  objecttype volgens de naamconventie `"<Objecttype> <Attribute>"`
- `--forceer-omschrijving`-vlag: werkt beschrijvingen van bestaande terms bij
  wanneer deze zijn gewijzigd (voor GGM-versie-updates)
- 510 attributen met toegestane waardelijsten (uit 156 unieke Enumerations)
- 98 attributen met `relatedTerms`-koppelingen naar gerefereerde
  objecttype-terms (bijv. `geboorteland` → `Land`)

#### Relaties tussen objecttypen
- `ggm_relaties_per_object.json`: 425 relaties (uit `uml:Association`) over 384
  objecttypen, met associatienaam en genormaliseerde multipliciteiten
- `--met-relaties`-vlag: voegt een `**Relaties:**`-sectie toe aan de
  objecttype-beschrijving en `relatedTerms`-koppelingen tussen gerelateerde
  objecttype-terms
- Multipliciteitsnormalisatie: EA-codering `0..-1` / `1..-1` → `0..*` / `1..*`

### Ontwerpkeuzes

- **`"<Objecttype> <Attribute>"`-naamgeving voor child terms**: OpenMetadata's
  `GlossaryTerm.name`-validatie geldt glossary-breed (niet per FQN), waardoor
  generieke attribuutnamen als `naam` of `status` na het eerste objecttype
  botsen. Contextuele namen (`Raadslid naam`, `Pand (BAG) status`) zijn zowel
  uniek als in lijn met de [OpenMetadata best practices](https://docs.open-metadata.org/latest/how-to-guides/data-governance/glossary/best-practices)
  voor PII-gevoelige tagging.
- **Relaties als beschrijving + relatedTerms**: gekozen boven child terms
  (dezelfde naam-uniciteitskwestie) en kale relatedTerms (verliest associatienaam
  en multipliciteit).
- **`rename_top_level_term`-wrapper**: voorkomt dat disambiguatie-hernoemingen
  per ongeluk attribuut-child-terms raken die een naam delen met een objecttype
  (bijv. attribuut `Vergadering.locatie` dat wordt aangezien voor objecttype
  `locatie`).

### Bekende beperkingen

- 135 objecttypen hebben geen attributen in de XMI (abstracte/marker-classes of
  specialisaties die attributen erven via associatie, niet via `ownedAttribute`)
- 35 attribuut→objecttype-referenties zijn ambigu (meerdere objecttypen met
  dezelfde naam in verschillende domeinen, bijv. `Leverancier`) en worden bewust
  ongekoppeld gelaten om onjuiste `relatedTerms`-koppelingen te voorkomen
- 657 van de 1084 `uml:Association`-elementen verbinden geen twee herkende
  objecttypen (ze verwijzen naar Enumerations, PrimitiveTypes of EA-hulpclasses
  zoals `ProxyConnector`) en worden uitgesloten
- `uml:AssociationClass` (6 elementen, bijv. `Historische Rol`) en `uml:DataType`
  (11 elementen, bijv. `Geldbedrag`) worden nog niet geladen
- Vereist OpenMetadata 2.x — de relatedTerms-API is tussen 1.x en 2.x ingrijpend
  gewijzigd: het payload-formaat is nu `{"relationType": "relatedTo", "term": {"id": "<uuid>", "type": "glossaryTerm"}}`,
  de doel-term-UUID moet via een GET worden opgehaald vóór het patchen, en
  `relationType` moet een van de volgende zijn: relatedTo, synonym, antonym,
  broader, narrower, partOf, hasPart, calculatedFrom, usedToCalculate, seeAlso
- `relatedTerms`-koppelingen naar objecttypen in een domein dat later in dezelfde
  run wordt geladen, kunnen ontbreken na de eerste `--alle`-run; een tweede
  identieke run is zelfherstellend
- `extract_ggm.py` regenereert momenteel ~947 objecttypen, terwijl de
  meegeleverde `ggm_objecttypen.json` (en deze release) er 959 bevat. De 12
  ontbrekende objecttypen zijn nog niet geïdentificeerd; vergelijking van beide
  `ggm_objecttypen.json`-outputs is nodig om te bepalen of dit een
  filteringsverschil is in `extract_ggm.py` (bijv. `DIAGRAM_PREFIX_PATTERN` of
  `clean_naam`) of een verschil in de gebruikte XMI-versie.

[Unreleased]: https://github.com/FritsdeGroot/ggm-naar-openmetadata/compare/v1.3.1...HEAD
[1.3.1]: https://github.com/FritsdeGroot/ggm-naar-openmetadata/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/FritsdeGroot/ggm-naar-openmetadata/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/FritsdeGroot/ggm-naar-openmetadata/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/FritsdeGroot/ggm-naar-openmetadata/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/FritsdeGroot/ggm-naar-openmetadata/releases/tag/v1.0.0
