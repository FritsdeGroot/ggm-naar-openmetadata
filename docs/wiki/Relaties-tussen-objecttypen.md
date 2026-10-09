# Relaties tussen objecttypen

Vanaf versie 1.2 laadt de pipeline alle relaties uit het GGM tussen
objecttypen, met een relatietype: generalisaties, onderdeel-relaties en
associaties. Deze pagina beschrijft wat er geladen wordt, waar je de
gegevens terugvindt, hoe een gemeente kan afwijken en welke beperkingen er zijn.

## Wat er geladen wordt

De pipeline gebruikt alleen de systeemtypen van OpenMetadata. Er worden geen
eigen relatietypen aangemaakt, zodat de pipeline zonder voorbereiding op
elke installatie van OpenMetadata 2.0.2 werkt.

| GGM (Enterprise Architect) | OpenMetadata | Richting |
|---|---|---|
| Generalisatie | `broader` (andere kant: `narrower`) | van subtype naar supertype |
| Compositie of aggregatie | `partOf` (andere kant: `hasPart`) | van deel naar geheel |
| Aggregatie zonder vastgelegde vorm | `relatedTo` | zoals in de XMI |
| Associatie | `relatedTo` | zoals in de XMI |

Een relatie wordt alleen geladen als beide uiteinden een geladen objecttype
zijn. Relaties naar andere elementen (bijvoorbeeld een enumeratie) staan in
`relaties.json` onder `niet_geladen`, met de reden. In GGM 2.5.1 gaat het om
13 van de 1.381 relaties.

De relatienamen, rollen en multipliciteiten worden overgenomen zoals ze in het
GGM staan. Wat het GGM niet geeft, vult de pipeline niet aan.

## Waar je wat vindt

| Plek | Inhoud |
|---|---|
| Overview → Related Terms | De relaties, gegroepeerd per type (Related To, Broader, Narrower, Part Of, Has Part) |
| Relations Graph en Ontology Explorer | De relaties als grafiek, met een kleur per type |
| Custom Properties → `ggmRelaties` | Tabel met per relatie de naam en soort, het andere objecttype en de multipliciteit (dit / ander) |
| Custom Properties → `ggmRelatiesData` | Dezelfde gegevens als JSON, met EAID's; bedoeld voor andere software |
| Beschrijving | Supertype, Subtypen, Relaties en Relaties vanuit andere objecttypen |

In de tabel `ggmRelaties` geeft de pijl de richting aan: → is een relatie
vanuit dit objecttype, ← een relatie vanuit het andere objecttype. Bij een
generalisatie staat de rol van het andere objecttype: "supertype" of
"subtype".

### Samenvallende relaties

OpenMetadata bewaart per paar termen en relatietype één lijn. Heeft het GGM
twee relaties van hetzelfde type tussen dezelfde objecttypen (bijvoorbeeld
IngeschrevenPersoon "Ouder 1" en "Ouder 2"), dan toont Related Terms één lijn.
In `ggmRelaties` en `ggmRelatiesData` staan beide relaties afzonderlijk.
In GGM 2.5.1 vallen 37 relaties zo samen.

## Vertaaltabel

De labels van de systeemtypen zijn Engels en kunnen niet worden aangepast.

| OpenMetadata | Betekenis in het GGM (MIM) |
|---|---|
| Broader | is specialisatie van (wijst naar het supertype) |
| Narrower | heeft als specialisatie (wijst naar een subtype) |
| Part Of | is onderdeel van (aggregatie of compositie) |
| Has Part | heeft als onderdeel |
| Related To | associatie (de GGM-naam staat in `ggmRelaties`) |

## Lokale aanpassingen

Het GGM is een voorstel dat gemeenten naar behoefte aanpassen. De pipeline
beheert daarom alleen het GGM-deel:

- In `ggmRelatiesData` houdt de pipeline bij welke lijnen zij heeft gelegd.
  Alleen die lijnen worden bij een volgende run bijgewerkt of verwijderd.
- Relaties die een gemeente zelf toevoegt, ook met een eigen relatietype,
  blijven altijd staan.
- Wijzigt of verwijdert een gemeente een lijn van de pipeline, dan meldt het
  runrapport dit als lokale afwijking. De pipeline herstelt hem niet, tenzij
  de loader draait met `--ggm-leidend`.
- `ggmRelaties` en `ggmRelatiesData` tonen altijd wat het GGM zegt, ook als de
  gemeente afwijkt. Zo blijft het verschil zichtbaar.

Een relatie aanpassen gaat in de interface via Related Terms → bewerken, of via
de API. Bewerk `ggmRelaties` en `ggmRelatiesData` niet met de hand.

## Runrapport

Het blok `relaties` in het runrapport bevat onder meer:

| Veld | Betekenis |
|---|---|
| `lijnen_gewenst` | aantal lijnen volgens het GGM |
| `toegevoegd`, `verwijderd` | wijzigingen in deze run |
| `omgezet_eerste_lading` | bij een upgrade vanaf 1.1.0: `relatedTo`-lijnen die een ander type kregen |
| `vervallen_in_ggm` | lijnen die verwijderd zijn omdat de relatie niet meer in het GGM staat |
| `lokale_afwijkingen` | lijnen van de pipeline die lokaal zijn gewijzigd of verwijderd |
| `fouten` | mislukte aanroepen, of een onleesbare `ggmRelatiesData` |

Tel relaties per type met het runrapport of `relaties.json`, niet met het
gebruiksoverzicht van OpenMetadata. Dat telt per opgeslagen richting en wijkt
daardoor af.

## Bekende beperkingen

- **Engelse labels.** De systeemtypen hebben vaste Engelse namen; zie de
  vertaaltabel.
- **"M" bij de uiteinden** in de Ontology Explorer komt uit de instellingen van
  OpenMetadata en betekent "many". De multipliciteiten uit het GGM staan in
  `ggmRelaties`.
- **Wisselende weergave van generalisaties.** De Explorer toont een
  generalisatie soms als Broader / Narrower en soms als Narrower / Broader,
  met een andere kleur. De betekenis klopt in beide gevallen.
- **Drukke grafiek** bij objecttypen met veel relaties. De grafiek toont ook
  de koppelingen naar attributen (Parent Of).
- **`ggmRelatiesData` is bewerkbaar** in de interface. Wordt de JSON met de hand
  gewijzigd, dan meldt het runrapport een fout en schrijft de pipeline het veld
  opnieuw. Lokale afwijkingen bij die term worden die ene keer niet herkend.
- **Getest** met OpenMetadata 2.0.2 en GGM 2.5.1.
