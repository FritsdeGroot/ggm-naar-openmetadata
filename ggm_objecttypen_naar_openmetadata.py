#!/usr/bin/env python3
"""
Laadt GGM-objecttypen (uit ggm_objecttypen.json) als OpenMetadata GlossaryTerms,
gekoppeld aan het bijbehorende Domain. Gefaseerd per domein draaibaar.

Vereisten:
    pip install requests --break-system-packages

Configuratie via omgevingsvariabelen:
    OM_HOST       - basis-URL van je OpenMetadata-instantie
    OM_JWT_TOKEN  - JWT-token van een bot/service-account met rechten op
                    Glossary, GlossaryTerm en Domain (Create/EditAll/ViewAll)

Gebruik:
    # Lijst van beschikbare domeinen tonen
    python3 ggm_objecttypen_naar_openmetadata.py --list

    # Eén domein laden
    python3 ggm_objecttypen_naar_openmetadata.py --domein "Sociaal domein"

    # Alle domeinen laden (gefaseerd, alle in een keer)
    python3 ggm_objecttypen_naar_openmetadata.py --alle

Het Domain-FQN waaraan gekoppeld wordt, moet overeenkomen met de
hoofddomeinen die al eerder via ggm_naar_openmetadata_domains.py zijn
aangemaakt (zie DOMAIN_FQN_OVERRIDES hieronder voor naamcorrecties).
"""

import sys
import os
import json
import argparse
import time
from datetime import datetime
import requests

from voortgang import Voortgang, instrumenteer_sessie
from om_ggm_metadata import (
    ensure_custom_properties, haal_alle_termen, TermIndex,
    OmschrijvingBeleid, OMSCHRIJVING_STANDEN, verwerk_omschrijving, omschrijving_hash,
    hernoem_term, werk_ggm_metadata_bij, TERM_FIELDS, afgekapte_eaid, naamsleutel,
)
from om_ggm_relaties import (
    ensure_relatie_properties, synchroniseer_relaties, relaties_tekst,
)
from om_ggm_verweesd import (
    VERWEESD_STANDEN, WORKFLOW_NAAM, workflow_status, glossary_reviewers, verweesde_termen, verwerk_verweesd,
)


GLOSSARY_NAME = "GGM_Objecttypen"
GLOSSARY_DISPLAY_NAME = "GGM Objecttypen"
GLOSSARY_DESCRIPTION = (
    "Objecttypen (entiteiten) uit het Gemeentelijk Gegevensmodel (GGM), "
    "met hun definitie en attributen. Bron: "
    "https://github.com/Gemeente-Delft/Gemeentelijk-Gegevensmodel"
)

CLASSIFICATION_NAME = "GGM_Hoofddomein"
CLASSIFICATION_DISPLAY_NAME = "GGM Hoofddomein"
CLASSIFICATION_DESCRIPTION = (
    "Classificatie naar het GGM-hoofdbeleidsdomein (IV3-niveau), "
    "ter aanvulling op de fijnmazigere Domain-koppeling per (sub)domein."
)

# Extra hernoemingen voor termen die in een eerdere run al een gedisambigueerde
# naam kregen, maar waarvan die suffix in een latere versie van
# ggm_naam_disambiguatie.json is gewijzigd (bv. doordat een collisiegroep
# is uitgebreid). Format: oude_naam_in_openmetadata -> nieuwe_naam.
EXTRA_RENAMES = {
    "Aanvraag (Erfgoed)": "Aanvraag (Erfgoed - Archief)",
}

# Termen die als relict van een eerdere disambiguatie-/opschoonronde zijn
# blijven hangen en niet meer overeenkomen met enige huidige naam
# (de juiste opvolger bestaat al onder een andere naam, dus hernoemen
# zou een naamcollisie geven). Worden bij de correctie-pass verwijderd.
OBSOLETE_TERMS = [
    "Aanvraag (Inkomen)",  # voorganger van 'Aanvraag (Inkomen - Diensten)' /
                            # 'Aanvraag (Inkomen - Reden aanvraag)', beide al aanwezig
    # Oude namen met '/' of '.' -- de schone opvolgers ("... of ...") zijn al
    # apart aangemaakt, dus deze oude duplicaten zijn overtollig.
    "Deelplan/Veld",
    "Domein/Taakveld",
    "Fase/Oplevering",
    "OntbindingHuwelijk/geregistreerdPartnerschap",
    "Periodiek dienst Bijz. bijstand",
    "Rijbewijs /Certificaat",
    # Oude namen MET trailing spatie (vóór whitespace-opschoning aangemaakt).
    # De gestripte versie zonder spatie is later apart aangemaakt en is de
    # correcte/huidige naam; deze met-spatie-varianten zijn overtollig.
    "Aandachtspunt ",
    "CMDB-item ",
    "Historisch Persoon ",
    "Ontwikkelwens ",
    "Reiskosten naar het werk ",
    "VoorlopigeVoorziening ",
    # Diagram-artefacten uit een oudere extractie (v1.0.0-bronbestand met 959
    # objecttypen): legenda-placeholders uit 'Diagram RSGB > Tekenwijze' en
    # hulpvlakken uit 'Diagrammen intern gebruik'. Geen echte objecttypen,
    # geen attributen; extract_ggm.py filtert ze al uit (Diagram-packages).
    "ObjecttypeA", "ObjecttypeB", "ObjecttypeC", "ObjecttypeD",
    "ObjecttypeE", "ObjecttypeF", "ObjecttypeG",
    "DetailleringAdressenGebouwenEnTerreinen", "DetailleringKadastraleOnroerendZaken",
    "DetailleringSubjecten", "DetailleringWOZObjecttypen", "OverigImgeo",
    # NB: "Fractie" en "Rol" stonden hier tot en met v1.0.0 als "losse termen uit
    # een testrun", maar het zijn bestaande GGM-objecttypen (Afval resp. HR).
    # Ze zijn verwijderd uit deze lijst; zie ook de beveiliging in main().
]

# Als de domeinnaam in ggm_objecttypen.json niet exact overeenkomt met de
# Domain-FQN zoals eerder aangemaakt via ggm_naar_openmetadata_domains.py,
# kan hier een mapping worden opgegeven. Standaard wordt de naam 1-op-1
# gebruikt als FQN.
DOMAIN_FQN_OVERRIDES = {
    # "Sociaal domein": "Sociaal domein",
}

MAX_ATTRS_IN_DESCRIPTION = 30  # voorkom extreem lange beschrijvingen


def load_path_mapping(path):
    with open(path, "r", encoding="utf-8") as f:
        mapping = json.load(f)
    mapping.pop("_comment", None)
    return mapping


def load_disambiguation_map(path):
    """Laad de naam-disambiguatiemapping. Keys zijn JSON-strings van
    [oorspronkelijke_naam, padlijst]; values zijn de gedisambigueerde naam."""
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    result = {}
    for key, new_name in raw.items():
        orig_name, pad = json.loads(key)
        result[(orig_name, tuple(pad))] = new_name
    return result


def resolve_term_name(objecttype, disambiguation_map):
    key = (objecttype["naam"], tuple(objecttype["pad"]))
    return disambiguation_map.get(key, objecttype["naam"])


def path_key(pad):
    """Reduceer een XMI-packagepad tot maximaal 3 betekenisvolle segmenten
    (zonder 'Model ...' en 'Diagram')."""
    segs = [p for p in pad if not p.startswith("Model") and p != "Diagram"]
    return segs[:3]


def resolve_subdomain_fqn(pad, path_mapping):
    """Zoek de laagste matchende Domain-FQN voor dit objecttype-pad
    via langste-prefix-matching in path_mapping."""
    segs = path_key(pad)
    for i in range(len(segs), 0, -1):
        candidate = " > ".join(segs[:i])
        if candidate in path_mapping:
            return path_mapping[candidate]
    return None


def get_session():
    host = os.environ.get("OM_HOST")
    token = os.environ.get("OM_JWT_TOKEN")
    if not host or not token:
        sys.exit("Stel OM_HOST en OM_JWT_TOKEN als omgevingsvariabelen in.")

    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    })
    session.base_url = host.rstrip("/")
    return session


def build_relations_text(relaties, disambiguation_map):
    """Bouw de '**Relaties:**'-sectie voor de beschrijving van een objecttype,
    op basis van de uml:Association-data uit de XMI (ggm_relaties_per_object.json)."""
    if not relaties:
        return None
    lines = []
    for r in relaties:
        rel_naam = r["naam"] or "heeft relatie met"
        mult = r.get("mult")
        target_name = resolve_term_name(r["object"], disambiguation_map)
        if mult:
            lines.append(f"- {rel_naam} ({mult}) {target_name}")
        else:
            lines.append(f"- {rel_naam} {target_name}")
    return "**Relaties:**\n" + "\n".join(lines)


