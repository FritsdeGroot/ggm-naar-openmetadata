#!/usr/bin/env python3
"""
GGM-extractie uit de Enterprise Architect-repository (.qea) in plaats van de
XMI-export.

Aanleiding: sinds 29-10-2026 leest het GGM-team zijn eigen pijplijn rechtstreeks
uit `Gemeentelijk Gegevensmodel.qea`; de XMI blijft "alleen nog een download"
(tools/overstap-qea.md in de GGM-repository). De XMI in v3.0.0/ is nog die van
21-01-2026 en bevat de correcties sindsdien niet.

Een .qea is een SQLite-database. Dit script leest die met de standaardbibliotheek
en schrijft dezelfde JSON-bestanden als extract_ggm.py, met dezelfde velden:

    ggm_objecttypen.json, ggm_attributen.json, relaties.json,
    ggm_modellen.json, ggm_extractie_rapport.json

Daarnaast ggm_domeinen_skos.jsonld (domeinstructuur uit de navigatie van de
GGM-site, mkdocs.yml; niet uit het model). Niet gemaakt:
ggm_relaties_per_object.json (verouderd; de loader gebruikt relaties.json).
De handmatige bestanden ggm_pad_naar_domain.json, ggm_naam_disambiguatie.json en
ggm_definities.json moeten in de uitvoermap worden gezet (kopie van de vorige
versie, aangevuld waar nodig).

Bewuste verschillen met de XMI-extractie (zie de pariteitstest):
  - Associatie-einden met een rolnaam worden geen attribuut. De XMI zet die als
    ownedAttribute in de klasse, waardoor extract_ggm.py ze als attribuut laadt
    (GGM 2.5.1: 28, bijv. 'Besluit zaak', 'Betrokkene rol').
  - In de attributenlijst van ggm_objecttypen.json blijft 'type' leeg. De XMI
    vult daar alleen een type in als EA een href-type exporteert (2.5.1: 11 keer
    Boolean), wat in de .qea niet te herleiden is. Het echte type staat, net als
    nu, in ggm_attributen.json.
  - Alleen EA-elementen van het type Class zijn kandidaat-objecttype. Boundary,
    ProxyConnector en Text (in de XMI ook uml:Class) komen met reden in het
    extractierapport; in 2.5.1 werden ze ook al uitgesloten.
  - Associatieklassen (EA NType 17) worden niet als objecttype geladen, net als
    in de XMI (uml:AssociationClass). Ze staan apart in het extractierapport.

Tagged values: memo-tags (waarde '<memo>', inhoud in Notes) en lege waarden,
'-', 'nan' en MIM-profielteksten volgen ggm_xmi_metadata.tagwaarde (issue #16).

Gebruik (vanuit de repo, naast extract_ggm.py):
    # Release-tag: .qea en mkdocs.yml worden uit de GGM-repo gedownload
    python3 extract_ggm_qea.py --versie v2.5.1

    # Nog niet uitgebrachte versie op een branch
    python3 extract_ggm_qea.py --versie v3.0.0 --branch Voorbereidingen-Release-v3.0.0

    # Lokale bestanden
    python3 extract_ggm_qea.py --versie v3.0.0 --qea "Gemeentelijk Gegevensmodel.qea" --mkdocs mkdocs.yml

De uitvoer komt in data/<versie>/, net als bij extract_ggm.py; de loaders
werken daarna ongewijzigd met --versie <versie>.
"""

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

from extract_ggm import (
    clean_naam, clean_definitie, deduplicate_objecttypen, DIAGRAM_PREFIX_PATTERN,
    RELATIE_SOORTEN, _mult_ea, _tekst_of_none,
)
from ggm_xmi_metadata import (
    TagVerzameling, splits_synoniemen, gemma_info, objecttype_hash, attribuut_hash, tagwaarde,
)


WORTEL = "Delfts Gemeentelijk Gegevensmodel"
OBJECTTYPE_KANDIDATEN = {"Class"}
# Elementen die de XMI als uml:Class exporteert maar geen objecttype zijn
XMI_OOK_CLASS = {"Boundary", "ProxyConnector", "Text"}
AGGREGATIE = {0: "none", 1: "shared", 2: "composite"}


# ==============================================================================
# Hulpfuncties
# ==============================================================================

def eaid(guid, prefix="EAID_"):
    """'{44EC6082-2682-43c7-A52E-0AD05B06A046}' -> 'EAID_44EC6082_2682_43c7_A52E_0AD05B06A046'."""
    if not guid:
        return None
    return prefix + guid.strip("{}").replace("-", "_")


