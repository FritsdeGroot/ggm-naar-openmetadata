# Inventarisatie relaties GGM 2.5.1

Bron: `Gemeentelijk Gegevensmodel XMI2.1.xml` (GGM v2.5.1, repository Gemeente Delft; identiek aan `data/v2.5.1/ggm_xmi.xml`)  
Gegenereerd: 2026-10-08 13:50

## Samenvatting en bevindingen

*Deze sectie is handmatig toegevoegd bij de analyse van GGM 2.5.1. De cijfers
in de rest van het rapport worden door `inventaris_relaties.py` gegenereerd;
bij een nieuwe run blijft deze sectie niet staan.*

### Conclusie in het kort

De relatiestructuur van het GGM is **structureel bruikbaar maar semantisch
zwak**. Het EA-type, de uiteinden, de EAID's en de multipliciteiten zijn
vrijwel volledig. Daarmee kunnen alle relaties correct en herleidbaar worden
geladen. De betekenislaag (MIM-stereotypes, richting, namen) is per domein
wisselend ingevuld. De pipeline laadt het GGM zoals het is en maakt de zwakke
plekken zichtbaar; herstel ligt bij de beheerders van het GGM (#7).

### Bevindingen voor issue #1 (getypeerde relaties)

1. **Optie A bevestigd.** Er zijn 446 unieke relatienamen; een relatietype
   per naam is onwerkbaar. De relatietypen volgen het EA-type: associatie,
   aggregatie/compositie en generalisatie.
2. **Mapping op EA-type, niet op MIM-stereotype.** Stereotypes zijn
   inconsistent toegepast (4% van de associaties, 70% van de aggregaties,
   29% van de generalisaties).
3. **Relatiesoort is in de praktijk leidend.** Slechts 4% van de associaties
   heeft een rolnaam; de betekenis zit in de relatienaam.
4. **Huidige lading dekt 39%.** `ggm_relaties_per_object.json` bevat 421
   unieke relaties (koppeling op naam, elke relatie onder beide objecttypen),
   waarvan 419 overeenkomen met de 1.062 unieke associaties en aggregaties in
   de XMI. Generalisaties (304) worden niet geladen. De nieuwe `relaties.json`
   op basis van EAID vervangt dit bestand.
   *(Bron: run met `--huidig data/v2.5.1/ggm_relaties_per_object.json`.)*
5. **Aandachtspunten voor de laadstap:** 31 zelfrelaties (testen in
   OpenMetadata), 7 relaties naar een ProxyConnector of enumeratie (loggen,
   niet laden), 434 relaties zonder richting (laden van bron naar doel zoals
   in de XMI, richting vastleggen in `ggmRelaties`), 27% over domeingrenzen
   (relevant voor de visualisatie).

### Bevindingen per domein (voor #7 en het gesprek met VNG)

1. **Twee modelleerstijlen naast elkaar.** De subdomeinen van Inkomen
   (Terug- en invordering, Diensten, Reden aanvraag, Model Inkomen,
   Normafwijking) zijn volledig volgens MIM gemodelleerd: elke relatie heeft
   een MIM-stereotype. Vrijwel alle andere domeinen hebben geen stereotypes
   op relaties.
2. **Ook de MIM-domeinen hebben onvolkomenheden.** 14 van de 15 aggregaties
   zonder aggregatievorm zitten in deze domeinen (Terug- en invordering 10,
   Diensten 2, Normafwijking 2).
3. **Naamloze relaties zijn geconcentreerd.** In het domein Werk heeft 96% van
   de relaties geen naam (30 van 31): ongeveer de helft van alle 62 naamloze
   relaties.
4. **Onbepaalde richting verschilt per domein.** Werk, Archief en Sociale
   Teams 100%, Terug- en invordering 94%, Financiën 85%; Omgevingswet, BAG en
   Afval rond 0%. Dit wijst op een werkwijze per auteur, niet op een
   systematische fout.
5. **De kern is het sterkst verweven en het minst betekenisvol benoemd.**
   RSGBPlus (158) en RGBZPlus (95) hebben de meeste relaties, met 33% en 52%
   over domeingrenzen. RGBZPlus heeft het hoogste aandeel generieke namen
   (43% heeft, betreft of is), terwijl deze kernrelaties het belangrijkst zijn
   voor paden via Persoon.
6. **Namen met spaties of regeleinden.** 7 objecttypen hebben een spatie of
   regeleinde aan begin of eind van de naam, waaronder `Gezinsmigrant en
   Overige migrant` (eindigt op een regeleinde). Dit maakt matchen op naam
   kwetsbaar.
7. **Dubbele relaties naast een generalisatie.** Drie paren objecttypen hebben
   naast de generalisatie nog een tweede relatie, die dubbelop lijkt:
   Incassokostenvordering en Rentevordering met Vordering (aggregatie zonder
   vorm, "is gerelateerd aan"; domein Terug- en invordering) en
   KadastraleOnroerendeZaak met Object (associatie "is").
8. **Multipliciteiten bij composities.** Bij "Uitkering heeft Vakantiegeld"
   (compositie) staat 1..1 aan de kant van Vakantiegeld en 0..* aan de kant van
   Uitkering. Bij een compositie zou je het omgekeerde verwachten: een uitkering
   heeft 0..* vakantiegeldregels, en elke regel hoort bij precies één uitkering.
   Na te gaan in het EA-diagram; mogelijk geldt dit voor meer composities in het
   Inkomen-model.

*Bevindingen 7 en 8 zijn toegevoegd na de test van de getypeerde relaties in
OpenMetadata (issue #1).*

### Voorstellen voor het GGM-team

- **Laagdrempelig:** namen aanvullen in het domein Werk; aggregatievorm
  vastleggen in het Inkomen-model; spaties en regeleinden uit namen halen;
  de drie dubbele relaties naast een generalisatie beoordelen.
- **Te controleren:** de multipliciteiten bij composities in het Inkomen-model.
- **Richtinggevend:** bespreken of de MIM-conforme modelleerstijl van het
  Inkomen-model de norm wordt voor de rest van het GGM.

Kanttekening: niet alles is een fout. Het GGM is samengesteld uit bronnen als
RSGB, RGBZ en IMBOR, met domeinen van verschillende auteurs; een relatie
zonder richting kan in een logisch model een bewuste keuze zijn. De
bevindingen zijn daarom als vragen bedoeld, niet als oordeel.

Noot bij de domeintabel: het stereotype Domein komt op meerdere niveaus voor;
de tabel gebruikt het dichtstbijzijnde pakket met dat stereotype, waardoor
hoofddomeinen (bijv. "99 Kern") en subdomeinen naast elkaar staan.

## Elementen (ter referentie)

- Objecttypen (uml:Class, stereotype Objecttype): 955
- Enumeraties (stereotype Enumeratie): 388  (relevant voor #5)
- Domeinpakketten: 60

## Relaties per soort

| Soort | Aantal | In scope #1 |
|---|---:|---|
| Association | 1003 | ja |
| Generalization | 304 | ja |
| NoteLink | 105 | nee |
| Aggregation | 87 | ja |
| Usage | 17 | nee |
| Abstraction | 1 | nee |

In scope: **1394**, buiten scope (NoteLink, Usage, ...): 123

## MIM-stereotypes op relaties

| Soort | Met MIM-stereotype | Zonder stereotype |
|---|---:|---:|
| Association (verwacht: Relatiesoort) | 44 (4%) | 959 |
| Aggregation (verwacht: Relatiesoort) | 61 (70%) | 26 |
| Generalization (verwacht: Generalisatie) | 89 (29%) | 215 |

## Aggregatievorm

- compositie: 49
- aggregatie: 23
- onbepaald: 15
  (onbepaald = EA-type Aggregation zonder shared/composite aan een van de uiteinden)

## Volledigheid associaties en aggregaties

- Totaal: 1090
- Zonder naam: 62 (6%)
- Met minstens één rolnaam: 41 (4%)
- Multipliciteit ontbreekt aan minstens één kant: 7 (1%)
- Richting: Source -> Destination: 598, Unspecified: 434, Destination -> Source: 58
- Met toelichting: 1

Indicatie MIM-keuze: de betekenis staat vrijwel altijd in de **relatienaam** (relatiesoort leidend); rolnamen zijn zeldzaam.

## Associatienamen

Unieke namen: 446. Meest gebruikt:

| Naam | Aantal |
|---|---:|
| heeft | 177 |
| betreft | 102 |
| is | 34 |
| bevat | 31 |
| valt binnen | 20 |
| ligt in | 13 |
| bestaat uit | 11 |
| leidt tot | 10 |
| hoort bij | 9 |
| resulteert in | 9 |
| is van | 7 |
| heeft betrekking op | 7 |
| objectidentificatie | 7 |
| soort | 6 |
| is van soort | 6 |

## Eindpunten

- Relaties met beide uiteinden een Objecttype: 1387
- Relaties met minstens één ander uiteinde: 7 (niet laden, wel loggen)

| Elementtype | Stereotype | In elementenlijst | Aantal uiteinden |
|---|---|---|---:|
| uml:ProxyConnector | Objecttype | ja | 8 |
| uml:Enumeration | Enumeratie | ja | 3 |

## Overige controles

- Relaties zonder EAID: 0
- Zelfrelaties (bron = doel): 31
- Mogelijke dubbelingen (zelfde soort, bron, doel en naam): 2
- Associaties/aggregaties over domeingrenzen: 298 (27%)
- Objecttypen met meer dan één generalisatie (meervoudige overerving): 10
- Relaties met GEMMA-guid: 764

## Kwaliteit per domein

Per relatie toegewezen aan het domein van de bron (anders van het doel). Percentages ten opzichte van de relaties in dat domein.

| Domein | Relaties | Zonder naam | Zonder MIM-stereotype | Richting onbepaald | Generieke naam | Aggr. onbepaald | Over domeingrens |
|---|---:|---:|---:|---:|---:|---:|---:|
| RSGBPlus | 158 | 12% | 78% | 14% | 12% | 0 | 33% |
| RGBZPlus | 95 | 0% | 98% | 17% | 43% | 0 | 52% |
| Sociaal Domein Generiek | 91 | 2% | 56% | 68% | 14% | 1 | 43% |
| Beheer Openbare Ruimte | 90 | 0% | 100% | 64% | 28% | 0 | 52% |
| Omgevingswet | 59 | 0% | 100% | 4% | 24% | 0 | 20% |
| Financien | 53 | 0% | 100% | 85% | 48% | 0 | 25% |
| Inkoop | 50 | 0% | 100% | 6% | 39% | 0 | 37% |
| HR | 46 | 0% | 100% | 66% | 2% | 0 | 2% |
| Generiek Jeugd en Wmo | 45 | 10% | 100% | 52% | 31% | 0 | 29% |
| Musea | 43 | 6% | 100% | 14% | 36% | 0 | 14% |
| Terug- en invordering | 42 | 0% | 0% | 94% | 6% | 10 | 12% |
| Schuldhulpverlening | 42 | 0% | 100% | 3% | 23% | 0 | 8% |
| Vastgoed | 42 | 6% | 100% | 69% | 56% | 0 | 33% |
| Inburgering | 41 | 14% | 100% | 30% | 19% | 0 | 5% |
| ICT | 41 | 3% | 100% | 17% | 13% | 0 | 27% |
| 1 Veiligheid en Vergunningen | 33 | 5% | 100% | 15% | 60% | 0 | 15% |
| BAG | 33 | 0% | 61% | 0% | 11% | 0 | 29% |
| Werk | 31 | 96% | 100% | 100% | 0% | 0 | 0% |
| Archief | 29 | 0% | 100% | 100% | 39% | 0 | 9% |
| Diensten | 28 | 0% | 0% | 96% | 23% | 2 | 8% |
| 10 Dienstverlening | 25 | 0% | 100% | 75% | 38% | 0 | 50% |
| Leerplicht en Leerlingenvervoer | 25 | 0% | 100% | 43% | 57% | 0 | 64% |
| Afval | 25 | 0% | 100% | 0% | 33% | 0 | 0% |
| Griffie | 23 | 5% | 100% | 24% | 62% | 0 | 14% |
| Parkeren | 21 | 5% | 100% | 42% | 21% | 0 | 16% |
| Reden aanvraag | 21 | 0% | 0% | 50% | 0% | 0 | 0% |
| Onderwijs | 20 | 7% | 100% | 80% | 67% | 0 | 33% |
| Archeologie | 19 | 0% | 100% | 89% | 42% | 0 | 0% |
| Sport | 17 | 14% | 100% | 14% | 29% | 0 | 43% |
| Subsidies | 17 | 0% | 100% | 0% | 59% | 0 | 53% |
| 99 Kern | 12 | 0% | 100% | 0% | 50% | 0 | 50% |
| Monumenten | 10 | 0% | 100% | 10% | 40% | 0 | 50% |
| Model Inkomen | 9 | 0% | 0% | 56% | 11% | 0 | 0% |
| Vroegsignalering | 9 | 0% | 100% | 14% | 29% | 0 | 43% |
| Sociale Teams | 9 | 0% | 100% | 100% | 0% | 0 | 11% |
| Jeugdbescherming en reclassering | 8 | 0% | 100% | 0% | 14% | 0 | 71% |
| Bouwen en Wonen | 8 | 0% | 100% | 33% | 33% | 0 | 0% |
| Mobiliteit | 7 | 0% | 100% | 14% | 14% | 0 | 71% |
| 3 Economie | 6 | 25% | 100% | 25% | 25% | 0 | 50% |
| Normafwijking | 5 | 0% | 0% | 100% | 0% | 2 | 0% |
| Generieke Entiteiten Erfgoed | 3 | 0% | 100% | 0% | 0% | 0 | 0% |
| Organisatie-indeling | 2 | 0% | 100% | 100% | 50% | 0 | 100% |
| Gemeentebegrafenissen | 1 | 0% | 100% | 100% | 100% | 0 | 100% |

Naam, richting, generieke naam en domeingrens gelden alleen voor associaties en aggregaties; 'generieke naam' = heeft, betreft of is.

## Namen met spaties aan begin of eind

Aantal objecttypen: 7

- `Aandachtspunt `
- `CMDB-item `
- `Gezinsmigrant en Overige migrant
`
- `Historisch Persoon `
- `Ontwikkelwens `
- `Reiskosten naar het werk `
- `VoorlopigeVoorziening `

## Kandidaat-feedback voor #7

- Inconsistent gebruik van MIM-stereotypes op relaties (zie tabel hierboven).
- Aggregaties zonder vastgelegde aggregatievorm.
- Associaties zonder naam en/of zonder multipliciteit.
- Relaties naar elementen die geen Objecttype zijn.
- Objecttypenamen met spaties aan begin of eind.