def load_relaties(path):
    """Laad ggm_relaties_per_object.json: per objecttype een lijst relaties
    (naam, multipliciteit, doel-objecttype), afgeleid uit uml:Association in de XMI."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    by_key = {}
    for r in data:
        by_key[(r["naam"], tuple(r["pad"]))] = r["relaties"]
    return by_key


def build_description(objecttype, relaties=None, disambiguation_map=None, relations_text=None):
    """Bouw de glossary-term-beschrijving: definitie + attributenlijst + relaties.
    Met relations_text (uit relaties.json) wordt die tekst gebruikt in plaats van
    de verouderde lijst uit ggm_relaties_per_object.json."""
    desc = objecttype["definitie"] or objecttype["naam"]

    attrs = [a for a in objecttype["attributen"] if a["naam"]]
    if attrs:
        lines = []
        for a in attrs[:MAX_ATTRS_IN_DESCRIPTION]:
            type_str = f": {a['type']}" if a["type"] else ""
            lines.append(f"- {a['naam']}{type_str}")
        if len(attrs) > MAX_ATTRS_IN_DESCRIPTION:
            lines.append(f"- ... en {len(attrs) - MAX_ATTRS_IN_DESCRIPTION} meer")
        desc += "\n\n**Attributen:**\n" + "\n".join(lines)

    if relations_text is None and relaties:
        relations_text = build_relations_text(relaties, disambiguation_map or {})
    if relations_text:
        desc += "\n\n" + relations_text

    return desc


def get_or_create_glossary(session):
    url = f"{session.base_url}/api/v1/glossaries/name/{GLOSSARY_NAME}"
    resp = session.get(url)
    if resp.status_code == 200:
        return resp.json()

    payload = {
        "name": GLOSSARY_NAME,
        "displayName": GLOSSARY_DISPLAY_NAME,
        "description": GLOSSARY_DESCRIPTION,
    }
    url = f"{session.base_url}/api/v1/glossaries"
    resp = session.post(url, json=payload)
    resp.raise_for_status()
    print(f"Glossary '{GLOSSARY_NAME}' aangemaakt.")
    return resp.json()


def get_or_create_classification(session):
    url = f"{session.base_url}/api/v1/classifications/name/{CLASSIFICATION_NAME}"
    resp = session.get(url)
    if resp.status_code == 200:
        return resp.json()

    payload = {
        "name": CLASSIFICATION_NAME,
        "displayName": CLASSIFICATION_DISPLAY_NAME,
        "description": CLASSIFICATION_DESCRIPTION,
    }
    url = f"{session.base_url}/api/v1/classifications"
    resp = session.post(url, json=payload)
    resp.raise_for_status()
    print(f"Classification '{CLASSIFICATION_NAME}' aangemaakt.")
    return resp.json()


def get_or_create_tag(session, classification_name, tag_name, description=None):
    tag_fqn = f"{classification_name}.{tag_name}"
    url = f"{session.base_url}/api/v1/tags/name/{tag_fqn}"
    resp = session.get(url)
    if resp.status_code == 200:
        return tag_fqn

    payload = {
        "name": tag_name,
        "displayName": tag_name,
        "description": description or tag_name,
        "classification": classification_name,
    }
    url = f"{session.base_url}/api/v1/tags"
    resp = session.post(url, json=payload)
    resp.raise_for_status()
    return tag_fqn


def ensure_hoofddomein_tags(session, hoofddomeinen):
    """Maak de classification en alle benodigde hoofddomein-tags vast aan."""
    get_or_create_classification(session)
    tag_fqns = {}
    for naam in hoofddomeinen:
        tag_fqns[naam] = get_or_create_tag(
            session, CLASSIFICATION_NAME, naam,
            description=f"Objecttypen die behoren tot het GGM-hoofddomein '{naam}'.",
        )
    return tag_fqns


def build_attribute_description(attr):
    """Bouw de beschrijving voor een attribuut-child-term: type + definitie + waardelijst."""
    parts = []
    if attr.get("type"):
        parts.append(f"**Type:** {attr['type']}")
    if attr.get("definitie"):
        parts.append(attr["definitie"])
    waardelijst = attr.get("waardelijst")
    if waardelijst:
        lines = ["**Toegestane waarden:**"] + [f"- {w}" for w in waardelijst]
        parts.append("\n".join(lines))
    return "\n\n".join(parts) if parts else (attr["naam"])


def resolve_related_term_fqn(glossary_fqn, attr, disambiguation_map):
    """Bepaal de FQN van het objecttype waarnaar dit attribuut verwijst (indien aanwezig),
    rekening houdend met eventuele naamdisambiguatie."""
    ref = attr.get("verwijst_naar_objecttype")
    if not ref:
        return None
    key = (ref["naam"], tuple(ref["pad"]))
    resolved_name = disambiguation_map.get(key, ref["naam"])
    return f"{glossary_fqn}.{resolved_name}"


def clean_attribute_name(name):
    """Defensieve opschoning van attribuutnamen: '/' en '.' conflicteren met
    FQN-scheidingstekens in OpenMetadata (zie bekende foutpatronen objecttypen)."""
    cleaned = name.replace("/", " of ").replace(".", "")
    cleaned = " ".join(cleaned.split())  # whitespace normaliseren
    return cleaned


def omschrijving_bestaande_term(session, term, description, beleid, rapport, own_fqn, ggm_item, pakket=None):
    """Omschrijving van een bestaande term volgens de gekozen stand (zie
    OmschrijvingBeleid). Zonder GGM-metadata (geen runrapport, geen
    ggmOmschrijvingHash) alleen 'overschrijven' of niets, zoals t/m v1.2.0.
    Retourneert (statussuffix, ggm_item met de te bewaren omschrijving-hash)."""
    if beleid is None:
        return "", ggm_item
    if rapport is None or not ggm_item:
        if beleid.modus == "overschrijven":
            return update_description_if_changed(session, term, description), ggm_item
        return "", ggm_item
    suffix, h = verwerk_omschrijving(session, term, description, beleid, rapport, own_fqn, ggm_item, pakket)
    if h:
        ggm_item = dict(ggm_item, omschrijving_hash=h)
    return suffix, ggm_item


def update_description_if_changed(session, term, new_description):
    """Patch /description als deze afwijkt van de huidige waarde.
    Retourneert een statussuffix (leeg, ' + omschrijving bijgewerkt', of foutmelding)."""
    current = term.get("description")
    if current == new_description:
        return ""

    patch = [{
        "op": "replace" if current is not None else "add",
        "path": "/description",
        "value": new_description,
    }]
    patch_url = f"{session.base_url}/api/v1/glossaryTerms/{term['id']}"
    patch_resp = session.patch(
        patch_url, data=json.dumps(patch),
        headers={"Content-Type": "application/json-patch+json"},
    )
    if patch_resp.ok:
        return " + omschrijving bijgewerkt"
    return f" + FOUT bij omschrijving-update {patch_resp.status_code}: {patch_resp.text}"


def zoek_bestaande_term(session, index, ggm_item, parent_naam, gewenste_naam, own_fqn, rapport,
                        verwachte_parent_id=None):
    """Zoek een bestaande term: eerst op EAID (ggmEaId), dan op naam.

    Wordt de term op EAID gevonden onder een andere naam, dan is het element in
    het GGM hernoemd en wordt de term hernoemd (met behoud van tags, eigen
    aanpassingen en classificaties). Retourneert (term | None, statussuffix).
    Zonder index (bijv. oude bronbestanden zonder ea_id) valt de functie terug
    op het v1.0.0-gedrag: een GET op FQN."""
    if index is None:
        resp = session.get(f"{session.base_url}/api/v1/glossaryTerms/name/{own_fqn}",
                           params={"fields": TERM_FIELDS})
        return (resp.json(), "") if resp.status_code == 200 else (None, "")

    ea_id = (ggm_item or {}).get("ea_id")
    term, hoe = index.zoek(ea_id, parent_naam, gewenste_naam)

    if hoe == "conflict":
        # De naam is in gebruik door een ander GGM-element (andere EAID). Is die
        # term verweesd, of staat hij in de bron onder een andere naam, dan wordt
        # de naam eerst vrijgemaakt en kan het nieuwe element worden aangemaakt
        # (issue #22). Anders is het een echt conflict.
        bestaand = index.term_op_naam(parent_naam, gewenste_naam)
        bestaand_eaid = (bestaand.get("extension") or {}).get("ggmEaId")
        fout, hoe_vrij = zorg_dat_naam_vrij_is(session, index, gewenste_naam, None, rapport)
        if not fout:
            return None, f" + naam vrijgemaakt ({hoe_vrij})"
        melding = {
            "fqn": own_fqn, "ea_id_ggm": ea_id,
            "ea_id_in_openmetadata": bestaand_eaid,
            "bestaande_term_in_ggm": index.in_bron(bestaand_eaid),
            "reden": fout,
        }
        if rapport is not None:
            rapport["eaid_conflicten"].append(melding)
        return None, f"FOUT: naam al in gebruik door ander GGM-element: {fout}"

    if term is None:
        # Nieuw element. OpenMetadata eist een glossary-brede unieke naam
        # (hoofdletterongevoelig, ook tegenover soft-verwijderde termen).
        fout, hoe_vrij = zorg_dat_naam_vrij_is(session, index, gewenste_naam, None, rapport)
        if fout:
            if rapport is not None:
                rapport["eaid_conflicten"].append({"fqn": own_fqn, "ea_id_ggm": ea_id, "reden": fout})
            return None, f"FOUT: naam niet beschikbaar: {fout}"
        return None, (f" + naam vrijgemaakt ({hoe_vrij})" if hoe_vrij else "")

    suffix = ""
    if hoe == "eaid_hersteld":
        # GGM 3.0.0: afgekapte GUID aangevuld met '0' (zie om_ggm_metadata.afgekapte_eaid).
        # ggmEaId wordt hieronder via pas_ggm_metadata_toe naar de nieuwe waarde gezet.
        oude_eaid = (term.get("extension") or {}).get("ggmEaId")
        if rapport is not None:
            rapport["eaid_hersteld"].append({"ea_id": ea_id, "was": oude_eaid,
                                             "fqn": term.get("fullyQualifiedName")})
        suffix = f" + EAID hersteld (was {oude_eaid})"
    via_eaid = hoe in ("eaid", "eaid_hersteld")

    if via_eaid and verwachte_parent_id:
        huidige_parent = (term.get("parent") or {}).get("id")
        if huidige_parent and huidige_parent != verwachte_parent_id:
            # Issue #21: het attribuut staat in het GGM (zelfde EAID) onder een
            # ander objecttype. Verplaatsen met behoud van id, geschiedenis en
            # lokale aanvullingen; het hernoemen volgt hieronder via de EAID.
            van_fqn = term.get("fullyQualifiedName")
            term, fout = verplaats_term(session, index, term, verwachte_parent_id, parent_naam,
                                        own_fqn.rsplit(".", 1)[0])
            if fout:
                if rapport is not None:
                    rapport["verplaatsen_mislukt"].append({"ea_id": ea_id, "fqn_openmetadata": van_fqn,
                                                           "verwacht_fqn": own_fqn, "reden": fout})
                return None, f"FOUT bij verplaatsen '{van_fqn}' naar '{parent_naam}': {fout}"
            if rapport is not None:
                rapport["verplaatst"].append({"ea_id": ea_id, "van": van_fqn, "naar": own_fqn})
            suffix += f" + verplaatst (was '{van_fqn}')"

    if via_eaid and term["name"] != gewenste_naam:
        oude_naam = term["name"]
        fout, _ = zorg_dat_naam_vrij_is(session, index, gewenste_naam, term["id"], rapport)
        if fout:
            if rapport is not None:
                rapport["hernoemen_mislukt"].append({"ea_id": ea_id, "van": oude_naam, "naar": gewenste_naam,
                                                     "reden": fout})
            return None, f"FOUT bij hernoemen (EAID) '{oude_naam}' -> '{gewenste_naam}': {fout}"
        index.verwijder(term)
        try:
            term = hernoem_term(session, term, gewenste_naam)
        except RuntimeError as e:
            index.voeg_toe(term)
            if rapport is not None:
                rapport["hernoemen_mislukt"].append({"ea_id": ea_id, "van": oude_naam, "naar": gewenste_naam,
                                                     "reden": str(e)[:300]})
            return None, f"FOUT bij hernoemen (EAID) '{oude_naam}' -> '{gewenste_naam}': {e}"
        index.voeg_toe(term)
        if rapport is not None:
            rapport["hernoemd_via_eaid"].append({"ea_id": ea_id, "van": oude_naam, "naar": gewenste_naam})
        suffix += f" + hernoemd via EAID (was '{oude_naam}')"
    elif hoe == "naam" and ea_id and not (term.get("extension") or {}).get("ggmEaId"):
        suffix = " + EAID gekoppeld"
    return term, suffix


def zorg_dat_naam_vrij_is(session, index, naam, eigen_id, rapport):
    """Zorg dat 'naam' beschikbaar is voor het element met term-id eigen_id
    (None voor een nieuw element). Retourneert (fout, hoe):
      fout None en hoe None:  de naam was al vrij (of is van de term zelf);
      fout None en hoe tekst: de naam is vrijgemaakt;
      fout tekst:             de naam is niet vrij te maken.

    Bezet door een andere term:
      - verweesd (EAID niet meer in het GGM): toevoeging ' (vervallen)' (#18);
      - in het GGM onder een andere naam (wordt later in deze run hernoemd):
        nu al hernoemen naar die naam (#22, bijv. Geo-Object -> IMGeo-object
        vóór het aanmaken van het nieuwe Geo-object);
      - in het GGM onder deze naam, of zonder ggmEaId: echt conflict.
    Bezet door een soft-verwijderde term: niet automatisch oplossen; die term
    moet definitief worden verwijderd of hersteld (#22/#23)."""
    if index is None:
        return None, None
    bezet = index.term_op_termnaam(naam)
    if bezet is not None and bezet["id"] != eigen_id:
        eaid = (bezet.get("extension") or {}).get("ggmEaId")
        fqn = bezet.get("fullyQualifiedName")
        if not eaid:
            return f"'{fqn}' (zonder ggmEaId); handmatig beoordelen", None
        if not index.in_bron(eaid):
            fout = maak_naam_vrij(session, index, bezet, rapport)
            return (fout, None) if fout else (None, f"'{fqn}' is verweesd en kreeg '{VERVALLEN.strip()}'")
        doel = index.gewenste_naam_van(eaid)
        if doel and naamsleutel(doel) != naamsleutel(naam):
            fout = hernoem_vooraf(session, index, bezet, doel, rapport)
            return (fout, None) if fout else (None, f"'{fqn}' vooraf hernoemd naar '{doel}' volgens het GGM")
        return (f"'{fqn}' ({eaid}) staat onder deze naam in het GGM; handmatig beoordelen", None)
    verwijderd = index.verwijderd_met_naam(naam)
    if verwijderd is not None and verwijderd["id"] != eigen_id:
        return (f"'{verwijderd.get('fullyQualifiedName')}' is verwijderd (soft delete) maar houdt de naam bezet; "
                f"definitief verwijderen (hard delete) of herstellen", None)
    return None, None


def hernoem_vooraf(session, index, term, doel, rapport):
    """Hernoem een term die in het GGM al een andere naam heeft, omdat een ander
    element zijn huidige naam nodig heeft (issue #22). Bij een objecttype krijgen
    de attributen in de index de nieuwe parentnaam; hun eigen naam
    ('<Objecttype> <attribuut>') wordt later in deze run via hun EAID bijgewerkt.
    Retourneert None bij succes, anders de reden."""
    ea_id = (term.get("extension") or {}).get("ggmEaId")
    oude = term["name"]
    fout, _ = zorg_dat_naam_vrij_is(session, index, doel, term["id"], rapport)
    if fout:
        return f"vooraf hernoemen van '{oude}' naar '{doel}' niet mogelijk: {fout}"
    kinderen = index.kinderen_van(oude) if not term.get("parent") else []
    index.verwijder(term)
    try:
        nieuw = hernoem_term(session, term, doel)
    except RuntimeError as e:
        index.voeg_toe(term)
        return f"vooraf hernoemen van '{oude}' naar '{doel}' mislukt: {e}"
    index.voeg_toe(nieuw)
    for kind in kinderen:
        index.verwijder(kind)
        kind["parent"] = dict(kind.get("parent") or {}, name=doel)
        index.voeg_toe(kind)
    if rapport is not None:
        rapport["hernoemd_via_eaid"].append({"ea_id": ea_id, "van": oude, "naar": doel, "vooraf": True})
    return None


# Wachten op moveAsync (issue #21): OpenMetadata verplaatst een term
# asynchroon en geeft direct een jobId terug.
VERPLAATS_TIMEOUT = 120   # seconden
VERPLAATS_INTERVAL = 1.0  # seconden tussen controles


def verplaats_term(session, index, term, nieuwe_parent_id, nieuwe_parent_naam, nieuwe_parent_fqn):
    """Verplaats een term naar een andere parent met PUT .../moveAsync en wacht
    tot OpenMetadata de verplaatsing heeft doorgevoerd (proef 17-12-2026, OM
    2.1.1: id, ggmEaId en versiegeschiedenis blijven behouden).
    Retourneert (term, None) bij succes, anders (term, reden)."""
    r = session.put(
        f"{session.base_url}/api/v1/glossaryTerms/{term['id']}/moveAsync",
        data=json.dumps({"parent": {"id": nieuwe_parent_id, "type": "glossaryTerm"}}),
        headers={"Content-Type": "application/json"},
    )
    if not r.ok:
        return term, f"moveAsync {r.status_code}: {r.text[:300]}"
    job = (r.json() or {}).get("jobId") if r.text else None
    einde = time.monotonic() + VERPLAATS_TIMEOUT
    while True:
        g = session.get(f"{session.base_url}/api/v1/glossaryTerms/{term['id']}", params={"fields": "parent"})
        if g.ok and ((g.json().get("parent") or {}).get("id") == nieuwe_parent_id):
            break
        if time.monotonic() >= einde:
            return term, f"verplaatsing niet doorgevoerd binnen {VERPLAATS_TIMEOUT} s (jobId {job})"
        time.sleep(VERPLAATS_INTERVAL)
    index.verwijder(term)
    term = dict(term, parent={"id": nieuwe_parent_id, "type": "glossaryTerm", "name": nieuwe_parent_naam,
                              "fullyQualifiedName": nieuwe_parent_fqn},
                fullyQualifiedName=f"{nieuwe_parent_fqn}.{term['name']}")
    index.voeg_toe(term)
    return term, None


VERVALLEN = " (vervallen)"


def maak_naam_vrij(session, index, bezet, rapport):
    """Issue #18: een GGM-element wordt via zijn EAID hernoemd naar een naam die
    nog wordt gebruikt door een andere term. Is die andere term verweesd (zijn
    ggmEaId staat niet meer in het GGM), dan krijgt hij de toevoeging
    ' (vervallen)' en is de naam vrij. Bij een objecttype gaan de attributen mee
    ('<naam> x' wordt '<naam> (vervallen) x'), zodat de naamgeving
    '<Objecttype> <attribuut>' blijft kloppen. De term wordt niet verwijderd: er
    kunnen classificaties en eigen aanpassingen aan hangen.
    Retourneert None als de naam vrij is, anders de reden waarom niet."""
    eaid = (bezet.get("extension") or {}).get("ggmEaId")
    if not eaid:
        return f"naam in gebruik door '{bezet.get('fullyQualifiedName')}' zonder ggmEaId; handmatig beoordelen"
    if index.in_bron(eaid):
        return (f"naam in gebruik door '{bezet.get('fullyQualifiedName')}' ({eaid}), dat nog in het GGM staat; "
                f"handmatig beoordelen")

    oude = bezet["name"]
    nieuwe, i = oude + VERVALLEN, 2
    while index.naam_bezet(nieuwe):
        nieuwe, i = f"{oude} (vervallen {i})", i + 1

    kinderen = []
    if not bezet.get("parent"):
        kinderen = [t for t in index.kinderen_van(oude) if t["name"].startswith(oude + " ")]

    index.verwijder(bezet)
    try:
        nieuw = hernoem_term(session, bezet, nieuwe)
    except RuntimeError as e:
        index.voeg_toe(bezet)
        return f"vrijmaken van '{oude}' mislukt: {e}"
    index.voeg_toe(nieuw)
    vrijgemaakt = [{"ea_id": eaid, "van": oude, "naar": nieuwe}]

    for kind in kinderen:
        kind_nieuw = nieuwe + kind["name"][len(oude):]
        index.verwijder(kind)
        try:
            k = hernoem_term(session, kind, kind_nieuw)
        except RuntimeError as e:
            index.voeg_toe(kind)
            vrijgemaakt.append({"ea_id": (kind.get("extension") or {}).get("ggmEaId"), "van": kind["name"],
                                "naar": kind_nieuw, "fout": str(e)[:300]})
            continue
        k["parent"] = dict(k.get("parent") or {}, name=nieuwe)
        index.voeg_toe(k)
        vrijgemaakt.append({"ea_id": (kind.get("extension") or {}).get("ggmEaId"), "van": kind["name"],
                            "naar": kind_nieuw})

    if rapport is not None:
        rapport["naam_vrijgemaakt"].extend(vrijgemaakt)
    return None


def pas_ggm_metadata_toe(session, term, ggm_item, index, release, rapport, own_fqn, status):
    """Zet ggmEaId/ggmRelease/ggmInhoudHash/... , GEMMA-link en synoniemen."""
    if not ggm_item or (not ggm_item.get("ea_id") and not ggm_item.get("inhoud_hash")):
        return status, term
    suffix, term, gewijzigd = werk_ggm_metadata_bij(session, term, ggm_item, release)
    if index is not None:
        index.voeg_toe(term)
    if rapport is not None:
        if ggm_item.get("ea_id"):
            rapport["_geziene_eaids"].add(ggm_item["ea_id"])
        if gewijzigd:
            rapport["inhoud_gewijzigd"].append({"ea_id": ggm_item.get("ea_id"), "fqn": own_fqn})
    return status + suffix, term


def get_or_create_attribute_term(session, glossary_fqn, parent_fqn, parent_display_name, attr_name, description, related_term_fqn=None, beleid=None,
                                 ggm_item=None, index=None, release=None, rapport=None, parent_id=None, pakket=None):
    """Maak (of vind) een attribuut als child glossary term onder een objecttype-term.

    De OpenMetadata-naam-validatie voor GlossaryTerm.name is glossary-breed (niet per FQN),
    waardoor generieke attribuutnamen als 'naam', 'titel', 'code' globaal botsen zodra ze
    bij meerdere objecttypen voorkomen. Conform de OpenMetadata best practice voor
    contextrijke termnamen (bv. 'User Phone Number' vs. 'Business Phone Number') wordt de
    term-naam daarom '<Objecttype> <Attribuut>' (bv. 'Raadslid naam'), wat zowel uniek is
    als de PII-relevante context meegeeft. FQN blijft GGM_Objecttypen.<Objecttype>.<naam>."""
    attr_name = clean_attribute_name(attr_name)
    combined_name = f"{parent_display_name} {attr_name}"
    own_fqn = f"{parent_fqn}.{combined_name}"

    term, status = zoek_bestaande_term(
        session, index, ggm_item, parent_display_name, combined_name, own_fqn, rapport,
        verwachte_parent_id=parent_id,
    )
    if status and status.startswith("FOUT"):
        return own_fqn, status
    if term is not None:
        status = "bestaat al" + (status or "")
        suffix, ggm_item = omschrijving_bestaande_term(session, term, description, beleid, rapport, own_fqn,
                                                       ggm_item, pakket)
        status += suffix
    else:
        payload = {
            "name": combined_name,
            "displayName": combined_name,
            "description": description,
            "glossary": glossary_fqn,
            "parent": parent_fqn,
        }
        url = f"{session.base_url}/api/v1/glossaryTerms"
        resp = session.post(url, json=payload)
        if not resp.ok:
            return own_fqn, f"FOUT bij aanmaken {resp.status_code}: {resp.text}"
        term = resp.json()
        status = "aangemaakt" + (status or "")
        if ggm_item:
            ggm_item = dict(ggm_item, omschrijving_hash=omschrijving_hash(term.get("description")))

    status, term = pas_ggm_metadata_toe(session, term, ggm_item, index, release, rapport, own_fqn, status)

    if related_term_fqn:
        related = term.get("relatedTerms") or []
        related_fqns = {
            r.get("fullyQualifiedName") or r.get("term", {}).get("fullyQualifiedName")
            for r in related
        }
        if related_term_fqn not in related_fqns:
            check = session.get(f"{session.base_url}/api/v1/glossaryTerms/name/{related_term_fqn}")
            if check.status_code == 200:
                target_id = check.json().get("id")
                related_ref = {"relationType": "relatedTo", "term": {"id": target_id, "type": "glossaryTerm"}}
                patch = [{
                    "op": "add" if not related else "replace",
                    "path": "/relatedTerms",
                    "value": related + [related_ref],
                }]
                patch_url = f"{session.base_url}/api/v1/glossaryTerms/{term['id']}"
                patch_resp = session.patch(
                    patch_url, data=json.dumps(patch),
                    headers={"Content-Type": "application/json-patch+json"},
                )
                if patch_resp.ok:
                    status += " + relatedTerm gekoppeld"
                else:
                    status += f" + FOUT bij relatedTerm {patch_resp.status_code}: {patch_resp.text}"

    return own_fqn, status


def load_attributen(path):
    """Laad ggm_attributen.json: lijst van {naam, pad, attributen} per objecttype."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    by_key = {}
    for r in data:
        by_key[(r["naam"], tuple(r["pad"]))] = r["attributen"]
    return by_key


def domain_exists(session, domain_fqn):
    url = f"{session.base_url}/api/v1/domains/name/{domain_fqn}"
    resp = session.get(url)
    if resp.status_code == 200:
        return resp.json()
    return None


def get_or_create_term(session, glossary_fqn, name, description, domain=None, tag_fqn=None, beleid=None, related_term_fqns=None,
                       ggm_item=None, index=None, release=None, rapport=None):
    own_fqn = f"{glossary_fqn}.{name}"

    term, zoekstatus = zoek_bestaande_term(session, index, ggm_item, None, name, own_fqn, rapport)
    if zoekstatus and zoekstatus.startswith("FOUT"):
        return own_fqn, zoekstatus, None
    if term is not None:
        already_existed = True
    else:
        payload = {
            "name": name,
            "displayName": name,
            "description": description,
            "glossary": glossary_fqn,
        }
        url = f"{session.base_url}/api/v1/glossaryTerms"
        resp = session.post(url, json=payload)
        if not resp.ok:
            return own_fqn, f"FOUT bij aanmaken {resp.status_code}: {resp.text}", None
        term = resp.json()
        already_existed = False
        if ggm_item:
            ggm_item = dict(ggm_item, omschrijving_hash=omschrijving_hash(term.get("description")))

    status = "bestaat al" if already_existed else "aangemaakt"
    status += zoekstatus or ""

    if already_existed:
        suffix, ggm_item = omschrijving_bestaande_term(session, term, description, beleid, rapport, own_fqn, ggm_item)
        status += suffix

    status, term = pas_ggm_metadata_toe(session, term, ggm_item, index, release, rapport, own_fqn, status)

    if domain:
        current_domains = term.get("domains") or []
        current_fqns = {d.get("fullyQualifiedName") for d in current_domains}
        if domain["fullyQualifiedName"] not in current_fqns:
            domain_ref = {
                "id": domain["id"],
                "type": "domain",
                "name": domain["name"],
                "fullyQualifiedName": domain["fullyQualifiedName"],
            }
            patch = [{
                "op": "add" if not current_domains else "replace",
                "path": "/domains",
                "value": [domain_ref],
            }]
            patch_url = f"{session.base_url}/api/v1/glossaryTerms/{term['id']}"
            patch_resp = session.patch(
                patch_url, data=json.dumps(patch),
                headers={"Content-Type": "application/json-patch+json"},
            )
            if patch_resp.ok:
                status += " + domain gekoppeld"
            else:
                status += f" + FOUT bij domain-koppeling {patch_resp.status_code}: {patch_resp.text}"

    if tag_fqn:
        current_tags = term.get("tags") or []
        current_tag_fqns = {t.get("tagFQN") for t in current_tags}
        if tag_fqn not in current_tag_fqns:
            new_tag = {"tagFQN": tag_fqn, "source": "Classification", "labelType": "Manual", "state": "Confirmed"}
            patch = [{
                "op": "add" if not current_tags else "replace",
                "path": "/tags",
                "value": current_tags + [new_tag],
            }]
            patch_url = f"{session.base_url}/api/v1/glossaryTerms/{term['id']}"
            patch_resp = session.patch(
                patch_url, data=json.dumps(patch),
                headers={"Content-Type": "application/json-patch+json"},
            )
            if patch_resp.ok:
                status += " + tag toegevoegd"
            else:
                status += f" + FOUT bij tag {patch_resp.status_code}: {patch_resp.text}"

    if related_term_fqns:
        related = term.get("relatedTerms") or []
        related_fqns = {
            r.get("fullyQualifiedName") or r.get("term", {}).get("fullyQualifiedName")
            for r in related
        }

        # Controleer per doelterm of deze al bestaat — OpenMetadata geeft een
        # 500 (null UUID) als de doelterm nog niet bestaat bij de PATCH.
        # Sla niet-bestaande doeltermen over; een volgende run is zelf-herstellend.
        nieuwe = []
        for fqn in related_term_fqns:
            if fqn in related_fqns or fqn == own_fqn:
                continue
            check = session.get(f"{session.base_url}/api/v1/glossaryTerms/name/{fqn}")
            if check.status_code == 200:
                target_id = check.json().get("id")
                nieuwe.append({"relationType": "relatedTo", "term": {"id": target_id, "type": "glossaryTerm"}})

        if nieuwe:
            patch = [{
                "op": "add" if not related else "replace",
                "path": "/relatedTerms",
                "value": related + nieuwe,
            }]
            patch_url = f"{session.base_url}/api/v1/glossaryTerms/{term['id']}"
            patch_resp = session.patch(
                patch_url, data=json.dumps(patch),
                headers={"Content-Type": "application/json-patch+json"},
            )
            if patch_resp.ok:
                status += f" + {len(nieuwe)} relatedTerm(s) gekoppeld"
            else:
                status += f" + FOUT bij relatedTerms {patch_resp.status_code}: {patch_resp.text}"

    return own_fqn, status, term.get("id")


def list_all_glossary_terms(session, glossary_id):
    """Haal alle terms van een glossary op als naam->term dict.
    Sinds v1.1.0 gepagineerd: v1.0.0 haalde maximaal 1000 termen op, waardoor
    de correctie-pass bij >5.000 termen een deel van de glossary miste."""
    by_name = {}
    for term in haal_alle_termen(session, glossary_id, fields="domains,tags,parent,extension"):
        by_name[term["name"]] = term
    return by_name


def rename_term(session, glossary_id, terms_by_name, old_name, new_name):
    """Hernoem een reeds bestaande glossary term (correctie voor disambiguatie).
    Gebruikt een vooraf opgehaalde naam->term-lookup i.p.v. de FQN-name-route,
    omdat namen met '/' of '.' de FQN-lookup laten falen."""
    term = terms_by_name.get(old_name)
    if term is None:
        return None  # term bestaat niet (onder deze naam), niets te hernoemen

    if term["name"] == new_name:
        return "al correct"

    patch = [
        {"op": "replace", "path": "/name", "value": new_name},
        {"op": "replace", "path": "/displayName", "value": new_name},
    ]
    patch_url = f"{session.base_url}/api/v1/glossaryTerms/{term['id']}"
    patch_resp = session.patch(
        patch_url, data=json.dumps(patch),
        headers={"Content-Type": "application/json-patch+json"},
    )
    if patch_resp.ok:
        # houd de lokale lookup-cache in sync
        terms_by_name.pop(old_name, None)
        new_term = patch_resp.json()
        terms_by_name[new_name] = new_term
        return "hernoemd"
    return f"FOUT {patch_resp.status_code}: {patch_resp.text}"


def rename_top_level_term(session, glossary_id, terms_by_name, old_name, new_name):
    """Wrapper om rename_term die alleen top-level objecttype-termen (zonder parent)
    hernoemt. Voorkomt dat een attribuut-child-term die toevallig dezelfde naam
    draagt (bv. 'locatie' als attribuut van 'Vergadering') per ongeluk wordt
    hernoemd in plaats van het bedoelde objecttype."""
    term = terms_by_name.get(old_name)
    if term is None or term.get("parent"):
        return None
    return rename_term(session, glossary_id, terms_by_name, old_name, new_name)


def rename_old_style_attribute_terms(session, glossary_id, terms_by_name):
    """Eenmalige correctie: child-terms die zijn aangemaakt vóór de invoering van de
    '<Objecttype> <Attribuut>'-naamgeving (toen attribuutnamen nog kaal waren, bv.
    'naam' onder 'Raadslid') worden hernoemd naar '<Objecttype> <Attribuut>'.
    Termen met een ggmEaId worden overgeslagen: hun naam volgt via de EAID het GGM,
    en een verweesd attribuut onder een hernoemd objecttype (bijv. 'Overbruggingsobject
    aanleghoogte' onder 'Overbrugging') moet ongemoeid blijven. Hernoemen zou in
    OpenMetadata 2.1 bovendien via de goedkeuringsworkflow de status Deprecated
    terugzetten naar Approved (testlading GGM 3.0.0, 18-12-2026).
    Retourneert het aantal hernoemingen."""
    n_renamed = 0
    # Itereer over een snapshot van de items, want terms_by_name wijzigt tijdens het renamen
    for name, term in list(terms_by_name.items()):
        parent = term.get("parent")
        if not parent:
            continue
        if (term.get("extension") or {}).get("ggmEaId"):
            continue  # EAID-tijdperk: naam wordt via de EAID bepaald
        parent_name = parent.get("name")
        if name.startswith(f"{parent_name} "):
            continue  # al in nieuwe stijl

        new_name = f"{parent_name} {name}"
        if new_name in terms_by_name:
            print(f"  WAARSCHUWING: kan '{name}' (parent '{parent_name}') niet hernoemen "
                  f"naar '{new_name}': bestaat al.")
            continue

        result = rename_term(session, glossary_id, terms_by_name, name, new_name)
        if result == "hernoemd":
            print(f"  Hernoemd (attribuut, oude stijl): '{name}' -> '{new_name}'")
            n_renamed += 1
        elif result and result.startswith("FOUT"):
            print(f"  FOUT bij hernoemen attribuut '{name}' -> '{new_name}': {result}")
    return n_renamed


def delete_term(session, terms_by_name, name):
    """Verwijder een verouderde/overtollige glossary term op naam.
    OBSOLETE_TERMS betreft uitsluitend top-level objecttype-termen; een
    attribuut-child-term met dezelfde naam (heeft een 'parent') wordt
    overgeslagen om te voorkomen dat per ongeluk een attribuut wordt
    verwijderd."""
    term = terms_by_name.get(name)
    if term is None or term.get("parent"):
        return None  # bestaat niet (meer), of is een attribuut-child -> niets te verwijderen

    url = f"{session.base_url}/api/v1/glossaryTerms/{term['id']}"
    resp = session.delete(url, params={"hardDelete": "true"})
    if resp.ok or resp.status_code == 404:
        terms_by_name.pop(name, None)
        return "verwijderd"
    return f"FOUT {resp.status_code}: {resp.text}"


def schrijf_runrapport(rapport, index, versie, alle_domeinen):
    """Schrijf een runrapport met hernoemingen, inhoudelijke wijzigingen,
    conflicten, fouten en verweesde termen.

    verweesd:     termen met een ggmEaId die niet (meer) in de bronbestanden van
                  deze lading staan. Die worden NIET automatisch verwijderd; er
                  kunnen classificaties en eigen aanpassingen aan hangen.
    niet_verwerkt: EAID's die wel in de bron staan en in deze lading verwerkt
                  hadden moeten worden, maar door een fout zijn overgeslagen
                  (tot en met v1.2.0 telden die als verweesd, issue #18)."""
    gezien = rapport.pop("_geziene_eaids")
    verwacht = rapport.pop("_verwachte_eaids", set())
    if "verweesd" not in rapport:
        rapport["verweesd"] = sorted(
            [{"ea_id": eaid, "fqn": t.get("fullyQualifiedName")}
             for eaid, t in index.op_eaid.items() if not index.in_bron(eaid)],
            key=lambda x: x["fqn"] or "",
        )
    rapport["niet_verwerkt"] = sorted(verwacht - gezien)
    rapport["afgerond"] = datetime.now().isoformat(timespec="seconds")
    map_ = os.path.join("data", versie) if versie else "."
    os.makedirs(map_, exist_ok=True)
    pad = os.path.join(map_, f"run_ggm_metadata_{datetime.now():%Y%m%d_%H%M%S}.json")
    with open(pad, "w", encoding="utf-8") as f:
        json.dump(rapport, f, ensure_ascii=False, indent=2)
    n_overgeslagen = sum(x["aantal"] for x in rapport["attributen_overgeslagen"])
    print(f"Runrapport: {pad}")
    print(f"  {len(rapport['hernoemd_via_eaid'])} hernoemd via EAID, "
          f"{len(rapport['eaid_hersteld'])} EAID hersteld, "
          f"{len(rapport['inhoud_gewijzigd'])} inhoudelijk gewijzigd, "
          f"{len(rapport['naam_vrijgemaakt'])} naam vrijgemaakt, "
          f"{len(rapport['eaid_conflicten'])} conflicten, "
          f"{len(rapport['verplaatst'])} verplaatst"
          + (f" ({len(rapport['verplaatsen_mislukt'])} mislukt)" if rapport.get("verplaatsen_mislukt") else "")
          + f", {len(rapport['verweesd'])} verweesd")
    print(f"  Omschrijvingen ({rapport['omschrijvingen']}): {len(rapport['omschrijving_bijgewerkt'])} bijgewerkt, "
          f"{len(rapport['omschrijving_lokaal_ggm_gewijzigd'])} lokaal aangepast en GGM gewijzigd (te beoordelen), "
          f"{len(rapport['omschrijving_lokaal_behouden'])} lokaal aangepast behouden, "
          f"{len(rapport['omschrijving_lokaal_overschreven'])} lokaal aangepast overschreven"
          f"{', ' + str(rapport['omschrijving_historie_opgevraagd']) + ' keer versiegeschiedenis opgevraagd' if rapport.get('omschrijving_historie_opgevraagd') else ''}")
    if rapport.get("verweesd_stand") and rapport["verweesd_stand"] != "laten":
        print(f"  Verweesd (--verweesd {rapport['verweesd_stand']}): "
              f"{len(rapport.get('verweesd_deprecated', []))} Deprecated, "
              f"{len(rapport.get('verweesd_verwijderd', []))} keer verwijderd, "
              f"{len(rapport.get('verweesd_niet_gemarkeerd', [])) + len(rapport.get('verweesd_niet_verwijderd', []))}"
              f" niet afgehandeld")
    print(f"  {len(rapport['fouten'])} fouten, {n_overgeslagen} attributen overgeslagen, "
          f"{len(rapport['niet_verwerkt'])} niet verwerkt")
    if rapport["fouten"]:
        print("  LET OP: er waren fouten; zie 'fouten' en 'niet_verwerkt' in het runrapport.")


def resolve_data_pad(versie, bestandsnaam, override=None):
    """Bepaal het pad naar een bronbestand.
    - Als 'override' is opgegeven (expliciet --argument), gebruik die.
    - Als 'versie' is opgegeven, gebruik data/<versie>/<bestandsnaam>.
    - Anders: bestandsnaam in de huidige map (legacy / lokaal gebruik)."""
    if override is not None:
        return override
    if versie:
        return os.path.join("data", versie, bestandsnaam)
    return bestandsnaam


def zet_glossary(naam):
    """Gebruik een andere glossary dan GGM_Objecttypen (bijv. om te testen)."""
    global GLOSSARY_NAME, GLOSSARY_DISPLAY_NAME
    GLOSSARY_NAME = naam
    GLOSSARY_DISPLAY_NAME = naam.replace("_", " ")


def main():
    parser = argparse.ArgumentParser(
        description="Laad GGM-objecttypen als glossary terms in OpenMetadata.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Voorbeelden:
  # Eenvoudigst: versie opgeven, alle paden worden automatisch bepaald
  python3 ggm_objecttypen_naar_openmetadata.py --versie v2.5.1 --alle --met-attributen --met-relaties

  # Lokale afwijkingen in relaties herstellen volgens het GGM (standaard: alleen melden)
  python3 ggm_objecttypen_naar_openmetadata.py --versie v2.5.1 --alle --met-relaties --ggm-leidend

  # Specifiek domein testen
  python3 ggm_objecttypen_naar_openmetadata.py --versie v2.5.1 --domein "Economie"

  # Individuele padoverride (overschrijft --versie voor dat bestand)
  python3 ggm_objecttypen_naar_openmetadata.py --versie v2.5.1 --alle --mapping mijn_mapping.json
        """,
    )
    parser.add_argument("--versie", help="GGM-versie (bijv. v2.5.1) — bepaalt automatisch de datamap data/<versie>/")
    parser.add_argument("--data", default=None, help="Pad naar ggm_objecttypen.json (overschrijft --versie)")
    parser.add_argument("--mapping", default=None, help="Pad naar ggm_pad_naar_domain.json (overschrijft --versie)")
    parser.add_argument("--namen", default=None, help="Pad naar ggm_naam_disambiguatie.json (overschrijft --versie)")
    parser.add_argument("--attributen", default=None, help="Pad naar ggm_attributen.json (overschrijft --versie)")
    parser.add_argument("--met-attributen", action="store_true", help="Laad ook attributen als child glossary terms onder elk objecttype")
    parser.add_argument("--relaties", default=None,
                        help="Pad naar relaties.json (overschrijft --versie). Ontbreekt dat bestand, "
                             "dan wordt het verouderde ggm_relaties_per_object.json gebruikt")
    parser.add_argument("--met-relaties", action="store_true",
                        help="Laad relaties tussen objecttypen als getypeerde relatedTerms (relatedTo, partOf, "
                             "broader) met de custom properties ggmRelaties en ggmRelatiesData")
    parser.add_argument("--ggm-leidend", action="store_true",
                        help="Herstel lokale afwijkingen in de relaties volgens het GGM (standaard: alleen melden)")
    parser.add_argument("--omschrijvingen", choices=OMSCHRIJVING_STANDEN, default="ggm-volgen",
                        help="Omschrijving van bestaande termen: 'ggm-volgen' (standaard) werkt bij naar het GGM, "
                             "behalve lokaal aangepaste omschrijvingen; die blijven staan en komen in het runrapport "
                             "als het GGM ze heeft gewijzigd. 'behouden' werkt niets bij; 'overschrijven' alles")
    parser.add_argument("--forceer-omschrijving", action="store_true",
                        help="Zelfde als --omschrijvingen overschrijven (t/m v1.2.0 de enige manier om bij te werken)")
    parser.add_argument("--pipeline-accounts", default="",
                        help="Kommagescheiden accounts waarmee de pipeline eerder heeft geladen, naast het account "
                             "van deze sessie (bijv. admin). Alleen nodig voor de eerste lading met v1.3.0: een "
                             "omschrijving die door een ander account is gezet, telt als lokale aanpassing")
    parser.add_argument("--verweesd", choices=VERWEESD_STANDEN, default="deprecated",
                        help="Termen waarvan de EAID niet meer in het GGM staat: 'deprecated' (standaard) zet ze op "
                             "Deprecated; 'verwijderen' verwijdert ze definitief (bedoeld voor een demo zonder "
                             "lokale gegevens); 'laten' meldt ze alleen. Alleen bij --alle. In OpenMetadata 2.1 "
                             f"kan Deprecated alleen met de workflow {WORKFLOW_NAAM} opgeschort (servicewindow)")
    parser.add_argument("--workflow-actief-toestaan", action="store_true",
                        help=f"Toch laden als de woordenlijst reviewers heeft en {WORKFLOW_NAAM} actief is. Elke "
                             "bijgewerkte term wordt dan een goedkeuringstaak; normaal stopt de lading vooraf")
    parser.add_argument("--domein", help="Naam van het te laden hoofddomein (exact zoals in ggm_objecttypen.json)")
    parser.add_argument("--alle", action="store_true", help="Laad alle hoofddomeinen")
    parser.add_argument("--list", action="store_true", help="Toon beschikbare hoofddomeinen en stop")
    parser.add_argument("--glossary", default=None,
                        help=f"Naam van de glossary (default: {GLOSSARY_NAME}). Handig om naast een "
                             "bestaande glossary te testen, bijv. --glossary GGM_Objecttypen_test")
    parser.add_argument("--release", default=None, help="Waarde voor ggmRelease (default: de waarde van --versie)")
    parser.add_argument("--zonder-ggm-metadata", action="store_true",
                        help="Sla EAID-matching en GGM-herkomstmetadata over (gedrag van v1.0.0)")
    args = parser.parse_args()

    v = args.versie
    if args.glossary:
        zet_glossary(args.glossary)

    pad_objecttypen  = resolve_data_pad(v, "ggm_objecttypen.json",          args.data)
    pad_mapping      = resolve_data_pad(v, "ggm_pad_naar_domain.json",       args.mapping)
    pad_namen        = resolve_data_pad(v, "ggm_naam_disambiguatie.json",    args.namen)
    pad_attributen   = resolve_data_pad(v, "ggm_attributen.json",            args.attributen)
    pad_relaties     = resolve_data_pad(v, "relaties.json",                  args.relaties)
    pad_relaties_oud = resolve_data_pad(v, "ggm_relaties_per_object.json",   None)

    if v:
        print(f"GGM-versie: {v}  (datamap: data/{v}/)\n")

    with open(pad_objecttypen, "r", encoding="utf-8") as f:
        objecttypen = json.load(f)

    hoofddomeinen = sorted(set(o["domein"] for o in objecttypen))

    if args.list:
        print("Beschikbare hoofddomeinen:")
        for d in hoofddomeinen:
            n = sum(1 for o in objecttypen if o["domein"] == d)
            print(f"  {d!r}  ({n} objecttypen)")
        return

    if not args.domein and not args.alle:
        parser.error("Geef --domein \"<naam>\", --alle, of --list op.")

    if args.domein and args.domein not in hoofddomeinen:
        sys.exit(f"Onbekend hoofddomein: {args.domein!r}. Gebruik --list voor de beschikbare namen.")

    te_laden = [args.domein] if args.domein else hoofddomeinen

    path_mapping = load_path_mapping(pad_mapping)
    disambiguation_map = load_disambiguation_map(pad_namen)

    attributen_map = {}
    if args.met_attributen:
        attributen_map = load_attributen(pad_attributen)
        total_attrs = sum(len(v) for v in attributen_map.values())
        print(f"Attributenbestand geladen: {len(attributen_map)} objecttypen, {total_attrs} attributen.\n")

    relaties_map = {}
    relaties_json = None          # nieuw (issue #1): relaties.json op EAID
    naam_van_eaid = {}
    if args.met_relaties:
        if os.path.exists(pad_relaties) and not args.zonder_ggm_metadata:
            with open(pad_relaties, "r", encoding="utf-8") as f:
                relaties_json = json.load(f)
            naam_van_eaid = {o["ea_id"]: resolve_term_name(o, disambiguation_map)
                             for o in objecttypen if o.get("ea_id")}
            st = relaties_json.get("statistiek", {})
            print(f"Relatiebestand geladen: {len(relaties_json['relaties'])} relaties "
                  f"{st.get('per_om_type', '')}, {len(relaties_json.get('niet_geladen', []))} niet te laden.\n")
        else:
            print(f"WAARSCHUWING: {pad_relaties} niet gevonden (of --zonder-ggm-metadata); het verouderde")
            print(f"             {pad_relaties_oud} wordt gebruikt: alleen een deel van de associaties,")
            print("             zonder relatietypen. Draai extract_ggm.py opnieuw voor relaties.json.\n")
            relaties_map = load_relaties(pad_relaties_oud)
            total_rel = sum(len(v) for v in relaties_map.values())
            print(f"Relatiebestand geladen: {len(relaties_map)} objecttypen, {total_rel} relatie-regels.\n")

    session = get_session()
    voortgang = Voortgang(hartslag=60)
    instrumenteer_sessie(session, voortgang)
    voortgang.fase("Voorbereiden (glossary, tags)")
    glossary = get_or_create_glossary(session)
    glossary_fqn = glossary["fullyQualifiedName"]
    glossary_id = glossary["id"]
    print(f"Glossary FQN: {glossary_fqn}")

    # Goedkeuringsworkflow (OpenMetadata 2.1, issue #23)
    workflow = workflow_status(session)
    reviewers = glossary_reviewers(session, GLOSSARY_NAME)
    print(f"Workflow {WORKFLOW_NAAM}: {workflow}. Reviewers op {GLOSSARY_NAME}: "
          f"{', '.join(reviewers) if reviewers else 'geen'}.")
    if workflow == "actief" and reviewers and not args.workflow_actief_toestaan:
        sys.exit(f"\nGESTOPT: de woordenlijst heeft reviewers en {WORKFLOW_NAAM} is actief. Elke term die deze\n"
                 f"lading bijwerkt, wordt dan een goedkeuringstaak (bij GGM 3.0.0 ruim 3.000). Laad in een\n"
                 f"servicewindow met de workflow opgeschort (Govern -> workflows -> Suspend), of gebruik\n"
                 f"--workflow-actief-toestaan als dat de bedoeling is.")
    if workflow == "actief" and args.verweesd == "deprecated" and args.alle:
        print(f"  LET OP: verweesde termen kunnen niet op Deprecated worden gezet zolang {WORKFLOW_NAAM}\n"
              f"  actief is; ze worden alleen gemeld. Zie de upgradeprocedure (servicewindow).")
    print()

    tag_fqns = ensure_hoofddomein_tags(session, hoofddomeinen)
    print(f"Classification '{CLASSIFICATION_NAME}' met {len(tag_fqns)} hoofddomein-tags klaar.\n")

    # Correctie-pass: hernoem/verwijder reeds geladen termen die een correctie nodig hebben
    voortgang.fase("Bestaande termen ophalen")
    # Eén keer alle termen ophalen (met alle velden); de correctie-pass en de
    # EAID-index gebruiken dezelfde lijst. Alleen als de correctie-pass iets
    # wijzigt, wordt opnieuw opgehaald.
    alle_termen = haal_alle_termen(session, glossary_id)
    terms_by_name = {t["name"]: t for t in alle_termen}
    voortgang.fase("Correctie-pass")
    print("Controleren op reeds geladen termen die hernoemd of verwijderd moeten worden...")
    n_renamed = 0
    n_deleted = 0

    for old_name, new_name in EXTRA_RENAMES.items():
        result = rename_top_level_term(session, glossary_id, terms_by_name, old_name, new_name)
        if result == "hernoemd":
            print(f"  Hernoemd (extra): '{old_name}' -> '{new_name}'")
            n_renamed += 1
        elif result and result.startswith("FOUT"):
            print(f"  FOUT bij hernoemen '{old_name}' -> '{new_name}': {result}")

    eaid_per_sleutel = {(o["naam"], tuple(o["pad"])): o.get("ea_id") for o in objecttypen}
    for (orig_name, pad), new_name in disambiguation_map.items():
        if orig_name == new_name:
            continue
        if (orig_name, pad) not in eaid_per_sleutel:
            continue  # regel voor een objecttype dat niet (meer) in deze release staat
        # Alleen hernoemen als de term bij dít GGM-element hoort. Draagt hij de
        # EAID van een ander element (bijv. 'Team' als er een tweede Team bijkomt),
        # dan regelt de EAID-match het hernoemen.
        ea_id = eaid_per_sleutel[(orig_name, pad)]
        term_eaid = ((terms_by_name.get(orig_name) or {}).get("extension") or {}).get("ggmEaId")
        if ea_id and term_eaid and term_eaid not in (ea_id, afgekapte_eaid(ea_id)):
            continue
        result = rename_top_level_term(session, glossary_id, terms_by_name, orig_name, new_name)
        if result == "hernoemd":
            print(f"  Hernoemd: '{orig_name}' -> '{new_name}'  [{' > '.join(pad)}]")
            n_renamed += 1
        elif result and result.startswith("FOUT"):
            print(f"  FOUT bij hernoemen '{orig_name}' -> '{new_name}': {result}")

    huidige_namen = {resolve_term_name(o, disambiguation_map) for o in objecttypen}
    for obsolete_name in OBSOLETE_TERMS:
        # Beveiliging: verwijder nooit een term die (nog) een GGM-objecttype is
        # of een GGM-EAID draagt; daar kunnen classificaties aan hangen.
        term = terms_by_name.get(obsolete_name)
        if obsolete_name in huidige_namen or (term and (term.get("extension") or {}).get("ggmEaId")):
            if term:
                print(f"  OVERGESLAGEN: '{obsolete_name}' staat in OBSOLETE_TERMS maar is een "
                      f"bestaand GGM-objecttype; niet verwijderd.")
            continue
        result = delete_term(session, terms_by_name, obsolete_name)
        if result == "verwijderd":
            print(f"  Verwijderd (overtollig): '{obsolete_name}'")
            n_deleted += 1
        elif result and result.startswith("FOUT"):
            print(f"  FOUT bij verwijderen '{obsolete_name}': {result}")

    if args.met_attributen:
        n_renamed += rename_old_style_attribute_terms(session, glossary_id, terms_by_name)

    print(f"{n_renamed} term(en) hernoemd, {n_deleted} term(en) verwijderd.\n")

    # GGM-herkomstmetadata (v1.1.0): custom properties + EAID-index
    index = None
    release = args.release or v
    beleid = OmschrijvingBeleid("overschrijven" if args.forceer_omschrijving else args.omschrijvingen,
                                args.pipeline_accounts.split(","))
    rapport = None
    heeft_eaid = any(o.get("ea_id") for o in objecttypen)
    if args.zonder_ggm_metadata:
        print("GGM-metadata overgeslagen (--zonder-ggm-metadata).\n")
    elif not heeft_eaid:
        print("WAARSCHUWING: ggm_objecttypen.json bevat geen ea_id (gegenereerd met extract_ggm.py < v1.1.0).")
        print("             Draai extract_ggm.py opnieuw; nu wordt op naam gematcht zoals in v1.0.0.\n")
    else:
        if not release:
            sys.exit("Geef --versie of --release op; die waarde wordt vastgelegd in ggmRelease.")
        voortgang.fase("Custom properties en EAID-index")
        nieuw = ensure_custom_properties(session)
        print(f"Custom properties op glossaryTerm: {', '.join(nieuw) + ' aangemaakt' if nieuw else 'aanwezig'}.")
        account = beleid.voeg_sessie_account_toe(session)
        print(f"Omschrijvingen: {beleid.modus}. Pipeline-accounts: {', '.join(sorted(beleid.accounts)) or '-'}"
              f"{'' if account else ' (account van deze sessie niet op te halen)'}.")
        if n_renamed or n_deleted:
            print("  Correctie-pass heeft termen gewijzigd; termen opnieuw ophalen voor de index.")
            alle_termen = haal_alle_termen(session, glossary_id)
        # Alle EAID's in de bron (ook attributen als die niet worden geladen),
        # om verweesde termen te herkennen en namen te mogen vrijmaken (#18).
        bron_eaids = {o["ea_id"] for o in objecttypen if o.get("ea_id")}
        attrs_bron = attributen_map or (load_attributen(pad_attributen) if os.path.exists(pad_attributen) else {})
        bron_eaids |= {a["ea_id"] for lijst in attrs_bron.values() for a in lijst if a.get("ea_id")}
        # Gewenste termnaam per EAID volgens de bron: nodig om een term die een
        # nieuw element in de weg zit vooraf te hernoemen (#22).
        gewenste_naam = {}
        for o in objecttypen:
            o_naam = resolve_term_name(o, disambiguation_map)
            if o.get("ea_id"):
                gewenste_naam[o["ea_id"]] = o_naam
            for a in attrs_bron.get((o["naam"], tuple(o["pad"])), []):
                if a.get("ea_id"):
                    gewenste_naam[a["ea_id"]] = f"{o_naam} {clean_attribute_name(a['naam'])}"
        index = TermIndex(alle_termen, bron_eaids=bron_eaids, gewenste_naam=gewenste_naam)
        # Soft-verwijderde termen houden hun naam bezet (#22/#23)
        verwijderd = haal_alle_termen(session, glossary_id, fields="parent,extension", toon_voortgang=False,
                                      include="deleted")
        index.voeg_verwijderd_toe(verwijderd)
        print(f"Index: {len(alle_termen)} bestaande termen, {len(index.op_eaid)} met ggmEaId"
              + (f", {len(verwijderd)} verwijderd (soft delete; namen blijven bezet)." if verwijderd else "."))
        if index.dubbele_eaid:
            print(f"  WAARSCHUWING: {len(index.dubbele_eaid)} EAID's komen op meer dan één term voor (zie runrapport).")
        print()
        verwacht = {o["ea_id"] for o in objecttypen if o.get("ea_id") and o["domein"] in te_laden}
        if args.met_attributen:
            verwacht |= {a["ea_id"] for o in objecttypen if o["domein"] in te_laden
                         for a in attributen_map.get((o["naam"], tuple(o["pad"])), []) if a.get("ea_id")}
        rapport = {
            "release": release,
            "gestart": datetime.now().isoformat(timespec="seconds"),
            "hernoemd_via_eaid": [], "eaid_hersteld": [], "inhoud_gewijzigd": [], "eaid_conflicten": [],
            "hernoemen_mislukt": [], "naam_vrijgemaakt": [], "verplaatst": [], "verplaatsen_mislukt": [],
            "fouten": [], "attributen_overgeslagen": [],
            "omschrijvingen": beleid.modus,
            "omschrijving_bijgewerkt": [], "omschrijving_lokaal_ggm_gewijzigd": [],
            "omschrijving_lokaal_behouden": [], "omschrijving_lokaal_overschreven": [],
            "_geziene_eaids": set(), "_verwachte_eaids": verwacht,
            "dubbele_eaid_in_openmetadata": [list(x) for x in index.dubbele_eaid],
        }

    # Cache van opgehaalde Domain-objecten per FQN (voorkomt herhaalde lookups)
    domain_cache = {}

    def lookup_domain(fqn):
        if fqn not in domain_cache:
            domain_cache[fqn] = domain_exists(session, fqn)
        return domain_cache[fqn]

    voortgang.fase("Laden objecttypen", totaal=sum(1 for o in objecttypen if o["domein"] in te_laden))
    for hoofddomein in te_laden:
        items = [o for o in objecttypen if o["domein"] == hoofddomein]
        print(f"=== Hoofddomein: {hoofddomein} ({len(items)} objecttypen) ===")
        tag_fqn = tag_fqns.get(hoofddomein)

        for obj in items:
            voortgang.stap(obj["naam"])
            subdomain_fqn = resolve_subdomain_fqn(obj["pad"], path_mapping)
            domain_fqn = DOMAIN_FQN_OVERRIDES.get(subdomain_fqn, subdomain_fqn) if subdomain_fqn else hoofddomein

            domain = lookup_domain(domain_fqn)
            if not domain:
                print(f"  WAARSCHUWING: Domain '{domain_fqn}' niet gevonden, term wordt zonder domain-koppeling aangemaakt.")

            obj_relaties = relaties_map.get((obj["naam"], tuple(obj["pad"])), []) if args.met_relaties else []
            rel_tekst = None
            if relaties_json is not None and obj.get("ea_id"):
                rel_tekst = relaties_tekst(obj["ea_id"], relaties_json["relaties"], naam_van_eaid)
            description = build_description(obj, obj_relaties, disambiguation_map, relations_text=rel_tekst)
            term_name = resolve_term_name(obj, disambiguation_map)

            # Relaties uit relaties.json worden na het laden van alle termen in een
            # aparte pass gelegd (beide uiteinden bestaan dan); alleen het verouderde
            # bestand gebruikt nog de koppeling per term hieronder.
            related_term_fqns = None
            if obj_relaties:
                related_term_fqns = []
                for r in obj_relaties:
                    target_name = resolve_term_name(r["object"], disambiguation_map)
                    related_term_fqns.append(f"{glossary_fqn}.{target_name}")

            fqn, status, term_id = get_or_create_term(
                session, glossary_fqn, term_name, description, domain, tag_fqn,
                beleid, related_term_fqns,
                ggm_item=obj, index=index, release=release, rapport=rapport,
            )
            print(f"  {voortgang.prefix()}[{status}] {fqn}  (domain: {domain_fqn})")
            attrs = attributen_map.get((obj["naam"], tuple(obj["pad"])), []) if args.met_attributen else []
            if status.startswith("FOUT"):
                # Niet stil overslaan (issue #18): fout en overgeslagen attributen in het runrapport
                if rapport is not None:
                    rapport["fouten"].append({"fqn": fqn, "ea_id": obj.get("ea_id"), "fout": status[:500]})
                    if attrs:
                        rapport["attributen_overgeslagen"].append(
                            {"objecttype": fqn, "ea_id": obj.get("ea_id"), "aantal": len(attrs)})
                if attrs:
                    print(f"    -> {len(attrs)} attributen overgeslagen (objecttype niet verwerkt)")
                continue
            if "FOUT" in status and rapport is not None:
                rapport["fouten"].append({"fqn": fqn, "ea_id": obj.get("ea_id"), "fout": status[:500]})

            if args.met_attributen:
                n_ok = 0
                n_err = 0
                for attr in attrs:
                    attr_desc = build_attribute_description(attr)
                    related_fqn = resolve_related_term_fqn(glossary_fqn, attr, disambiguation_map)
                    attr_fqn, attr_status = get_or_create_attribute_term(
                        session, glossary_fqn, fqn, term_name, attr["naam"], attr_desc, related_fqn, beleid,
                        ggm_item=attr, index=index, release=release, rapport=rapport, parent_id=term_id,
                        pakket=obj["pad"],
                    )
                    if "hernoemd via EAID" in attr_status or "INHOUD GEWIJZIGD" in attr_status:
                        print(f"    [{attr_status}] {attr_fqn}")
                    if "FOUT" in attr_status:
                        n_err += 1
                        print(f"    [{attr_status}] {attr_fqn}")
                        if rapport is not None:
                            rapport["fouten"].append({"fqn": attr_fqn, "ea_id": attr.get("ea_id"),
                                                      "fout": attr_status[:500]})
                    else:
                        n_ok += 1
                if attrs:
                    print(f"    -> {n_ok} attributen ok" + (f", {n_err} fouten" if n_err else ""))

        print()

    if relaties_json is not None:
        if rapport is None:
            print("WAARSCHUWING: relaties overgeslagen; daarvoor zijn EAID's (ggmEaId) nodig.")
        else:
            voortgang.fase("Relaties (getypeerd)")
            nieuw_props = ensure_relatie_properties(session)
            if nieuw_props:
                print(f"Custom properties aangemaakt: {', '.join(nieuw_props)}")
            alleen = None
            if args.domein:
                alleen = {o["ea_id"] for o in objecttypen if o["domein"] in te_laden and o.get("ea_id")}
            rapport["relaties"] = synchroniseer_relaties(
                session, glossary_id, relaties_json, release,
                ggm_leidend=args.ggm_leidend, alleen_eaids=alleen)
            print()

    if rapport is not None:
        rapport["verweesd"] = sorted(
            [{"ea_id": (t.get("extension") or {}).get("ggmEaId"), "fqn": t.get("fullyQualifiedName")}
             for t in verweesde_termen(index)], key=lambda x: x["fqn"] or "")
        rapport["verweesd_stand"] = args.verweesd
        if args.alle:
            voortgang.fase("Verweesde termen")
            print(f"Verweesde termen (--verweesd {args.verweesd}): "
                  f"{verwerk_verweesd(session, index, args.verweesd, workflow, rapport)}\n")
        elif rapport["verweesd"] and args.verweesd != "laten":
            print(f"Verweesde termen: {len(rapport['verweesd'])}; geen actie, want niet alle domeinen zijn geladen "
                  f"(--verweesd werkt alleen bij --alle).\n")
        voortgang.fase("Runrapport")
        rapport["omschrijving_historie_opgevraagd"] = beleid.historie_opgevraagd
        schrijf_runrapport(rapport, index, v, alle_domeinen=bool(args.alle))

    voortgang.samenvatting()
    print("Klaar.")


if __name__ == "__main__":
    main()