def tekst(v):
    """EA bewaart lege notities soms als lege string; behandel als None."""
    if v is None:
        return None
    v = str(v).replace("\r\n", "\n").strip()
    return v or None


def open_qea(pad):
    con = sqlite3.connect(f"file:{pad}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


TAGTYPE_DEFINITIE = ("Values:", "Default:", "Description:")


def qea_tagwaarde(waarde, notes, memo_zonder_markering=False):
    """Waarde van een tag in de .qea.

    - Waarde begint met '<memo>': de inhoud staat in Notes (EA-memotag).
    - Anders telt alleen de waarde. Notes bevat bij gewone tags de definitie
      van het tagtype uit het profiel ('Values: Ja,Nee ...', 'Description: ...')
      en is dan geen inhoud.
    - memo_zonder_markering (alleen voor tags op elementen): is de waarde leeg
      en staat er in Notes tekst die geen tagtype-definitie is, dan is dat een
      memo waarvan de markering ontbreekt. Komt in GGM 2.5.1 voor bij 46
      objecttypen (vooral RSGB: BGT/IMGeo, BAG, BRP); in 3.0.0 heeft het
      GGM-team die tekst naar de waarde verplaatst.
    - Restanten '#NOTES#...' (vervuiling uit een eerdere import, in 3.0.0 door
      het GGM-team opgeschoond) worden afgeknipt.
    - Daarna dezelfde regels als tagwaarde (issue #16): leeg, '-', 'nan' en
      MIM-profielteksten tellen als geen waarde.
    """
    v = waarde or ""
    if v.strip().startswith("<memo>"):
        v = notes or ""
    elif memo_zonder_markering and not v.strip() and notes and not notes.lstrip().startswith(TAGTYPE_DEFINITIE):
        v = notes
    v = v.replace("\r\n", "\n").replace("\r", "\n")
    if "#NOTES#" in v:
        v = v.split("#NOTES#")[0]
    return tagwaarde({"value": v, "notes": None})


def lees_tags(con, tabel, sleutel, waarde_kol, notes_kol, memo_zonder_markering=False):
    """Tagged values per element, opgelost met TagVerzameling (canonieke namen).
    Retourneert (waarden: id -> {canon: waarde}, conflicten)."""
    tv = TagVerzameling()
    for r in con.execute(f"SELECT {sleutel} AS id, Property, {waarde_kol} AS v, {notes_kol} AS n "
                         f"FROM {tabel} ORDER BY PropertyID"):
        tv.voeg_toe(r["id"], r["Property"], qea_tagwaarde(r["v"], r["n"], memo_zonder_markering))
    return tv.oplossen()


# ==============================================================================
# Model inlezen
# ==============================================================================

class QeaModel:
    """Pakketboom, elementen, attributen, connectoren en tags uit de .qea."""

    def __init__(self, con, wortel=WORTEL):
        self.con = con
        pk = {r["Package_ID"]: dict(r) for r in con.execute(
            "SELECT Package_ID, Name, Parent_ID, TPos, ea_guid FROM t_package")}
        self.pakketten = pk
        kinderen = defaultdict(list)
        for p in pk.values():
            kinderen[p["Parent_ID"]].append(p)
        for lijst in kinderen.values():
            lijst.sort(key=lambda p: (p["TPos"] or 0, (p["Name"] or "").lower(), p["Package_ID"]))
        self.kinderen = kinderen

        # Wortel: het pakket met deze naam direct onder het hoofdpakket (zoals
        # de XMI-export, die alleen deze tak bevat, niet de 'Voorbeeld'-pakketten).
        hoofd = [p for p in pk.values() if p["Parent_ID"] == 0]
        kandidaten = [p for h in hoofd for p in kinderen[h["Package_ID"]] if p["Name"] == wortel]
        if len(kandidaten) != 1:
            sys.exit(f"Wortelpakket '{wortel}' niet eenduidig gevonden ({len(kandidaten)}x).")
        self.wortel = kandidaten[0]

        # Pad per pakket binnen de wortel (inclusief de wortelnaam, zoals in de XMI)
        self.pad = {}

        def walk(p, pad):
            nieuw = pad + [p["Name"]] if p["Name"] else pad
            self.pad[p["Package_ID"]] = nieuw
            for k in kinderen[p["Package_ID"]]:
                walk(k, nieuw)
        walk(self.wortel, [])

        # Elementen binnen de wortel, in boomvolgorde
        obj_per_pakket = defaultdict(list)
        for r in con.execute("SELECT * FROM t_object"):
            obj_per_pakket[r["Package_ID"]].append(dict(r))
        for lijst in obj_per_pakket.values():
            lijst.sort(key=lambda o: (o["TPos"] or 0, (o["Name"] or "").lower(), o["Object_ID"]))
        self.objecten = []          # alle elementen in de wortel, boomvolgorde
        self.object_per_id = {}

        def walk_obj(pid):
            for o in obj_per_pakket.get(pid, []):
                if o["Object_Type"] == "Package":
                    continue
                o["_pad"] = self.pad[pid]
                self.objecten.append(o)
            for k in kinderen[pid]:
                walk_obj(k["Package_ID"])
        walk_obj(self.wortel["Package_ID"])
        for o in con.execute("SELECT * FROM t_object"):
            self.object_per_id.setdefault(o["Object_ID"], dict(o))
        for o in self.objecten:
            self.object_per_id[o["Object_ID"]] = o
        self.pakketobject = {o["PDATA1"]: dict(o) for o in con.execute(
            "SELECT * FROM t_object WHERE Object_Type='Package'")}

        # Attributen per element
        self.attributen = defaultdict(list)
        for a in con.execute("SELECT * FROM t_attribute ORDER BY Object_ID, Pos, ID"):
            self.attributen[a["Object_ID"]].append(dict(a))

        # Tags
        self.obj_tags, c1 = lees_tags(con, "t_objectproperties", "Object_ID", "Value", "Notes",
                                      memo_zonder_markering=True)
        self.attr_tags, c2 = lees_tags(con, "t_attributetag", "ElementID", "VALUE", "NOTES")
        self.conn_tags, c3 = lees_tags(con, "t_connectortag", "ElementID", "VALUE", "NOTES")
        self.conflicten = [dict(c, bron="element") for c in c1] + \
                          [dict(c, bron="attribuut") for c in c2] + \
                          [dict(c, bron="connector") for c in c3]

        self.connectoren = [dict(r) for r in con.execute("SELECT * FROM t_connector ORDER BY Connector_ID")]

    def in_wortel(self, object_id):
        o = self.object_per_id.get(object_id)
        return o is not None and o.get("_pad") is not None


# ==============================================================================
# Objecttypen
# ==============================================================================

def extraheer_objecttypen(m, rapport):
    objecttypen = []
    uitgesloten = rapport.setdefault("uitgesloten_classes", [])
    assoc_klassen = rapport.setdefault("associatieklassen", [])
    definitiebron = Counter()

    for o in m.objecten:
        ot = o["Object_Type"]
        if ot not in OBJECTTYPE_KANDIDATEN and ot not in XMI_OOK_CLASS:
            continue
        cls_id = eaid(o["ea_guid"])
        naam = o["Name"]
        pad = o["_pad"]
        if ot in XMI_OOK_CLASS:
            uitgesloten.append({"ea_id": cls_id, "naam": naam, "pad": pad,
                                "reden": f"elementtype {ot}"})
            continue
        if o["NType"] == 17:
            assoc_klassen.append({"ea_id": cls_id, "naam": naam, "pad": pad,
                                  "connector_ea_id": eaid(next((c["ea_guid"] for c in m.connectoren
                                                                if str(c["Connector_ID"]) == str(o["PDATA4"])), None))})
            continue
        if not naam:
            uitgesloten.append({"ea_id": cls_id, "naam": naam, "reden": "geen naam"})
            continue
        if any(DIAGRAM_PREFIX_PATTERN.match(seg) for seg in pad):
            uitgesloten.append({"ea_id": cls_id, "naam": naam, "pad": pad, "reden": "in Diagram-package"})
            continue
        cleaned = clean_naam(naam)
        if not cleaned:
            uitgesloten.append({"ea_id": cls_id, "naam": naam, "reden": "naam leeg na opschonen"})
            continue
        tv = m.obj_tags.get(o["Object_ID"], {})

        attrs = []
        for a in m.attributen.get(o["Object_ID"], []):
            a_naam = clean_naam(a["Name"])
            if a_naam:
                attrs.append({"naam": a_naam, "type": None})

        norm_pad = [p for p in pad if p != WORTEL]
        domein = norm_pad[0] if norm_pad else "Onbekend"
        domein_display = re.sub(r"^\d+\s+", "", domein)

        definitie = clean_definitie(tekst(o["Note"]))
        if definitie:
            definitiebron["EA-documentatie"] += 1
        else:
            definitie = clean_definitie(tv.get("gemma definitie"))
            definitiebron["GEMMA definitie (terugval)" if definitie else "geen"] += 1

        synoniemen = splits_synoniemen(tv.get("synoniemen"))
        for s_ in splits_synoniemen(tv.get("gemma synoniemen")):
            if s_ not in synoniemen:
                synoniemen.append(s_)

        objecttypen.append({
            "ea_id": cls_id,
            "naam": cleaned,
            "stereotype": tekst(o["Stereotype"]),
            "definitie": definitie,
            "toelichting": clean_definitie(tv.get("toelichting")),
            "synoniemen": synoniemen,
            "gemma": gemma_info(tv),
            "ea": {"auteur": tekst(o["Author"]), "ea_versie": tekst(o["Version"]),
                   "aangemaakt": tekst(o["CreatedDate"]), "gewijzigd": tekst(o["ModifiedDate"])},
            "pad": norm_pad,
            "attributen": attrs,
            "domein": domein_display,
            "_object_id": o["Object_ID"],
        })
    rapport["definitiebron_objecttypen"] = dict(definitiebron)
    return objecttypen


# ==============================================================================
# Attributen
# ==============================================================================

def extraheer_attributen(m, objecttypen):
    # Enumeraties binnen de wortel: naam (lower) -> literals. Bij gelijke namen
    # wint, net als in extract_ggm.py, de laatste in boomvolgorde.
    enums = {}
    for o in m.objecten:
        if o["Object_Type"] == "Enumeration" and tekst(o["Name"]):
            enums[tekst(o["Name"]).lower()] = [a["Name"] for a in m.attributen.get(o["Object_ID"], []) if a["Name"]]

    obj_by_lower = defaultdict(list)
    for o in objecttypen:
        obj_by_lower[o["naam"].lower()].append(o)

    result = []
    for o in objecttypen:
        attrs = []
        for a in m.attributen.get(o["_object_id"], []):
            cleaned_naam = clean_naam(a["Name"])
            if not cleaned_naam:
                continue
            type_val = tekst(a["Type"])
            definitie = clean_definitie(tekst(a["Notes"]))
            waardelijst = verwijst_naar = None
            if type_val:
                if type_val.lower() in enums and enums[type_val.lower()]:
                    waardelijst = enums[type_val.lower()]
                candidates = obj_by_lower.get(type_val.lower(), [])
                if len(candidates) == 1:
                    verwijst_naar = {"naam": candidates[0]["naam"], "pad": candidates[0]["pad"]}
            attr = {"ea_id": eaid(a["ea_guid"]), "naam": cleaned_naam, "type": type_val, "definitie": definitie}
            atv = m.attr_tags.get(a["ID"], {})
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
        result.append({"ea_id": o["ea_id"], "naam": o["naam"], "pad": o["pad"], "attributen": attrs})

    total = sum(len(r["attributen"]) for r in result)
    with_def = sum(1 for r in result for a in r["attributen"] if a.get("definitie"))
    with_wl = sum(1 for r in result for a in r["attributen"] if a.get("waardelijst"))
    with_ref = sum(1 for r in result for a in r["attributen"] if a.get("verwijst_naar_objecttype"))
    print(f"    {total} attributen ({with_def} met definitie, {with_wl} met waardelijst, "
          f"{with_ref} met objecttype-referentie)")
    return result


# ==============================================================================
# Relaties (zelfde mapping als extract_ggm.extraheer_relaties_eaid, issue #1)
# ==============================================================================

def extraheer_relaties(m, objecttypen, rapport):
    geladen = {o["ea_id"]: o for o in objecttypen}

    def eindpunt(object_id, rol, card, aggr):
        obj = m.object_per_id.get(object_id) or {}
        eid = eaid(obj.get("ea_guid"))
        return {
            "ea_id": eid,
            "naam": geladen[eid]["naam"] if eid in geladen else (obj.get("Name") or "").strip() or None,
            "rol": _tekst_of_none(rol),
            "mult": _mult_ea(card),
            "aggregatie": AGGREGATIE.get(int(aggr or 0), "none"),
            "_type": obj.get("Object_Type"),
            "_stereotype": tekst(obj.get("Stereotype")),
        }

    relaties, niet_geladen = [], []
    for c in m.connectoren:
        ea_type = c["Connector_Type"]
        if ea_type not in RELATIE_SOORTEN:
            continue
        # Alleen connectoren waarvan minstens één uiteinde in de wortel ligt
        # (de XMI-export bevat alleen die tak).
        if not (m.in_wortel(c["Start_Object_ID"]) or m.in_wortel(c["End_Object_ID"])):
            continue
        bron = eindpunt(c["Start_Object_ID"], c["SourceRole"], c["SourceCard"], c["SourceIsAggregate"])
        doel = eindpunt(c["End_Object_ID"], c["DestRole"], c["DestCard"], c["DestIsAggregate"])
        tags = m.conn_tags.get(c["Connector_ID"], {})
        basis = {
            "ea_id": eaid(c["ea_guid"]),
            "ea_type": ea_type,
            "naam": _tekst_of_none(c["Name"]),
            "stereotype": tekst(c["Stereotype"]),
            "richting": tekst(c["Direction"]),
        }
        ontbrekend = [ep for ep in (bron, doel) if ep["ea_id"] not in geladen]
        if ontbrekend:
            redenen = []
            for ep in ontbrekend:
                if ep["_type"] != "Class":
                    redenen.append(f"uiteinde is uml:{ep['_type'] or 'onbekend element'}"
                                   + (f" ({ep['_stereotype']})" if ep["_stereotype"] else ""))
                else:
                    redenen.append("uiteinde is geen geladen objecttype (uitgesloten of duplicaat)")
            niet_geladen.append({**basis, "reden": "; ".join(sorted(set(redenen))),
                                 "bron": {"ea_id": bron["ea_id"], "naam": bron["naam"]},
                                 "doel": {"ea_id": doel["ea_id"], "naam": doel["naam"]}})
            continue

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
            "toelichting": _tekst_of_none(tags.get("toelichting")),
            "gemma_guid": _tekst_of_none(tags.get("gemma guid")),
            "tags": tags,
        })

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
# Modellen (EA-packages)
# ==============================================================================

