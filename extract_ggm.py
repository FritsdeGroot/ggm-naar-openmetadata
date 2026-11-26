#!/usr/bin/env python3
"""
Extraheert alle JSON-bronbestanden voor de GGM-naar-OpenMetadata-pipeline
direct uit de officiële GGM-repository van Gemeente Delft op GitHub.

Genereert:
    ggm_objecttypen.json          959 objecttypen met naam, definitie, pad, attributen
    ggm_attributen.json           4534 attributen met type, definitie, waardelijst en referenties
    relaties.json                 alle relaties (associatie, aggregatie/compositie,
                                  generalisatie) op EAID, met OpenMetadata-type
                                  (issue #1); bron voor ggmRelaties/ggmRelatiesData
    ggm_relaties_per_object.json  VEROUDERD: alleen associaties met twee ownedEnds
                                  (ca. 39%), op naam; blijft tot de loader over is
    ggm_domeinen_skos.jsonld      SKOS-domeinstructuur (vereist ook mkdocs.yml)
    ggm_modellen.json             EA-packages (modellen) met hun documentatie
    ggm_extractie_rapport.json    verantwoording: uitgesloten classes, duplicaten,
                                  definitiebronnen en tagged-value-conflicten

Sinds v1.1.0 krijgt elk objecttype en attribuut zijn Enterprise Architect-GUID
(`ea_id`, bijv. EAID_F110608E_...) mee. Die blijft gelijk bij hernoemen en is
daarmee de matchsleutel bij het herladen in OpenMetadata.

Vereisten:
    pip install requests --break-system-packages

Gebruik:
    # Standaard (laatste bekende stabiele versie)
    python3 extract_ggm.py

    # Specifieke versie-tag uit de GGM-repo
    python3 extract_ggm.py --versie v2.5.1

    # Specifieke branch
    python3 extract_ggm.py --branch master

    # Uitvoermap opgeven
    python3 extract_ggm.py --uitvoer ./data

    # Alleen XMI downloaden, niet opnieuw genereren
    python3 extract_ggm.py --alleen-downloaden

Vanaf GGM 3.0.0 is de .qea de bron (extract_ggm_qea.py). Het GGM-team werkt
sindsdien in de .qea en de XMI kan achterlopen. Voor een versie vanaf 3.0.0
stopt dit script daarom vóór het downloaden, tenzij --xmi-toestaan of een
lokaal bestand (--xmi) is opgegeven.
"""

import sys
import os
import json
import html
import re
import argparse
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from ggm_xmi_metadata import (
    verzamel_ea_metadata, splits_synoniemen, gemma_info,
    objecttype_hash, attribuut_hash, TagVerzameling, tagwaarde,
)

try:
    import requests
except ImportError:
    sys.exit("Installeer requests: pip install requests --break-system-packages")

try:
    import yaml
except ImportError:
    sys.exit("Installeer pyyaml: pip install pyyaml --break-system-packages")


# ==============================================================================
# GGM-repository configuratie
# ==============================================================================

GGM_REPO_OWNER = "Gemeente-Delft"
GGM_REPO_NAME = "Gemeentelijk-Gegevensmodel"
GGM_DEFAULT_VERSIE = "master"

def xmi_paden_voor_versie(versie):
    """Geeft de te proberen XMI-paden voor een specifieke versie/branch.
    Het GGM slaat XMI-bestanden op in een versie-submap, bijv. v2.5.1/."""
    return [
        f"{versie}/Gemeentelijk Gegevensmodel XMI2.1.xml",   # meest voorkomend
        f"{versie}/Gemeentelijk_Gegevensmodel.xml",           # alternatieve naam
        "Gemeentelijk Gegevensmodel XMI2.1.xml",              # root (oudere versies)
        "model/Gemeentelijk Gegevensmodel XMI2.1.xml",        # model-submap
    ]

GGM_MKDOCS_PAD = "mkdocs.yml"

# Vanaf deze GGM-versie is de .qea de bron. Het GGM-team leest zijn pijplijn
# sinds oktober 2026 uit de .qea; de XMI is daar "alleen nog een download" en
# loopt mogelijk achter (de XMI in v3.0.0/ was op 22-11-2026 nog van 21-01-2026).
QEA_BRON_VANAF = (3, 0, 0)


def versie_uit_ref(ref):
    """(major, minor, patch) uit een versie-tag of branchnaam, bijv. 'v3.0.0' of
    'Voorbereidingen-Release-v3.0.0'; None als er geen versienummer in staat
    (bijv. 'master')."""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", ref or "")
    return tuple(int(x) for x in m.groups()) if m else None


# ==============================================================================
# Databereiniging (namen van objecttypen en attributen)
# ==============================================================================

REVERSE_CLEAN = {
    "Gezinsmigrant en Overige migrant\n": "Gezinsmigrant en Overige migrant",
    "Periodiek dienst Bijz. bijstand": "Periodiek dienst Bijzondere bijstand",
    "Rijbewijs /Certificaat": "Rijbewijs of Certificaat",
    "Deelplan/Veld": "Deelplan of Veld",
    "Fase/Oplevering": "Fase of Oplevering",
    "Domein/Taakveld": "Domein of Taakveld",
    "OntbindingHuwelijk/geregistreerdPartnerschap": "OntbindingHuwelijk of geregistreerdPartnerschap",
}

# Objecttypen die beginnen met een diagram-prefex (EA-ruis)
DIAGRAM_PREFIX_PATTERN = re.compile(r"^Diagram", re.IGNORECASE)


