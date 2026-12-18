# GGM naar OpenMetadata

Scripts om het **Gemeentelijk Gegevensmodel (GGM)** van [Gemeente Delft](https://github.com/Gemeente-Delft/Gemeentelijk-Gegevensmodel) te laden in een **self-hosted OpenMetadata Community Edition**-omgeving via de REST API.

Het resultaat is een doorzoekbare, domeingestructureerde **data-glossary** met:
- **~1.470 objecttypen** als Glossary Terms, elk gekoppeld aan hun (sub)domein en hoofddomein-tag (GGM 3.0.0, inclusief IMBOR 2025; GGM 2.5.1: ~947)
- **~5.800 attributen** als child Glossary Terms (met type, definitie en eventuele waardelijst; GGM 2.5.1: ~4.500)
- **~2.400 relaties** tussen objecttypen, getypeerd (generalisatie, aggregatie/compositie, associatie), als klikbare `relatedTerms` en in de beschrijving
- **50 domeinen** als OpenMetadata Domains (hiërarchisch, conform de GGM-packagestructuur)

> **Achtergrond**: dit project is onderdeel van de aanpak om een gemeentelijke metadata-/MCP-voorziening te bouwen die GGM-objecttypen, AVG-/PII-classificaties en Woo-informatiecategorieën met elkaar verbindt. De data-glossary vormt daarvoor de basislaag.

---

## Vereisten

- Python 3.9+
- `sudo apt install python3-requests python3-yaml` (of via pip: `pip install requests pyyaml --break-system-packages`)
- Self-hosted OpenMetadata Community Edition versie 2.x (getest op 2.1.1; eerdere versies van de pipeline op 2.0.2–2.1.0). Let op: versie 1.x wordt niet ondersteund — de relatedTerms API is gewijzigd tussen 1.x en 2.x. In OpenMetadata 2.1 laad je een nieuwe GGM-versie in een servicewindow met de goedkeuringsworkflow opgeschort; zie [Upgrade naar GGM 3.0 met OpenMetadata 2.1](https://github.com/FritsdeGroot/ggm-naar-openmetadata/wiki/15.-Upgrade-naar-GGM-3.0-met-OpenMetadata-2.1).
- Een bot/service-account met `Create`/`EditAll`/`ViewAll`-rechten op: Domain, Glossary, GlossaryTerm, Classification en Tag. Voor de eerste run ook `Create`/`EditAll` op Type, om de custom properties aan te maken (of doe de eerste run met een admin-token). Voor `--verweesd verwijderen` ook `Delete` op GlossaryTerm
- Back-ups van de OpenMetadata-database met een losse MySQL-client 8.3 of hoger, niet met de mysqldump uit de OpenMetadata-containers; zie [Back-up en restore](https://github.com/FritsdeGroot/ggm-naar-openmetadata/wiki/Back-up-en-restore)

---

## Snel aan de slag

```bash
# 0. Repository ophalen
git clone https://github.com/FritsdeGroot/ggm-naar-openmetadata.git
cd ggm-naar-openmetadata

# 1. Bronbestanden genereren uit de GGM-repo (.qea) → opgeslagen in data/v3.0.0/
python3 extract_ggm_qea.py --versie v3.0.0

# 2. Omgevingsvariabelen instellen
export OM_HOST="http://<jouw-openmetadata-ip>:8585"
export OM_JWT_TOKEN="<jwt-token-van-de-bot>"

# 3. Domeinstructuur laden
python3 ggm_naar_openmetadata_domains.py --versie v3.0.0

# 4. Objecttypen, attributen en relaties laden
python3 ggm_objecttypen_naar_openmetadata.py --versie v3.0.0 --alle --met-attributen --met-relaties
```

> Gebruik altijd `http://` als je OpenMetadata-instantie geen TLS gebruikt. Een `https://`-URL op een plain-HTTP-poort geeft een `SSL: RECORD_LAYER_FAILURE`-fout bij de eerste API-aanroep.

---

## Repository-structuur

```
ggm-naar-openmetadata/
│
├── extract_ggm.py                        # Downloadt GGM XMI → genereert JSON-bronbestanden
├── extract_ggm_qea.py                    # Idem uit de EA-repository (.qea)
├── ggm_naar_openmetadata_domains.py      # Laadt domeinstructuur als OpenMetadata Domains
├── ggm_objecttypen_naar_openmetadata.py  # Hoofdscript: objecttypen + attributen + relaties
├── ggm_domeinen_naar_skos.py             # Genereert SKOS-domeinschema uit mkdocs.yml
├── ggm_eaid_migratie.py                  # Eenmalige migratie naar EAID-matching (v1.1.0)
├── ggm_xmi_metadata.py                   # Module: EA-metadata en tagged values uit de XMI
├── om_ggm_metadata.py                    # Module: custom properties en herkomst in OpenMetadata
├── om_ggm_relaties.py                    # Module: getypeerde relaties
├── om_ggm_verweesd.py                    # Module: verweesde termen en goedkeuringsworkflow (OM 2.1)
├── tests/                                # Tests met een nagebootste OpenMetadata (python3 -m unittest discover -s tests)
│
└── data/
    ├── v2.5.1/                           # Handmatig bijgehouden bestanden per GGM-versie
    │   ├── ggm_definities.json           # Domeindefinities (afgeleid uit GGM README.md)
    │   ├── ggm_pad_naar_domain.json      # XMI-packagepad → OpenMetadata Domain FQN
    │   └── ggm_naam_disambiguatie.json   # 136 disambiguaties voor niet-unieke objecttypenamen
    └── v3.0.0/                           # Idem voor GGM 3.0.0 (154 disambiguaties)
```

> **Gegenereerde bestanden** (`ggm_objecttypen.json`, `ggm_attributen.json`,
> `ggm_relaties_per_object.json`, `ggm_domeinen_skos.jsonld`) worden door
> de extractie ook in `data/<versie>/` geplaatst, maar staan in `.gitignore`
> — ze zijn altijd te reproduceren vanuit de officiële GGM-repo.

---

## Bestandsoverzicht

### Scripts

| Bestand | Functie |
|---|---|
| `extract_ggm.py` | Downloadt de GGM XMI en genereert alle JSON-bronbestanden in `data/<versie>/` |
| `extract_ggm_qea.py` | Idem, maar uit de EA-repository (`.qea`); de bron die het GGM-team zelf gebruikt (aanbevolen vanaf GGM 3.0.0) |
| `ggm_naar_openmetadata_domains.py` | Laadt de domeinstructuur als OpenMetadata Domains |
| `ggm_objecttypen_naar_openmetadata.py` | Hoofdscript: objecttypen, attributen en relaties laden |
| `ggm_domeinen_naar_skos.py` | Genereert `ggm_domeinen_skos.jsonld` uit de GGM mkdocs.yml |
| `ggm_eaid_migratie.py` | Eenmalige migratie v1.0.0 → v1.1.0: koppelt EAID en herkomstmetadata aan bestaande termen (standaard droogloop) |
| `ggm_xmi_metadata.py` | Module: leest EA-metadata en tagged values uit de XMI (gebruikt door `extract_ggm.py`) |
| `om_ggm_metadata.py` | Module: custom properties, EAID-index en herkomstmetadata in OpenMetadata |
| `voortgang.py` | Module: voortgang, hartslag, time-outs en API-meting tijdens lange runs |

### Bronbestanden in `data/<versie>/`

| Bestand | In repo? | Inhoud |
|---|---|---|
| `ggm_definities.json` | ✅ ja | Domeindefinities (handmatig bijgehouden) |
| `ggm_pad_naar_domain.json` | ✅ ja | XMI-packagepad → OpenMetadata Domain FQN (handmatig bijgehouden) |
| `ggm_naam_disambiguatie.json` | ✅ ja | 136 disambiguaties voor niet-unieke objecttypenamen (handmatig bijgehouden) |
| `ggm_objecttypen.json` | ❌ gegenereerd | ~947 objecttypen met naam, definitie, pad, attributen en domein (exact aantal afhankelijk van GGM-versie) |
| `ggm_attributen.json` | ❌ gegenereerd | ~4500 attributen met type, definitie, waardelijst en objecttype-referenties |
| `ggm_relaties_per_object.json` | ❌ gegenereerd | 425 relaties (uit `uml:Association`), per objecttype gegroepeerd |
| `ggm_domeinen_skos.jsonld` | ❌ gegenereerd | SKOS-conceptenschema van de volledige domeinstructuur |

---

## extract_ggm.py — opties

```bash
# Versie-tag (genereert naar data/v2.5.1/)
python3 extract_ggm.py --versie v2.5.1

# Branch
python3 extract_ggm.py --branch master

# Aangepaste uitvoermap
python3 extract_ggm.py --versie v2.5.1 --uitvoer ./mijn-data

# Lokaal XMI-bestand gebruiken (geen download)
python3 extract_ggm.py --versie v2.5.1 --xmi /pad/naar/model.xml

# Alleen downloaden, niet genereren
python3 extract_ggm.py --versie v2.5.1 --alleen-downloaden
```

Vanaf GGM 3.0.0 stopt `extract_ggm.py` vóór het downloaden en verwijst naar
`extract_ggm_qea.py`: het GGM-team werkt in de `.qea` en de XMI kan achterlopen
(tijdens de voorbereiding van 3.0.0 was de XMI maandenlang niet bijgewerkt; bij
de release op 16-12-2026 wel). Wie de XMI toch wil
gebruiken, geeft `--xmi-toestaan` op (of een lokaal bestand met `--xmi`) en
controleert eerst of de XMI bij die release is bijgewerkt.

## extract_ggm_qea.py — GGM uit de `.qea`

Het GGM-team leest zijn eigen pijplijn sinds oktober 2026 rechtstreeks uit
`Gemeentelijk Gegevensmodel.qea` (een SQLite-database van Enterprise Architect);
de XMI is daar alleen nog een download. `extract_ggm_qea.py` leest de `.qea` en
schrijft dezelfde bestanden in `data/<versie>/` als `extract_ggm.py`, zodat de
loaders ongewijzigd werken.

```bash
# Release-tag (downloadt v3.0.0/Gemeentelijk Gegevensmodel.qea en mkdocs.yml)
python3 extract_ggm_qea.py --versie v3.0.0

# Nog niet uitgebrachte versie op een branch van het GGM-team
python3 extract_ggm_qea.py --versie v3.1.0 --branch <branch>

# Lokale bestanden
python3 extract_ggm_qea.py --versie v3.0.0 --qea "Gemeentelijk Gegevensmodel.qea" --mkdocs mkdocs.yml
```

Voor GGM 2.5.1 geeft de `.qea` dezelfde objecttypen en relaties als de XMI. De
verschillen (geen rolnamen als attribuut, geen `#NOTES#`-resten in toelichtingen,
types en waardelijsten die de XMI miste) staan in de CHANGELOG. Wisselen van bron
geeft eenmalig inhoudelijke wijzigingen in het runrapport.

---

## ggm_objecttypen_naar_openmetadata.py — alle opties

| Vlag | Beschrijving |
|---|---|
| `--versie <tag>` | GGM-versie — bepaalt automatisch `data/<versie>/` als datamap |
| `--list` | Toon beschikbare hoofddomeinen en stop |
| `--domein <naam>` | Laad één specifiek hoofddomein |
| `--alle` | Laad alle domeinen |
| `--met-attributen` | Laad attributen als child glossary terms |
| `--met-relaties` | Voeg relaties toe aan beschrijving + relatedTerms |
| `--omschrijvingen <stand>` | Omschrijving van bestaande termen: `ggm-volgen` (standaard), `behouden` of `overschrijven` (zie hieronder) |
| `--forceer-omschrijving` | Zelfde als `--omschrijvingen overschrijven` |
| `--pipeline-accounts <a,b>` | Accounts waarmee de pipeline eerder heeft geladen (alleen voor de eerste lading met v1.3.0) |
| `--verweesd <stand>` | Termen die niet meer in het GGM staan: `deprecated` (standaard), `verwijderen` (definitief, voor een omgeving zonder lokale gegevens zoals een demo) of `laten`. Alleen bij `--alle` |
| `--workflow-actief-toestaan` | Toch laden als de woordenlijst reviewers heeft en de goedkeuringsworkflow actief is (normaal stopt de lading vooraf) |
| `--data` | Pad naar `ggm_objecttypen.json` (overschrijft `--versie`) |
| `--mapping` | Pad naar `ggm_pad_naar_domain.json` (overschrijft `--versie`) |
| `--namen` | Pad naar `ggm_naam_disambiguatie.json` (overschrijft `--versie`) |
| `--attributen` | Pad naar `ggm_attributen.json` (overschrijft `--versie`) |
| `--relaties` | Pad naar `ggm_relaties_per_object.json` (overschrijft `--versie`) |
| `--release <tag>` | Waarde voor `ggmRelease` (default: de waarde van `--versie`) |
| `--zonder-ggm-metadata` | Sla EAID-matching en herkomstmetadata over (gedrag van v1.0.0) |

> **Tip**: schrijf de output weg voor controle achteraf:
> ```bash
> python3 ggm_objecttypen_naar_openmetadata.py --versie v3.0.0 --alle \
>   --met-attributen --met-relaties 2>&1 | tee run_$(date +%Y%m%d_%H%M%S).log
> grep -c "FOUT" run_*.log
> ```

Alle scripts zijn **idempotent**: opnieuw draaien is veilig.

---

## Bij een nieuwe GGM-versie

Laad een nieuwe GGM-versie in een **servicewindow**: maak een back-up en schort in
OpenMetadata 2.1 de goedkeuringsworkflow `GlossaryTermApprovalWorkflow` op
(Govern → workflows → menu → Opschorten). Zonder opschorten kunnen vervallen
termen niet op Deprecated worden gezet en start elke bijgewerkte term de workflow;
heeft de woordenlijst reviewers, dan stopt de lading vooraf. Zie de wikipagina
[Upgrade naar GGM 3.0 met OpenMetadata 2.1](https://github.com/FritsdeGroot/ggm-naar-openmetadata/wiki/15.-Upgrade-naar-GGM-3.0-met-OpenMetadata-2.1).

```bash
# Stap 1: genereer bronbestanden voor nieuwe versie (in data/v3.1.0/)
python3 extract_ggm_qea.py --versie v3.1.0

# Stap 2: kopieer handmatige bestanden als startpunt en pas aan waar nodig
cp data/v3.0.0/ggm_definities.json        data/v3.1.0/
cp data/v3.0.0/ggm_pad_naar_domain.json   data/v3.1.0/
cp data/v3.0.0/ggm_naam_disambiguatie.json data/v3.1.0/
# → controleer naamcollisie-waarschuwingen uit stap 1
# → controleer ggm_pad_naar_domain.json op nieuwe packagepaden, en op paden die
#   naar een nieuw (sub)domein van het GGM moeten
# → update ggm_naam_disambiguatie.json voor nieuwe/gewijzigde collisies

# Stap 3 (in het servicewindow, workflow opgeschort): laad alles opnieuw
python3 ggm_naar_openmetadata_domains.py --versie v3.1.0
# → let op "LET OP: … domein(en) uit de SKOS zonder regel": bewust leeg, of een
#   regel in ggm_pad_naar_domain.json toevoegen
python3 ggm_objecttypen_naar_openmetadata.py --versie v3.1.0 \
  --alle --met-attributen --met-relaties --verweesd deprecated
# → workflow hervatten; tweede lading: 0 schrijfacties
# → runrapport: omschrijving_lokaal_ggm_gewijzigd, verplaatst, verweesd beoordelen
```

Tot en met v1.2.0 hoorde bij stap 3 `--forceer-omschrijving`; zonder die vlag
bleven de omschrijvingen van bestaande termen op de vorige versie staan. Sinds
v1.3.0 volgt de loader het GGM standaard, met uitzondering van lokaal aangepaste
omschrijvingen.

### Omschrijvingen

Gemeenten passen omschrijvingen aan. De loader overschrijft die niet zomaar:

| Stand | Niet lokaal aangepast | Lokaal aangepast |
|---|---|---|
| `behouden` | blijft staan | blijft staan |
| `ggm-volgen` (standaard) | wordt bijgewerkt naar het GGM | blijft staan; is het GGM gewijzigd, dan staat de term in het runrapport |
| `overschrijven` | wordt bijgewerkt | wordt overschreven (en staat in het runrapport) |

*Lokaal aangepast* betekent: de huidige omschrijving wijkt af van
`ggmOmschrijvingHash`, de vingerafdruk van de GGM-omschrijving bij de vorige
lading. In het runrapport staat onder `omschrijving_lokaal_ggm_gewijzigd` per term
de EAID, het pakket, de lokale tekst, de vorige en de nieuwe GGM-tekst, zodat de
gemeente kan kiezen of zij de nieuwe tekst overneemt. Dezelfde wijziging wordt
één keer gemeld. Lokaal aangepaste omschrijvingen waarvan het GGM niet is
gewijzigd, staan onder `omschrijving_lokaal_behouden`.

**Eerste lading met v1.3.0.** In een catalogus die met v1.2.0 of eerder is
geladen, ontbreekt `ggmOmschrijvingHash` nog. Voor een omschrijving die afwijkt
van het GGM vraagt de loader dan eenmalig de versiegeschiedenis op: is de
omschrijving het laatst gezet door een pipeline-account, dan telt hij als GGM;
door een ander account, dan als lokale aanpassing. Pipeline-accounts zijn het
account van de sessie en de accounts in `--pipeline-accounts`. Heeft de pipeline
eerder onder een ander account geladen (bijvoorbeeld `admin`), geef dat dan op;
anders worden alle afwijkende omschrijvingen als lokaal gezien. De loader toont
bij de start welke accounts hij gebruikt. Daarnaast zet de eerste lading
`ggmOmschrijvingHash` op elke term (eenmalig één extra schrijfactie per term).

---

## Herkomstmetadata en EAID-matching (sinds v1.1.0)

Elk objecttype en attribuut krijgt in OpenMetadata een set custom properties op
het entiteittype `glossaryTerm`:

| Custom property | Inhoud |
|---|---|
| `ggmEaId` | Enterprise Architect-GUID van het element in het GGM (XMI-export of `.qea`); **matchsleutel bij herladen** |
| `ggmRelease` | GGM-release waaruit de term het laatst is geladen |
| `ggmEersteRelease` | Eerste release waarin de pipeline het element zag (wordt nooit overschreven) |
| `ggmInhoudHash` | Hash over definitie, toelichting en attributen; wijzigt alleen bij inhoudelijke wijziging |
| `ggmToelichting` | Toelichting uit het GGM (markdown) |
| `ggmAuteur` | Auteur volgens EA (informatief) |
| `gemmaType` | Type van het gekoppelde GEMMA-object |
| `ggmOmschrijvingHash` | Vingerafdruk van de GGM-omschrijving bij de laatste lading; herkent lokale aanpassingen (sinds v1.3.0) |

De link naar het GEMMA-bedrijfsobject staat in het standaardveld **References**
(naam begint met `GEMMA: `); GGM-synoniemen worden toegevoegd aan **Synonyms**.

**Waarom de EAID?** Objecttypen en attributen worden in vrijwel elke GGM-release
hernoemd (bijv. `LegesGrondslag` ↔ `Leges_Grondslag`), terwijl de EAID gelijk
blijft. Het laadscript zoekt daarom eerst op `ggmEaId` en hernoemt de term als de
naam in het GGM is gewijzigd. Tags, classificaties en eigen aanpassingen blijven
zo behouden.

**Waarom niet EA's `version`/`modified`?** In GGM 2.5.0 zijn die voor 951 van de
953 objecttypen tegelijk gewijzigd door een bulkbewerking; ze zeggen niets over
inhoudelijke wijzigingen. `ggmInhoudHash` doet dat wel.

**Runrapport.** Elke laadrun schrijft `data/<versie>/run_ggm_metadata_<tijd>.json`
met hernoemingen via EAID, herstelde EAID's, inhoudelijk gewijzigde elementen
(het signaal om classificaties opnieuw te beoordelen), naamconflicten,
vrijgemaakte namen, verplaatste attributen, fouten en overgeslagen attributen,
wat er met omschrijvingen is gebeurd (zie Omschrijvingen),
en *verweesde* termen: termen met een `ggmEaId` die niet in de bronbestanden van
deze lading staan. Die worden nooit automatisch verwijderd. Wat wel in de bron
staat maar door een fout niet is verwerkt, staat apart onder `niet_verwerkt`.

**Hernoemen naar een bezette naam.** Gebruikt een verweesde term nog de nieuwe
naam van een element, dan krijgt die term de toevoeging ` (vervallen)` (bij een
objecttype ook zijn attributen) en wordt het element daarna hernoemd. Staat de
andere term nog in het GGM, dan meldt het runrapport een fout om handmatig te
beoordelen.

**Herstelde EAID's.** In GGM 2.5.1 was de GUID van 58 IMBOR-objecttypen één teken
te kort; in 3.0.0 is er een `0` achter gezet. De loader behandelt beide als
hetzelfde element en zet `ggmEaId` op de nieuwe waarde.

**Rechten.** Het aanmaken van custom properties vereist Create/EditAll op het
resource `type` voor het bot-account (of een admin-token bij de eerste run).

### Lange runs

Gemeten op een VM met 4 vCPU:

| Situatie | Duur | API-aanroepen |
|---|---|---|
| Eerste lading in een lege omgeving, GGM 2.5.1 (OpenMetadata 2.0.2) | ~17 min | ~14.100 (gem. 73 ms) |
| GGM 3.0.0 na 2.5.1, workflow opgeschort (OpenMetadata 2.1.1) | ~1,5 uur | ~20.600 (gem. 237 ms) |
| Idem met de workflow actief | ~2,5 uur | ~20.000 (gem. 411 ms) |
| Herlading zonder wijzigingen (GGM 3.0.0, OpenMetadata 2.1.1) | ~2,5 min | ~100 |

De duur hangt af van de omgeving. Het script toont per objecttype de
voortgang met een geschatte resttijd, en na 60 seconden zonder uitvoer een
hartslagregel. Aan het eind volgt per fase de duur en het aantal API-aanroepen.

Draai lange runs via SSH in `tmux`, zodat een verbroken verbinding de run niet
afbreekt:

```bash
tmux new -s ggm                    # nieuwe sessie
python3 ggm_objecttypen_naar_openmetadata.py ... 2>&1 | tee run.log
# Ctrl-b, daarna d  -> sessie loskoppelen; de run loopt door
tmux attach -t ggm                 # later weer aankoppelen
```

Een afgebroken run is veilig opnieuw te starten: termen worden via EAID en
naam herkend, dus er ontstaan geen dubbelingen.

### Migratie van v1.0.0

```bash
# 1. Bronbestanden opnieuw genereren (nu met ea_id, toelichting, GEMMA, hashes)
python3 extract_ggm.py --versie v2.5.1

# 2. Droogloop: hoe koppelen de GGM-elementen aan de bestaande termen?
python3 ggm_eaid_migratie.py --versie v2.5.1

# 3. Custom properties aanmaken en EAID + herkomst op bestaande termen zetten
python3 ggm_eaid_migratie.py --versie v2.5.1 --uitvoeren

# 4. Gewone laadrun: verwijdert de 12 diagram-artefacten uit v1.0.0 en maakt
#    termen aan voor elementen die nog ontbraken
python3 ggm_objecttypen_naar_openmetadata.py --versie v2.5.1 \
  --alle --met-attributen --met-relaties

# 5. Optioneel: omschrijvingen gelijktrekken met de v1.1.0-extractie
python3 ggm_objecttypen_naar_openmetadata.py --versie v2.5.1 \
  --alle --met-attributen --met-relaties --forceer-omschrijving
```

Stap 3 raakt alleen custom properties, references en synoniemen; omschrijvingen,
domains, tags en relaties blijven ongemoeid. Controleer bij stap 5 eerst een
enkel domein (`--domein`), omdat de definitie voortaan uit de EA-documentatie
komt (zie CHANGELOG).

---

## Naamconventies

**Objecttypen** met een niet-unieke naam krijgen een subdomein-suffix:
`Pand (BAG)`, `Pand (RSGB)`, `Aanvraag (Inkomen - Diensten)` etc.

**Attribuut-child terms** gebruiken `"<Objecttype> <Attribuut>"` als naam
(bijv. `Raadslid naam`, `Pand (BAG) status`) — conform de
[OpenMetadata best practice](https://docs.open-metadata.org/latest/how-to-guides/data-governance/glossary/best-practices)
voor contextrijke termnamen. OpenMetadata's naam-validatie voor GlossaryTerm is
glossary-breed (niet per FQN), waardoor kale attribuutnamen als `naam`
of `status` na het eerste objecttype globaal conflicteren.

---

## Bronnen

- [Gemeentelijk Gegevensmodel (GGM) — Gemeente Delft](https://github.com/Gemeente-Delft/Gemeentelijk-Gegevensmodel)
- [OpenMetadata documentatie](https://docs.open-metadata.org)
- [OpenMetadata Glossary best practices](https://docs.open-metadata.org/latest/how-to-guides/data-governance/glossary/best-practices)
- [GEMMA — VNG Realisatie](https://www.gemmaonline.nl)

---

## Citatie

Dit project is gebouwd op het Gemeentelijk Gegevensmodel (GGM). Bij verwijzing naar het GGM zelf, gebruik de bronvermelding van de oorspronkelijke makers:

> Brienen, A., & Ashkpour, A. (2019). *Gemeentelijk Gegevensmodel (GGM)*. Gemeente Delft. https://github.com/Gemeente-Delft/Gemeentelijk-Gegevensmodel

---

## Licentie

[EUPL 1.2](LICENSE)

Dit project is geen officieel product van Gemeente Delft of VNG. Het GGM zelf valt onder de licentievoorwaarden van de [GGM-repository](https://github.com/Gemeente-Delft/Gemeentelijk-Gegevensmodel).