def extraheer_modellen(m):
    modellen = []

    def walk(p):
        naam = p["Name"]
        if naam and naam != WORTEL and not DIAGRAM_PREFIX_PATTERN.match(naam):
            po = m.pakketobject.get(str(p["Package_ID"])) or {}
            modellen.append({
                "ea_id": eaid(p["ea_guid"], "EAPK_"),
                "naam": naam,
                "pad": [x for x in m.pad[p["Package_ID"]] if x != WORTEL],
                "documentatie": clean_definitie(tekst(po.get("Note"))),
            })
        for k in m.kinderen[p["Package_ID"]]:
            walk(k)
    walk(m.wortel)
    return modellen


# ==============================================================================
# Hoofdprogramma
# ==============================================================================

def main():
    ap = argparse.ArgumentParser(description="GGM-extractie uit de EA-repository (.qea).")
    ap.add_argument("--versie", required=True,
                    help="GGM-versie, bijv. v3.0.0: map in de GGM-repo en uitvoermap data/<versie>/")
    ap.add_argument("--branch", help="Branch of tag in de GGM-repo om uit te downloaden (default: --versie)")
    ap.add_argument("--qea", help="Lokaal .qea-bestand in plaats van downloaden")
    ap.add_argument("--mkdocs", help="Lokale mkdocs.yml in plaats van downloaden (voor ggm_domeinen_skos.jsonld)")
    ap.add_argument("--uitvoer", default=None, help="Uitvoermap (default: data/<versie>/)")
    args = ap.parse_args()

    uitvoer = Path(args.uitvoer) if args.uitvoer else Path("data") / args.versie
    uitvoer.mkdir(parents=True, exist_ok=True)
    ref = args.branch or args.versie
    print(f"\nGGM-extractie uit .qea — versie: {args.versie} (bron: {args.qea or ref})\n"
          f"Uitvoermap: {uitvoer.resolve()}\n")

    from extract_ggm import (build_skos, download_bestand, download_mkdocs, github_raw_url,
                             GGM_REPO_OWNER, GGM_REPO_NAME)
    qea_pad = args.qea
    if not qea_pad:
        qea_pad = uitvoer / "ggm.qea"
        url = github_raw_url(GGM_REPO_OWNER, GGM_REPO_NAME, ref, f"{args.versie}/Gemeentelijk Gegevensmodel.qea")
        if not download_bestand(url, qea_pad, f"GGM .qea ({ref})"):
            sys.exit(f"'{args.versie}/Gemeentelijk Gegevensmodel.qea' niet gevonden op {ref}; "
                     f"controleer --versie/--branch of gebruik --qea.")
    mkdocs_pad = args.mkdocs or download_mkdocs(ref, uitvoer)
    if mkdocs_pad:
        skos = build_skos(str(mkdocs_pad))
        (uitvoer / "ggm_domeinen_skos.jsonld").write_text(json.dumps(skos, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  Domeinstructuur (SKOS): {sum(1 for n in skos['@graph'] if n.get('@type') == 'skos:Concept')} concepten")

    m = QeaModel(open_qea(qea_pad))
    print(f"  {len(m.objecten)} elementen in '{WORTEL}', {len(m.connectoren)} connectoren, "
          f"{len(m.conflicten)} tagged-value-conflicten")
    rapport = {"versie": args.versie, "bron": "qea"}

    print("  Objecttypen ...")
    objecttypen = deduplicate_objecttypen(extraheer_objecttypen(m, rapport), rapport)
    zonder_def = sum(1 for o in objecttypen if not o["definitie"])
    print(f"    {len(objecttypen)} objecttypen ({zonder_def} zonder definitie), "
          f"definitiebron: {rapport['definitiebron_objecttypen']}")

    print("  Attributen ...")
    attributen = extraheer_attributen(m, objecttypen)
    (uitvoer / "ggm_attributen.json").write_text(json.dumps(attributen, ensure_ascii=False, indent=2), encoding="utf-8")

    attrs_per_key = {(r["naam"], tuple(r["pad"])): r["attributen"] for r in attributen}
    for o in objecttypen:
        o["inhoud_hash"] = objecttype_hash(o, attrs_per_key.get((o["naam"], tuple(o["pad"])), []))

    print("  Relaties op EAID (alle soorten) ...")
    relaties = extraheer_relaties(m, objecttypen, rapport)
    (uitvoer / "relaties.json").write_text(json.dumps({"ggm_versie": args.versie, **relaties},
                                                      ensure_ascii=False, indent=2), encoding="utf-8")

    for o in objecttypen:
        o.pop("_object_id", None)
    (uitvoer / "ggm_objecttypen.json").write_text(json.dumps(objecttypen, ensure_ascii=False, indent=2), encoding="utf-8")

    modellen = extraheer_modellen(m)
    (uitvoer / "ggm_modellen.json").write_text(json.dumps(modellen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  {len(modellen)} packages ({sum(1 for x in modellen if x['documentatie'])} met documentatie)")

    naam_per_id = {o["Object_ID"]: o["Name"] for o in m.objecten}
    for c in m.conflicten:
        c["element_naam"] = naam_per_id.get(c["element_id"]) if c["bron"] == "element" else None
    rapport.update({
        "aantal_objecttypen": len(objecttypen),
        "aantal_attributen": sum(len(r["attributen"]) for r in attributen),
        "stereotypes_objecttypen": dict(Counter(o.get("stereotype") or "(geen)" for o in objecttypen)),
        "objecttypen_zonder_definitie": [{"ea_id": o["ea_id"], "naam": o["naam"]}
                                         for o in objecttypen if not o["definitie"]],
        "attributen_zonder_ea_id": [
            {"objecttype": r["naam"], "objecttype_ea_id": r["ea_id"], "attribuut": a["naam"]}
            for r in attributen for a in r["attributen"] if not a.get("ea_id")],
        "tagged_value_conflicten": m.conflicten,
    })
    (uitvoer / "ggm_extractie_rapport.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  {len(rapport['uitgesloten_classes'])} classes uitgesloten, "
          f"{len(rapport['associatieklassen'])} associatieklassen, "
          f"{len(rapport.get('duplicaten_naam_pad', []))} duplicaten, {len(m.conflicten)} tag-conflicten")
    ontbrekend = [n for n in ("ggm_pad_naar_domain.json", "ggm_naam_disambiguatie.json", "ggm_definities.json")
                  if not (uitvoer / n).exists()]
    if ontbrekend:
        print(f"\nLET OP: in {uitvoer} ontbreken de handmatige bestanden {', '.join(ontbrekend)}.")
        print("        Kopieer ze uit de map van de vorige versie en vul ze zo nodig aan.")
    print("\nKlaar. Volgende stap:")
    print(f"  python3 ggm_naar_openmetadata_domains.py --versie {args.versie}")
    print(f"  python3 ggm_objecttypen_naar_openmetadata.py --versie {args.versie} --alle --met-attributen --met-relaties")


if __name__ == "__main__":
    main()