def clean_naam(naam):
    """Opschonen van objecttype/attribuutnamen uit de XMI."""
    if not naam:
        return None
    naam = naam.strip()
    # Verwijder EA-package-prefix (::)
    if "::" in naam:
        naam = naam.split("::")[-1].strip()
    # REVERSE_CLEAN-sleutels bevatten vaak '/' of '.', dus opzoeken vóór de
    # vervanging hieronder (tot en met v1.0.0 gebeurde dit alleen erna, waardoor
    # bijv. 'Periodiek dienst Bijz. bijstand' nooit werd omgezet).
    if naam in REVERSE_CLEAN:
        return REVERSE_CLEAN[naam]
    # Vervang / en . in namen
    naam = naam.replace("/", " of ").replace(".", "")
    naam = " ".join(naam.split())
    return REVERSE_CLEAN.get(naam, naam) or None


def clean_definitie(text):
    """Opschonen van HTML-opmaak in attribuut/objecttype-definities."""
    if not text:
        return None
    t = html.unescape(text)
    t = re.sub(r"</?(ul|ol)[^>]*>", "", t, flags=re.IGNORECASE)
    t = re.sub(r"<li[^>]*>\s*", "\n- ", t, flags=re.IGNORECASE)
    t = re.sub(r"\s*</li>", "\n", t, flags=re.IGNORECASE)
    t = re.sub(r"</?(font|b|i|u)[^>]*>", "", t, flags=re.IGNORECASE)
    t = re.sub(r"<[^>]+>", "", t)
    t = t.replace("\t", "")
    lines = [ln.rstrip() for ln in t.split("\n")]
    out = []
    prev_empty = False
    for ln in lines:
        if ln == "":
            if prev_empty:
                continue
            prev_empty = True
        else:
            prev_empty = False
        out.append(ln)
    return "\n".join(out).strip() or None


def normalize_mult(m):
    """Normaliseer EA-multipliciteit (0..-1 → 0..*  etc.)."""
    if not m:
        return None
    parts = m.strip().split("..")
    if len(parts) != 2:
        return None
    lo, hi = parts
    try:
        lo_i, hi_i = int(lo), int(hi)
    except ValueError:
        return None
    if lo_i < 0 or (hi_i < 0 and hi_i != -1):
        return None
    if lo_i == 0 and hi_i == 0:
        return None
    hi_str = "*" if hi_i == -1 else str(hi_i)
    return f"{lo_i}..{hi_str}"


def slugify(text):
    import re
    text = text.strip().lower()
    for old, new in {"ë":"e","é":"e","è":"e","ï":"i","ü":"u","ç":"c","&":"en"}.items():
        text = text.replace(old, new)
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return re.sub(r"-+", "-", text).strip("-")


def build_skos(mkdocs_path):
    """Genereer SKOS-conceptenschema uit de mkdocs.yml-navigatiestructuur."""
    GGM_BASE = "https://www.gemeentelijkgegevensmodel.nl/"
    SCHEME_URI = GGM_BASE + "id/conceptscheme/ggm-domeinen"

    with open(mkdocs_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    def find_domeinen(nav):
        for item in nav:
            if isinstance(item, dict):
                for key, value in item.items():
                    if key.strip().lower() == "beschrijving domeinen":
                        return value
        raise ValueError("Sectie 'Beschrijving Domeinen' niet gevonden in mkdocs.yml nav.")

    def walk(nav_items, parent_id, parent_uri, concepts, top_concepts, level=1):
        for item in nav_items:
            if isinstance(item, str):
                continue
            for label, value in item.items():
                if label.strip().lower() == "inleiding":
                    continue
                slug = slugify(label)
                cid = f"{parent_id}--{slug}" if parent_id else slug
                curi = f"{GGM_BASE}id/concept/{cid}"
                concept = {"@id": curi, "@type": "skos:Concept",
                           "skos:inScheme": {"@id": SCHEME_URI},
                           "skos:prefLabel": {"@value": label, "@language": "nl"},
                           "ggm:niveau": level}
                if parent_uri is None:
                    concept["skos:topConceptOf"] = {"@id": SCHEME_URI}
                    top_concepts.append({"@id": curi})
                else:
                    concept["skos:broader"] = {"@id": parent_uri}
                concepts.append(concept)
                if isinstance(value, list) and any(isinstance(v, dict) for v in value):
                    walk(value, cid, curi, concepts, top_concepts, level + 1)

    concepts, top_concepts = [], []
    walk(find_domeinen(data["nav"]), None, None, concepts, top_concepts)
    return {
        "@context": {"skos": "http://www.w3.org/2004/02/skos/core#",
                     "dct": "http://purl.org/dc/terms/",
                     "ggm": "https://www.gemeentelijkgegevensmodel.nl/id/def/"},
        "@graph": [{"@id": SCHEME_URI, "@type": "skos:ConceptScheme",
                    "skos:hasTopConcept": top_concepts}] + concepts,
    }


# ==============================================================================
# Downloaden uit GitHub
# ==============================================================================

def github_raw_url(owner, repo, ref, path):
    encoded = path.replace(" ", "%20")
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{encoded}"


def download_bestand(url, doel, label=""):
    print(f"  Downloaden {label or doel} ...")
    r = requests.get(url, timeout=120)
    if r.status_code == 404:
        return False
    r.raise_for_status()
    Path(doel).write_bytes(r.content)
    size_kb = len(r.content) // 1024
    print(f"    → {doel} ({size_kb} KB)")
    return True


def download_xmi(ref, uitvoer):
    xmi_pad = uitvoer / "ggm_xmi.xml"
    for pad in xmi_paden_voor_versie(ref):
        url = github_raw_url(GGM_REPO_OWNER, GGM_REPO_NAME, ref, pad)
        if download_bestand(url, xmi_pad, f"GGM XMI-export ({pad})"):
            return xmi_pad
    sys.exit(
        "XMI-bestand niet gevonden in de repository. Controleer de --versie/--branch "
        "of gebruik --xmi om een lokaal bestand op te geven."
    )


def download_mkdocs(ref, uitvoer):
    mkdocs_pad = uitvoer / "ggm_mkdocs.yml"
    url = github_raw_url(GGM_REPO_OWNER, GGM_REPO_NAME, ref, GGM_MKDOCS_PAD)
    if not download_bestand(url, mkdocs_pad, "mkdocs.yml (domeinnavigatie)"):
        print("  WAARSCHUWING: mkdocs.yml niet gevonden — ggm_domeinen_skos.jsonld wordt niet gegenereerd.")
        return None
    return mkdocs_pad


# ==============================================================================
# XMI-extractie helpers
# ==============================================================================

def get_id(elem):
    for k, v in elem.attrib.items():
        if k.endswith("}id") or k == "id":
            return v
    return None


def get_type(elem):
    for k, v in elem.attrib.items():
        if k.endswith("}type") or k == "type":
            return v
    return None


def parse_xmi(xmi_pad):
    """Parse de volledige XMI en retourneer de root."""
    print(f"  Parsen {xmi_pad} ...")
    return ET.parse(xmi_pad).getroot()


# ==============================================================================
# Stap 1: Objecttypen extraheren
# ==============================================================================

def extraheer_objecttypen(root, meta, rapport):
    """
    Extraheer alle uml:Class-elementen (objecttypen) uit de XMI, met:
      - ea_id        EA-GUID (stabiel bij hernoemen)
      - definitie    uit de EA-documentatie van het element; valt terug op de
                     tagged value 'GEMMA definitie' als die ontbreekt
      - toelichting, synoniemen, gemma (url/naam/type/guid), ea (auteur, ...)
      - attributenlijst (naam + type)
    Filtert ruis (Diagram-packages, null-namen, etc.) en legt uitgesloten
    classes vast in het extractierapport.
    """
    elementen = meta["elementen"]
    objecttypen = []
    uitgesloten = rapport.setdefault("uitgesloten_classes", [])
    definitiebron = Counter()

    def walk(elem, pad):
        tag = elem.tag.split("}")[-1]
        if tag != "packagedElement":
            for child in elem:
                walk(child, pad)
            return
        etype = get_type(elem)
        naam = elem.get("name")
        cls_id = get_id(elem)
        if etype == "uml:Package":
            new_pad = pad + [naam] if naam else pad
            for child in elem:
                walk(child, new_pad)
        elif etype == "uml:Class":
            # Filter ruis
            if not naam:
                uitgesloten.append({"ea_id": cls_id, "naam": naam, "reden": "geen naam"})
                return
            if any(DIAGRAM_PREFIX_PATTERN.match(seg) for seg in pad):
                uitgesloten.append({"ea_id": cls_id, "naam": naam, "pad": pad,
                                    "reden": "in Diagram-package"})
                return
            cleaned = clean_naam(naam)
            if not cleaned:
                uitgesloten.append({"ea_id": cls_id, "naam": naam, "reden": "naam leeg na opschonen"})
                return
            info = elementen.get(cls_id, {})
            tv = info.get("tags", {})
            # Attributen (naam + type uit ownedAttribute)
            attrs = []
            for oa in elem.findall("ownedAttribute"):
                a_naam = clean_naam(oa.get("name"))
                if not a_naam:
                    continue
                # type uit directe ownedAttribute (override van <properties type=...>)
                a_type = None
                t_elem = oa.find("type")
                if t_elem is not None:
                    a_type = t_elem.get("href", "").split("#")[-1] or None
                attrs.append({"naam": a_naam, "type": a_type})
            # Bepaal hoofddomein (eerste segment na 'Delfts Gemeentelijk Gegevensmodel')
            norm_pad = [p for p in pad if p != "Delfts Gemeentelijk Gegevensmodel"]
            domein = norm_pad[0] if norm_pad else "Onbekend"
            # Verwijder domein-nummer-prefix (bijv. "1 Bestuur" → "Bestuur" voor weergave)
            domein_display = re.sub(r"^\d+\s+", "", domein)

            # Definitie: EA-documentatie is leidend (dit is ook wat
            # gemeentelijkgegevensmodel.nl als 'Definitie' toont). Tot en met
            # v1.0.0 werd alleen 'GEMMA definitie' gelezen, waardoor ruim de
            # helft van de objecttypen zonder definitie bleef.
            definitie = clean_definitie(info.get("documentatie"))
            if definitie:
                definitiebron["EA-documentatie"] += 1
            else:
                definitie = clean_definitie(tv.get("gemma definitie"))
                definitiebron["GEMMA definitie (terugval)" if definitie else "geen"] += 1

            synoniemen = splits_synoniemen(tv.get("synoniemen"))
            for s_ in splits_synoniemen(tv.get("gemma synoniemen")):
                if s_ not in synoniemen:
                    synoniemen.append(s_)

            obj = {
                "ea_id": cls_id,
                "naam": cleaned,
                "stereotype": info.get("stereotype"),
                "definitie": definitie,
                "toelichting": clean_definitie(tv.get("toelichting")),
                "synoniemen": synoniemen,
                "gemma": gemma_info(tv),
                "ea": {k: info.get(k) for k in ("auteur", "ea_versie", "aangemaakt", "gewijzigd")},
                "pad": norm_pad,
                "attributen": attrs,
                "domein": domein_display,
            }
            objecttypen.append(obj)

    walk(root, [])
    rapport["definitiebron_objecttypen"] = dict(definitiebron)
    return objecttypen


def deduplicate_objecttypen(objecttypen, rapport=None):
    """
    Verwijder echte duplicaten (zelfde naam+pad) en geef een waarschuwing
    bij naamcollisies (zelfde naam, ander pad).
    """
    seen = {}
    result = []
    for o in objecttypen:
        key = (o["naam"], tuple(o["pad"]))
        if key in seen:
            if rapport is not None:
                rapport.setdefault("duplicaten_naam_pad", []).append({
                    "naam": o["naam"], "pad": o["pad"],
                    "behouden_ea_id": seen[key], "vervallen_ea_id": o.get("ea_id"),
                })
            continue
        seen[key] = o.get("ea_id") or True
        result.append(o)

    naam_cnt = Counter(o["naam"].lower() for o in result)
    collisies = [naam for naam, cnt in naam_cnt.items() if cnt > 1]
    if collisies:
        print(f"  WAARSCHUWING: {len(collisies)} naamcollisies gevonden (zelfde naam, ander domein/pad).")
        print("  Voeg een disambiguatie-suffix toe in ggm_naam_disambiguatie.json voor:")
        for naam in collisies[:10]:
            items = [o for o in result if o["naam"].lower() == naam]
            print(f"    '{items[0]['naam']}' ({len(items)}x): " +
                  " | ".join(" > ".join(o["pad"]) for o in items))
        if len(collisies) > 10:
            print(f"    ... en {len(collisies) - 10} meer.")

    return result


# ==============================================================================
# Stap 2: Attributen extraheren (met definitie, waardelijst, objecttype-referentie)
# ==============================================================================

def extraheer_attributen(root, objecttypen, meta=None):
    """
    Extraheer per objecttype de attributen met definitie (uit <documentation value=...>),
    type (uit <properties type=...>), waardelijst (als type een Enumeration is)
    en objecttype-referentie (als type een bestaand objecttype is).
    """
    # Stap A: attr_id → (doc_value, type_value) uit <attribute> blokken
    attr_doc = {}
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "attribute":
            attr_id = None
            for k, v in elem.attrib.items():
                if k.endswith("idref"):
                    attr_id = v
            doc = elem.find("documentation")
            doc_val = doc.get("value") if doc is not None else None
            props = elem.find("properties")
            type_val = props.get("type") if props is not None else None
            if attr_id:
                attr_doc[attr_id] = (doc_val, type_val)

    # Stap B: alle Enumerations → naam (lower) → literals
    enums = {}
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "packagedElement" and get_type(elem) == "uml:Enumeration":
            naam = elem.get("name")
            if naam:
                literals = [c.get("name") for c in elem
                            if c.tag.split("}")[-1] == "ownedLiteral" and c.get("name")]
                enums[naam.lower()] = literals

    # Stap C: objecttype-namen (voor referentie-matching)
    obj_by_lower = defaultdict(list)
    for o in objecttypen:
        obj_by_lower[o["naam"].lower()].append(o)

    # Stap D: per class, attributen koppelen aan attr_doc via ownedAttribute-id
    # Bouw class-id → objecttype-index mapping
    pad_naam_naar_idx = {}
    for i, o in enumerate(objecttypen):
        pad_naam_naar_idx[(o["naam"], tuple(o["pad"]))] = i

    # Walk om per class de ownedAttribute-ids te vinden
    class_attrs_raw = {}  # (naam, norm_pad) → lijst van (attr_naam, attr_id)

    def walk_attrs(elem, pad):
        tag = elem.tag.split("}")[-1]
        if tag != "packagedElement":
            for child in elem:
                walk_attrs(child, pad)
            return
        etype = get_type(elem)
        naam = elem.get("name")
        if etype == "uml:Package":
            new_pad = pad + [naam] if naam else pad
            for child in elem:
                walk_attrs(child, new_pad)
        elif etype == "uml:Class":
            if not naam:
                return
            cleaned = clean_naam(naam)
            if not cleaned:
                return
            norm_pad = tuple(p for p in pad if p != "Delfts Gemeentelijk Gegevensmodel")
            attrs_raw = []
            seen_in_class = set()
            for oa in elem.findall("ownedAttribute"):
                oa_id = get_id(oa)
                a_naam = oa.get("name")
                if not a_naam:
                    continue
                # Dedupliceer association-ends (geen type/doc)
                info = attr_doc.get(oa_id, (None, None))
                dupe_key = a_naam.lower()
                if info == (None, None) and dupe_key in seen_in_class:
                    continue
                seen_in_class.add(dupe_key)
                attrs_raw.append((a_naam, oa_id))
            class_attrs_raw[(cleaned, norm_pad)] = attrs_raw

    walk_attrs(root, [])

    # Stap E: bouw de finale attributen-dataset
    result = []
    for o in objecttypen:
        key = (o["naam"], tuple(o["pad"]))
        attrs_raw = class_attrs_raw.get(key, [])
        attrs = []
        for a_naam, oa_id in attrs_raw:
            cleaned_naam = clean_naam(a_naam)
            if not cleaned_naam:
                continue
            doc_val, type_val = attr_doc.get(oa_id, (None, None))
            definitie = clean_definitie(doc_val)
            waardelijst = None
            verwijst_naar = None
            if type_val:
                if type_val.lower() in enums and enums[type_val.lower()]:
                    waardelijst = enums[type_val.lower()]
                candidates = obj_by_lower.get(type_val.lower(), [])
                if len(candidates) == 1:
                    verwijst_naar = {"naam": candidates[0]["naam"], "pad": candidates[0]["pad"]}
            attr = {"ea_id": oa_id or None, "naam": cleaned_naam, "type": type_val, "definitie": definitie}
            atv = ((meta or {}).get("attributen", {}).get(oa_id) or {}).get("tags", {})
            toelichting = clean_definitie(atv.get("toelichting"))
            if toelichting:
                attr["toelichting"] = toelichting
            synoniemen = splits_synoniemen(atv.get("synoniemen"))
            if synoniemen:
                attr["synoniemen"] = synoniemen
            if waardelijst:
                attr["waardelijst"] = waardelijst
            if verwijst_naar:
                attr["verwijst_naar_objecttype"] = verwijst_naar
            attr["inhoud_hash"] = attribuut_hash(attr)
            attrs.append(attr)
        result.append({"ea_id": o.get("ea_id"), "naam": o["naam"], "pad": o["pad"], "attributen": attrs})

    total = sum(len(r["attributen"]) for r in result)
    with_def = sum(1 for r in result for a in r["attributen"] if a.get("definitie"))
    with_wl = sum(1 for r in result for a in r["attributen"] if a.get("waardelijst"))
    with_ref = sum(1 for r in result for a in r["attributen"] if a.get("verwijst_naar_objecttype"))
    print(f"    {total} attributen ({with_def} met definitie, {with_wl} met waardelijst, "
          f"{with_ref} met objecttype-referentie)")
    return result


# ==============================================================================
# Stap 3: Relaties extraheren (uml:Association)
# ==============================================================================

def extraheer_relaties(root, objecttypen):
    """
    Extraheer uml:Association-elementen en koppel ze aan bekende objecttypen.
    Retourneert een per-objecttype gegroepeerde lijst van relaties.
    """
    # class-id → (naam, norm_pad)
    class_info = {}

    def walk_classes(elem, pad):
        tag = elem.tag.split("}")[-1]
        if tag != "packagedElement":
            for child in elem:
                walk_classes(child, pad)
            return
        etype = get_type(elem)
        naam = elem.get("name")
        if etype == "uml:Package":
            new_pad = pad + [naam] if naam else pad
            for child in elem:
                walk_classes(child, new_pad)
        elif etype == "uml:Class":
            cls_id = get_id(elem)
            if cls_id and naam:
                cleaned = clean_naam(naam)
                if cleaned:
                    norm_pad = tuple(p for p in pad if p != "Delfts Gemeentelijk Gegevensmodel")
                    class_info[cls_id] = (cleaned, norm_pad)

    walk_classes(root, [])

    # Bouw lookup (naam, pad) → objecttype
    obj_keys = {(o["naam"], tuple(o["pad"])) for o in objecttypen}

    associations = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag != "packagedElement" or get_type(elem) != "uml:Association":
            continue
        naam = elem.get("name")
        ends = []
        for oe in elem.findall("ownedEnd"):
            t = oe.find("type")
            tid = None
            if t is not None:
                for k, v in t.attrib.items():
                    if k.endswith("idref"):
                        tid = v
            lower = oe.find("lowerValue")
            upper = oe.find("upperValue")
            mult = None
            if lower is not None and upper is not None:
                mult = normalize_mult(f"{lower.get('value')}..{upper.get('value')}")
            ends.append({"class_id": tid, "mult": mult})
        if len(ends) != 2:
            continue
        a_info = class_info.get(ends[0]["class_id"])
        b_info = class_info.get(ends[1]["class_id"])
        if not a_info or not b_info:
            continue
        if a_info not in obj_keys or b_info not in obj_keys:
            continue
        associations.append({
            "naam": naam,
            "a": {"naam": a_info[0], "pad": list(a_info[1]), "mult": ends[0]["mult"]},
            "b": {"naam": b_info[0], "pad": list(b_info[1]), "mult": ends[1]["mult"]},
        })

    # Groepeer per objecttype (beide perspectieven)
    per_object = defaultdict(list)
    for assoc in associations:
        a_key = (assoc["a"]["naam"], tuple(assoc["a"]["pad"]))
        b_key = (assoc["b"]["naam"], tuple(assoc["b"]["pad"]))
        per_object[a_key].append({
            "naam": assoc["naam"],
            "mult": assoc["b"]["mult"],
            "object": {"naam": assoc["b"]["naam"], "pad": assoc["b"]["pad"]},
        })
        if a_key != b_key:
            per_object[b_key].append({
                "naam": assoc["naam"],
                "mult": assoc["a"]["mult"],
                "object": {"naam": assoc["a"]["naam"], "pad": assoc["a"]["pad"]},
            })
        else:
            per_object[a_key].append({
                "naam": assoc["naam"],
                "mult": assoc["a"]["mult"],
                "object": {"naam": assoc["a"]["naam"], "pad": assoc["a"]["pad"]},
            })

    out = [{"naam": naam, "pad": list(pad), "relaties": rel}
           for (naam, pad), rel in per_object.items()]
    total_rel = sum(len(r["relaties"]) for r in out)
    print(f"    {len(associations)} relaties, {len(out)} objecttypen betrokken, "
          f"{total_rel} relatie-regels totaal")
    return out


# ==============================================================================
# Stap 3b: Alle relaties op EAID (issue #1, getypeerde relaties)
# ==============================================================================
#
# Waarom een tweede extractie: extraheer_relaties() leest uml:Association met
# twee <ownedEnd>-elementen. In de EA-export staan navigeerbare uiteinden echter
# als ownedAttribute in de class, waardoor ca. 60% van de associaties wegvalt;
# generalisaties worden helemaal niet gelezen. Deze functie leest de
# connectorsectie van de EA-extensie, waar elke relatie compleet staat:
# soort, naam, stereotype, richting, rollen, multipliciteit en aggregatievorm.

# EA-type -> in scope voor de glossary
RELATIE_SOORTEN = {"Association", "Aggregation", "Generalization"}


def _attr_eindigend_op(elem, suffix):
    for k, v in elem.attrib.items():
        if k.endswith(suffix):
            return v
    return None


def _mult_ea(m):
    """Multipliciteit zoals in het GGM; alleen opschonen (-1 -> *)."""
    if not m or not m.strip():
        return None
    return m.strip().replace("-1", "*")


def _tekst_of_none(v):
    v = (v or "").strip()
    return v if v and v.lower() != "nan" else None


def extraheer_relaties_eaid(root, objecttypen, rapport):
    """
    Lees alle connectors uit de EA-extensie en vertaal ze naar regels voor
    OpenMetadata volgens het mappingbesluit van issue #1:

      Generalization                 -> broader   (van subtype naar supertype)
      Aggregation met vorm           -> partOf    (van deel naar geheel; het geheel
                                                   is het uiteinde met composite/shared)
      Aggregation zonder vorm        -> relatedTo (van EA-bron naar EA-doel)
      Association                    -> relatedTo (van EA-bron naar EA-doel)

    Alleen relaties waarvan beide uiteinden een geladen objecttype zijn (op
    ea_id) worden opgenomen; de rest komt met reden in 'niet_geladen'.
    De GGM-gegevens (naam, rollen, multipliciteit, richting) worden niet
    aangevuld of verbeterd: wat het GGM niet geeft, blijft leeg.
    """
    ext = next((e for e in root if e.tag.split("}")[-1] == "Extension"), None)
    if ext is None or ext.find("connectors") is None:
        print("    WAARSCHUWING: geen EA-connectorsectie gevonden; relaties.json blijft leeg.")
        return {"relaties": [], "niet_geladen": [], "statistiek": {}}

    # Elementtype/stereotype uit de extensie, voor de reden van niet laden
    el_info = {}
    elementen = ext.find("elements")
    for e in (elementen if elementen is not None else []):
        props = e.find("properties")
        el_info[_attr_eindigend_op(e, "idref")] = (
            _attr_eindigend_op(e, "type"), props.get("stereotype") if props is not None else None)

    geladen = {o["ea_id"]: o for o in objecttypen if o.get("ea_id")}

    def eindpunt(node):
        eid = _attr_eindigend_op(node, "idref")
        model, role, typ = node.find("model"), node.find("role"), node.find("type")
        return {
            "ea_id": eid,
            "naam": geladen[eid]["naam"] if eid in geladen else
                    ((model.get("name") or "").strip() if model is not None else None),
            "rol": _tekst_of_none(role.get("name")) if role is not None else None,
            "mult": _mult_ea(typ.get("multiplicity")) if typ is not None else None,
            "aggregatie": (typ.get("aggregation") if typ is not None else None) or "none",
        }

    relaties, niet_geladen = [], []
    for c in ext.find("connectors"):
        props = c.find("properties")
        ea_type = props.get("ea_type") if props is not None else None
        if ea_type not in RELATIE_SOORTEN:
            continue
        bron, doel = eindpunt(c.find("source")), eindpunt(c.find("target"))
        tv = TagVerzameling()
        for t in c.findall("tags/tag"):
            tv.voeg_toe("c", t.get("name"), tagwaarde(t))
        tags = tv.oplossen()[0].get("c", {})
        basis = {
            "ea_id": _attr_eindigend_op(c, "idref"),
            "ea_type": ea_type,
            "naam": _tekst_of_none(c.get("name")),
            "stereotype": props.get("stereotype"),
            "richting": props.get("direction"),
        }

        ontbrekend = [ep for ep in (bron, doel) if ep["ea_id"] not in geladen]
        if ontbrekend:
            redenen = []
            for ep in ontbrekend:
                etype, stereo = el_info.get(ep["ea_id"], (None, None))
                if etype != "uml:Class":
                    redenen.append(f"uiteinde is {etype or 'onbekend element'}"
                                   + (f" ({stereo})" if stereo else ""))
                else:
                    redenen.append("uiteinde is geen geladen objecttype (uitgesloten of duplicaat)")
            niet_geladen.append({**basis, "reden": "; ".join(sorted(set(redenen))),
                                 "bron": {"ea_id": bron["ea_id"], "naam": bron["naam"]},
                                 "doel": {"ea_id": doel["ea_id"], "naam": doel["naam"]}})
            continue

        # Mapping naar OpenMetadata (zie issue #1, stap 3)
        if ea_type == "Generalization":
            soort, om_type, van, naar = "generalisatie", "broader", bron, doel
        elif ea_type == "Aggregation":
            heel_bron = bron["aggregatie"] in ("composite", "shared")
            heel_doel = doel["aggregatie"] in ("composite", "shared")
            if heel_bron or heel_doel:
                geheel = bron if heel_bron else doel
                deel = doel if heel_bron else bron
                soort = "compositie" if geheel["aggregatie"] == "composite" else "aggregatie"
                om_type, van, naar = "partOf", deel, geheel
            else:
                soort, om_type, van, naar = "aggregatie (vorm onbepaald)", "relatedTo", bron, doel
        else:
            soort, om_type, van, naar = "associatie", "relatedTo", bron, doel

        relaties.append({
            **basis,
            "soort": soort,
            "om_type": om_type,
            "van": {k: van[k] for k in ("ea_id", "naam", "rol", "mult")},
            "naar": {k: naar[k] for k in ("ea_id", "naam", "rol", "mult")},
            "toelichting": tags.get("toelichting"),
            "gemma_guid": tags.get("gemma guid"),
            "tags": tags,
        })

    # Statistiek; lijnen in OpenMetadata: één per (paar termen, type)
    lijnen = Counter((frozenset((r["van"]["ea_id"], r["naar"]["ea_id"])), r["om_type"]) for r in relaties)
    statistiek = {
        "relaties": len(relaties),
        "per_om_type": dict(Counter(r["om_type"] for r in relaties)),
        "per_soort": dict(Counter(r["soort"] for r in relaties)),
        "lijnen_in_openmetadata": len(lijnen),
        "samenvallend": sum(n - 1 for n in lijnen.values() if n > 1),
        "zelfrelaties": sum(1 for r in relaties if r["van"]["ea_id"] == r["naar"]["ea_id"]),
        "zonder_naam": sum(1 for r in relaties if r["ea_type"] != "Generalization" and not r["naam"]),
        "niet_geladen": len(niet_geladen),
        "niet_geladen_per_reden": dict(Counter(n["reden"] for n in niet_geladen)),
    }
    rapport["relaties"] = statistiek
    print(f"    {statistiek['relaties']} relaties {statistiek['per_om_type']}, "
          f"{statistiek['lijnen_in_openmetadata']} lijnen in OpenMetadata "
          f"({statistiek['samenvallend']} samenvallend), {len(niet_geladen)} niet geladen")
    return {"relaties": relaties, "niet_geladen": niet_geladen, "statistiek": statistiek}


# ==============================================================================
# Stap 4: Modellen (EA-packages) met documentatie
# ==============================================================================

def extraheer_modellen(root, meta):
    """Lijst van alle EA-packages met pad en documentatie. De documentatie van
    'Model ...'-packages is de korte domeindefinitie die gemeentelijkgegevensmodel.nl
    onder 'Definitie Domeinen' toont; bruikbaar als bron voor Domain-beschrijvingen."""
    modellen = []

    def walk(elem, pad):
        if elem.tag.split("}")[-1] != "packagedElement":
            for child in elem:
                walk(child, pad)
            return
        if get_type(elem) != "uml:Package":
            return
        naam = elem.get("name")
        pid = get_id(elem)
        new_pad = pad + [naam] if naam else pad
        if naam and naam != "Delfts Gemeentelijk Gegevensmodel" and not DIAGRAM_PREFIX_PATTERN.match(naam):
            # EA gebruikt EAPK_... in het model en EAID_... (zelfde GUID) in de extensie
            info = meta["elementen"].get(pid) or meta["elementen"].get(pid.replace("EAPK_", "EAID_", 1)) or {}
            modellen.append({
                "ea_id": pid,
                "naam": naam,
                "pad": [p for p in new_pad if p != "Delfts Gemeentelijk Gegevensmodel"],
                "documentatie": clean_definitie(info.get("documentatie")),
            })
        for child in elem:
            walk(child, new_pad)

    walk(root, [])
    return modellen


# ==============================================================================
# Hoofdprogramma
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Extraheert JSON-bronbestanden voor de GGM-naar-OpenMetadata-pipeline "
                    "direct uit de GGM-repository op GitHub."
    )
    parser.add_argument("--versie", default=GGM_DEFAULT_VERSIE,
                        help=f"GGM versie-tag of branch (default: {GGM_DEFAULT_VERSIE})")
    parser.add_argument("--branch", help="Branch-naam (alternatief voor --versie)")
    parser.add_argument("--uitvoer", default=None,
                        help="Uitvoermap voor de gegenereerde bestanden (default: data/<versie>/)")
    parser.add_argument("--alleen-downloaden", action="store_true",
                        help="Alleen de XMI downloaden, geen JSON-bestanden genereren")
    parser.add_argument("--xmi", help="Gebruik een lokaal XMI-bestand i.p.v. te downloaden")
    parser.add_argument("--xmi-toestaan", action="store_true",
                        help="Ook vanaf GGM 3.0.0 de XMI uit de repository downloaden "
                             "(controleer eerst of die bij de release is bijgewerkt)")
    args = parser.parse_args()

    ref = args.branch or args.versie

    # Vanaf GGM 3.0.0 is de .qea de bron; de XMI kan achterlopen.
    versie = versie_uit_ref(args.branch) or versie_uit_ref(args.versie)
    if versie and versie >= QEA_BRON_VANAF:
        qea_opdracht = (f"python3 extract_ggm_qea.py --versie v{'.'.join(map(str, versie))}"
                        + (f" --branch {args.branch}" if args.branch else ""))
        if not (args.xmi or args.xmi_toestaan):
            sys.exit(
                f"GGM {ref}: vanaf GGM 3.0.0 is de .qea de bron. De XMI in de repository "
                f"kan achterlopen op het model.\n"
                f"Gebruik:\n  {qea_opdracht}\n"
                f"Wil je toch de XMI uit de repository gebruiken, voeg dan --xmi-toestaan toe "
                f"(controleer eerst of de XMI bij deze release is bijgewerkt)."
            )
        print(f"WAARSCHUWING: GGM {ref} wordt uit de XMI gelezen. Vanaf 3.0.0 is de .qea "
              f"de bron en kan de XMI achterlopen ({qea_opdracht}).")
    elif not args.xmi and not versie:
        print(f"Let op: '{ref}' bevat geen versienummer. Is dit GGM 3.0.0 of later, "
              f"gebruik dan extract_ggm_qea.py; de XMI kan achterlopen.")
    # Standaard uitvoermap: data/<versie>/ zodat bestanden per versie worden bewaard
    uitvoer = Path(args.uitvoer) if args.uitvoer else Path("data") / ref
    uitvoer.mkdir(parents=True, exist_ok=True)

    print(f"\nGGM-extractie — versie/branch: {ref}")
    print(f"Uitvoermap: {uitvoer.resolve()}\n")

    # --- Downloaden ---
    if args.xmi:
        xmi_pad = Path(args.xmi)
        print(f"Lokale XMI: {xmi_pad}")
    else:
        print("Stap 1: Downloaden uit GitHub ...")
        xmi_pad = download_xmi(ref, uitvoer)

    if args.alleen_downloaden:
        print("\nKlaar (alleen-downloaden modus).")
        return

    print(f"\nStap 2: Parsen en extraheren ...")

    # --- SKOS domeinstructuur ---
    print("  Domeinstructuur (SKOS) ...")
    mkdocs_pad = download_mkdocs(ref, uitvoer)
    if mkdocs_pad:
        try:
            skos = build_skos(str(mkdocs_pad))
            skos_pad = uitvoer / "ggm_domeinen_skos.jsonld"
            skos_pad.write_text(json.dumps(skos, ensure_ascii=False, indent=2), encoding="utf-8")
            n_concepts = len([n for n in skos["@graph"] if n.get("@type") == "skos:Concept"])
            print(f"  → {skos_pad} ({n_concepts} concepten)")
        except Exception as e:
            print(f"  WAARSCHUWING: SKOS-generatie mislukt: {e}")
    else:
        print("  SKOS overgeslagen (geen mkdocs.yml).")

    # --- Parsen ---
    root = parse_xmi(xmi_pad)

    print("  EA-metadata en tagged values ...")
    meta = verzamel_ea_metadata(root)
    print(f"    {len(meta['elementen'])} elementen, {len(meta['attributen'])} attributen, "
          f"{len(meta['conflicten'])} tagged-value-conflicten")
    rapport = {"versie": ref}

    # --- Objecttypen ---
    print("  Objecttypen ...")
    objecttypen_raw = extraheer_objecttypen(root, meta, rapport)
    objecttypen = deduplicate_objecttypen(objecttypen_raw, rapport)
    zonder_def = sum(1 for o in objecttypen if not o["definitie"])
    print(f"    {len(objecttypen)} objecttypen ({zonder_def} zonder definitie), "
          f"definitiebron: {rapport['definitiebron_objecttypen']}")

    # --- Attributen ---
    print("  Attributen ...")
    attributen = extraheer_attributen(root, objecttypen, meta)
    pad = uitvoer / "ggm_attributen.json"
    pad.write_text(json.dumps(attributen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  → {pad}")

    # Inhoud-hash per objecttype (vereist de volledige attributenlijst)
    attrs_per_key = {(r["naam"], tuple(r["pad"])): r["attributen"] for r in attributen}
    for o in objecttypen:
        o["inhoud_hash"] = objecttype_hash(o, attrs_per_key.get((o["naam"], tuple(o["pad"])), []))
    pad = uitvoer / "ggm_objecttypen.json"
    pad.write_text(json.dumps(objecttypen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  → {pad} ({len(objecttypen)} objecttypen)")

    # --- Relaties ---
    print("  Relaties ...")
    relaties = extraheer_relaties(root, objecttypen)
    pad = uitvoer / "ggm_relaties_per_object.json"
    pad.write_text(json.dumps(relaties, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  → {pad} (verouderd, alleen voor de loader van v1.1.0)")

    print("  Relaties op EAID (alle soorten) ...")
    relaties_eaid = extraheer_relaties_eaid(root, objecttypen, rapport)
    pad = uitvoer / "relaties.json"
    pad.write_text(json.dumps({"ggm_versie": ref, **relaties_eaid}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"  → {pad}")

    # --- Modellen (EA-packages) met documentatie ---
    modellen = extraheer_modellen(root, meta)
    pad = uitvoer / "ggm_modellen.json"
    pad.write_text(json.dumps(modellen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  → {pad} ({len(modellen)} packages, "
          f"{sum(1 for m in modellen if m['documentatie'])} met documentatie)")

    # --- Extractierapport ---
    stereotypes = Counter(o.get("stereotype") or "(geen)" for o in objecttypen)
    naam_per_id = {eid: (e.get("naam") or "") for eid, e in meta["elementen"].items()}
    for c in meta["conflicten"]:
        c["element_naam"] = naam_per_id.get(c["element_id"])
    rapport.update({
        "aantal_objecttypen": len(objecttypen),
        "aantal_attributen": sum(len(r["attributen"]) for r in attributen),
        "stereotypes_objecttypen": dict(stereotypes),
        "objecttypen_zonder_definitie": [
            {"ea_id": o["ea_id"], "naam": o["naam"]} for o in objecttypen if not o["definitie"]
        ],
        "attributen_zonder_ea_id": [
            {"objecttype": r["naam"], "objecttype_ea_id": r.get("ea_id"), "attribuut": a["naam"]}
            for r in attributen for a in r["attributen"] if not a.get("ea_id")
        ],
        "tagged_value_conflicten": meta["conflicten"],
    })
    pad = uitvoer / "ggm_extractie_rapport.json"
    pad.write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  → {pad} ({len(rapport.get('uitgesloten_classes', []))} classes uitgesloten, "
          f"{len(rapport.get('duplicaten_naam_pad', []))} duplicaten, "
          f"{len(meta['conflicten'])} tag-conflicten)")

    print("\nKlaar.")
    print("\nVolgende stap: controleer naamcollisies en update ggm_naam_disambiguatie.json")
    print("indien er objecttypen zijn met dezelfde naam in verschillende domeinen,")
    print("daarna: python3 ggm_naar_openmetadata_domains.py")
    print("        python3 ggm_objecttypen_naar_openmetadata.py --alle --met-attributen --met-relaties")


if __name__ == "__main__":
    main()