#!/usr/bin/env python3
"""
Getypeerde relaties tussen GGM-objecttypen in OpenMetadata (issue #1).

Bron: relaties.json uit extract_ggm.py (alle relaties op EAID, met
OpenMetadata-type). Uitgangspunten (mappingbesluit issue #1, stap 3):

- Alleen systeemtypen: relatedTo, partOf (omgekeerd hasPart), broader
  (omgekeerd narrower). De relatietype-instellingen worden niet gewijzigd.
- Per paar termen en type bestaat in OpenMetadata één lijn; de GGM-details
  van elke relatie staan in de custom properties:
    ggmRelaties      (table-cp)  Relatie | Objecttype | Multipliciteit, voor mensen
    ggmRelatiesData  (string)    JSON met alle velden, voor machines, plus de
                                 administratie van de lijnen die de pipeline beheert
- De pipeline beheert alleen haar eigen lijnen. Lokaal toegevoegde of
  gewijzigde lijnen blijven staan; afwijkingen van het GGM worden gemeld,
  en alleen met --ggm-leidend hersteld.

De synchronisatie draait als aparte pass nadat alle objecttype-termen bestaan,
zodat beide uiteinden van een relatie altijd aanwezig zijn.
"""

import json
from collections import defaultdict

from om_ggm_metadata import haal_alle_termen, aangevulde_eaid

PROP_TABEL = "ggmRelaties"
PROP_DATA = "ggmRelatiesData"
TABEL_KOLOMMEN = ["Relatie", "Objecttype", "Multipliciteit (dit / ander)"]

# Omgekeerde systeemtypen: (term A toont 'narrower' naar B) == (B 'broader' A)
INVERS = {"narrower": "broader", "hasPart": "partOf", "usedToCalculate": "calculatedFrom"}
SYMMETRISCH = {"relatedTo", "synonym", "antonym", "seeAlso"}
JSON_PATCH = {"Content-Type": "application/json-patch+json"}


# ==============================================================================
# Lijnen normaliseren
# ==============================================================================

def canon(a, b, rtype):
    """Eén schrijfwijze per lijn, ongeacht vanaf welke term je kijkt."""
    if rtype in INVERS:
        return (b, a, INVERS[rtype])
    if rtype in SYMMETRISCH:
        x, y = sorted((a, b))
        return (x, y, rtype)
    return (a, b, rtype)


def paar(lijn):
    return frozenset((lijn[0], lijn[1]))


# ==============================================================================
# Custom properties
# ==============================================================================

def ensure_relatie_properties(session):
    """Maak ggmRelaties (table-cp) en ggmRelatiesData (string) aan op
    glossaryTerm als ze nog niet bestaan. Retourneert de namen die zijn aangemaakt."""
    base = session.base_url
    t = session.get(f"{base}/api/v1/metadata/types/name/glossaryTerm",
                    params={"fields": "customProperties"})
    t.raise_for_status()
    gt = t.json()
    bestaand = {cp["name"] for cp in gt.get("customProperties") or []}

    def type_id(naam):
        r = session.get(f"{base}/api/v1/metadata/types/name/{naam}")
        r.raise_for_status()
        return r.json()["id"]

    definities = [
        {"name": PROP_TABEL,
         "description": "Relaties van dit GGM-objecttype zoals in het GGM (naam, soort, "
                        "andere objecttype, multipliciteit). Gevuld door de pipeline; "
                        "niet handmatig bewerken.",
         "propertyType": {"id": type_id("table-cp"), "type": "type"},
         "customPropertyConfig": {"config": {"columns": TABEL_KOLOMMEN}}},
        {"name": PROP_DATA,
         "description": "Relaties van dit GGM-objecttype als JSON (alle GGM-velden en EAID's), "
                        "plus de administratie van de lijnen die de pipeline beheert. "
                        "Gevuld door de pipeline; niet handmatig bewerken.",
         "propertyType": {"id": type_id("string"), "type": "type"}},
    ]
    aangemaakt = []
    for d in definities:
        if d["name"] in bestaand:
            continue
        r = session.put(f"{base}/api/v1/metadata/types/{gt['id']}", json=d)
        if not r.ok:
            raise RuntimeError(f"Custom property {d['name']} aanmaken mislukt: "
                               f"{r.status_code} {r.text[:300]}")
        aangemaakt.append(d["name"])
    return aangemaakt


# ==============================================================================
# Plan (zuivere logica, zonder API-aanroepen; los te testen)
# ==============================================================================

def maak_plan(gewenst, actueel, administratie_vorig, eerste_lading, ggm_leidend):
    """
    gewenst:            {lijn: info} met lijn = canon(id_a, id_b, type) volgens het GGM
    actueel:            set van lijnen tussen objecttype-termen in OpenMetadata
    administratie_vorig set van lijnen die de pipeline de vorige keer beheerde
    eerste_lading:      True als nog geen enkele term een administratie heeft
    ggm_leidend:        lokale afwijkingen herstellen in plaats van alleen melden

    Retourneert dict met 'toevoegen', 'verwijderen' (sets van lijnen) en
    'afwijkingen', 'omgezet', 'vervallen' (lijsten voor het runrapport).
    """
    toevoegen, verwijderen = set(), set()
    afwijkingen, omgezet, vervallen = [], [], []

    actueel_per_paar = defaultdict(set)
    for l in actueel:
        actueel_per_paar[paar(l)].add(l)

    for lijn in gewenst:
        if lijn in actueel:
            continue
        if lijn in administratie_vorig:
            # De pipeline had deze lijn; nu ontbreekt hij: lokale afwijking
            andere = sorted(l[2] for l in actueel_per_paar[paar(lijn)] if l not in gewenst)
            afwijkingen.append({"lijn": lijn,
                                "aard": f"type gewijzigd naar {', '.join(andere)}" if andere else "verwijderd",
                                "hersteld": ggm_leidend})
            if ggm_leidend:
                toevoegen.add(lijn)
            continue
        # Nieuwe GGM-lijn
        oude_related = canon(lijn[0], lijn[1], "relatedTo")
        if (eerste_lading and lijn[2] != "relatedTo" and oude_related in actueel
                and oude_related not in gewenst):
            # v1.1.0 legde elke relatie als relatedTo; nu krijgt hij zijn type
            verwijderen.add(oude_related)
            omgezet.append({"lijn": lijn, "was": "relatedTo"})
        toevoegen.add(lijn)

    for lijn in administratie_vorig - set(gewenst):
        # Staat niet meer in het GGM; alleen weghalen als het onze lijn nog is
        if lijn in actueel:
            verwijderen.add(lijn)
            vervallen.append({"lijn": lijn})

    return {"toevoegen": toevoegen, "verwijderen": verwijderen,
            "afwijkingen": afwijkingen, "omgezet": omgezet, "vervallen": vervallen}


# ==============================================================================
# Properties per term opbouwen
# ==============================================================================

def bouw_properties(term_eaid, relaties, naam_van_eaid, lijnen_eaid, release):
    """ggmRelaties-tabel en ggmRelatiesData-JSON vanuit het perspectief van één term.
    lijnen_eaid: de lijnen (canon, in EAID's) die bij deze term worden geadministreerd."""
    rijen, data = [], []
    for r in relaties:
        for perspectief, eigen, ander in (("van", r["van"], r["naar"]), ("naar", r["naar"], r["van"])):
            if eigen["ea_id"] != term_eaid:
                continue
            if perspectief == "naar" and r["van"]["ea_id"] == r["naar"]["ea_id"]:
                continue  # zelfrelatie één keer tonen
            pijl = "→" if perspectief == "van" else "←"
            soort = r["soort"]
            if soort == "generalisatie":
                # Rol in de structuur (MIM), geen verzonnen naam; GGM-naam erachter als die er is
                rol = "supertype" if perspectief == "van" else "subtype"
                label = f"{pijl} {rol} [generalisatie]" + (f" ({r['naam']})" if r["naam"] else "")
            else:
                label = f"{pijl} {r['naam'] or '(zonder naam)'} [{soort}]"
            rijen.append({
                TABEL_KOLOMMEN[0]: label,
                TABEL_KOLOMMEN[1]: naam_van_eaid.get(ander["ea_id"], ander["naam"]),
                TABEL_KOLOMMEN[2]: f"{eigen['mult'] or '-'} / {ander['mult'] or '-'}",
            })
            data.append({
                "ea_id": r["ea_id"], "soort": soort, "om_type": r["om_type"],
                "perspectief": perspectief, "naam": r["naam"], "richting": r["richting"],
                "stereotype": r.get("stereotype"),
                "rol": {"dit": eigen.get("rol"), "ander": ander.get("rol")},
                "mult": {"dit": eigen.get("mult"), "ander": ander.get("mult")},
                "ander": {"ea_id": ander["ea_id"], "naam": naam_van_eaid.get(ander["ea_id"], ander["naam"])},
            })
    rijen.sort(key=lambda x: (x[TABEL_KOLOMMEN[1]].lower(), x[TABEL_KOLOMMEN[0]]))
    data.sort(key=lambda x: (x["ander"]["naam"] or "", x["ea_id"] or "", x["perspectief"]))
    tabel = {"columns": TABEL_KOLOMMEN, "rows": rijen} if rijen else None
    payload = {"release": release, "relaties": data,
               "lijnen": [{"van": a, "naar": b, "type": t} for a, b, t in sorted(lijnen_eaid)]}
    tekst = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return tabel, tekst


def relaties_tekst(term_eaid, relaties, naam_van_eaid):
    """Relatiesecties voor de beschrijving, uit dezelfde bron als de properties.

    Generalisaties staan als Supertypen/Subtypen; overige relaties in hun
    leesrichting zoals in het GGM: eerst die vanuit dit objecttype, dan die
    vanuit andere objecttypen naar dit objecttype."""
    dit = naam_van_eaid.get(term_eaid, "dit objecttype")
    supertypen, subtypen, uit, naar = set(), set(), set(), set()
    for r in relaties:
        van_hier, naar_hier = r["van"]["ea_id"] == term_eaid, r["naar"]["ea_id"] == term_eaid
        if not (van_hier or naar_hier):
            continue
        ander = r["naar"] if van_hier else r["van"]
        ander_naam = naam_van_eaid.get(ander["ea_id"], ander["naam"])
        if r["soort"] == "generalisatie":
            (supertypen if van_hier else subtypen).add(ander_naam)
            continue
        naam = r["naam"] or "(zonder naam)"
        # EA-richting: bron -> doel. De multipliciteit staat bij het doel-uiteinde.
        bron, doel = (r["van"], r["naar"])
        if r["om_type"] == "partOf":
            # van = deel, naar = geheel; GGM-leesrichting is geheel -> deel
            bron, doel = r["naar"], r["van"]
        bron_naam = naam_van_eaid.get(bron["ea_id"], bron["naam"])
        doel_naam = naam_van_eaid.get(doel["ea_id"], doel["naam"])
        mult = f" ({doel['mult']})" if doel.get("mult") else ""
        if bron["ea_id"] == term_eaid:
            uit.add(f"- {naam}{mult} {doel_naam}")
        if doel["ea_id"] == term_eaid:
            naar.add(f"- {bron_naam} {naam}{mult} {dit}")
    delen = []
    if supertypen:
        delen.append("**Supertype:** " + ", ".join(sorted(supertypen)))
    if subtypen:
        delen.append("**Subtypen:** " + ", ".join(sorted(subtypen, key=str.lower)))
    if uit:
        delen.append("**Relaties:**\n" + "\n".join(sorted(uit, key=str.lower)))
    if naar:
        delen.append("**Relaties vanuit andere objecttypen:**\n" + "\n".join(sorted(naar, key=str.lower)))
    return "\n\n".join(delen) or None


# ==============================================================================
# Synchronisatie tegen OpenMetadata
# ==============================================================================

def _lijnen_van_term(term, objecttype_ids):
    """Actuele lijnen tussen objecttype-termen zoals zichtbaar op deze term."""
    uit = set()
    for r in term.get("relatedTerms") or []:
        doel = (r.get("term") or {}).get("id")
        if doel in objecttype_ids:
            uit.add(canon(term["id"], doel, r.get("relationType") or "relatedTo"))
    return uit


def _patch(session, term_id, ops):
    r = session.patch(f"{session.base_url}/api/v1/glossaryTerms/{term_id}",
                      data=json.dumps(ops), headers=JSON_PATCH)
    return r


def synchroniseer_relaties(session, glossary_id, relaties_json, release, ggm_leidend=False,
                           alleen_eaids=None, log=print):
    """
    Synchroniseer de relaties uit relaties.json met de glossary.

    alleen_eaids: bij laden per domein de EAID's van de objecttypen in scope;
                  dan worden alleen relaties verwerkt waarvan een uiteinde in scope is.
    Retourneert het rapportblok voor het runrapport.
    """
    relaties = relaties_json["relaties"]
    termen = haal_alle_termen(session, glossary_id, fields="relatedTerms,extension,parent")
    objecttypen = [t for t in termen if not t.get("parent") and (t.get("extension") or {}).get("ggmEaId")]
    id_van = {t["extension"]["ggmEaId"]: t["id"] for t in objecttypen}
    eaid_van = {v: k for k, v in id_van.items()}
    term_van_id = {t["id"]: t for t in objecttypen}
    naam_van_eaid = {e: term_van_id[i]["name"] for e, i in id_van.items()}
    objecttype_ids = set(term_van_id)

    rapport = {"relaties_in_bron": len(relaties), "niet_geladen_in_bron": len(relaties_json.get("niet_geladen", [])),
               "overgeslagen_term_ontbreekt": [], "toegevoegd": 0, "verwijderd": 0,
               "omgezet_eerste_lading": [], "vervallen_in_ggm": [], "lokale_afwijkingen": [],
               "properties_bijgewerkt": 0, "fouten": []}

    # Gewenste lijnen (in term-id's), per relatie
    in_scope = [r for r in relaties
                if alleen_eaids is None or r["van"]["ea_id"] in alleen_eaids or r["naar"]["ea_id"] in alleen_eaids]
    gewenst = {}
    for r in in_scope:
        a, b = id_van.get(r["van"]["ea_id"]), id_van.get(r["naar"]["ea_id"])
        if not a or not b:
            rapport["overgeslagen_term_ontbreekt"].append({"ea_id": r["ea_id"], "van": r["van"]["naam"],
                                                           "naar": r["naar"]["naam"]})
            continue
        gewenst.setdefault(canon(a, b, r["om_type"]), []).append(r["ea_id"])

    # Actuele lijnen en vorige administratie
    actueel = set()
    for t in objecttypen:
        actueel |= _lijnen_van_term(t, objecttype_ids)
    administratie_vorig, heeft_administratie = set(), False
    for t in objecttypen:
        tekst = (t.get("extension") or {}).get(PROP_DATA)
        if not tekst:
            continue
        heeft_administratie = True
        try:
            for l in json.loads(tekst).get("lijnen", []):
                # Administratie van een eerdere release kan nog afgekapte EAID's
                # bevatten (GGM 2.5.1, 58 IMBOR-objecttypen); zie om_ggm_metadata.
                a = id_van.get(l["van"]) or id_van.get(aangevulde_eaid(l["van"]))
                b = id_van.get(l["naar"]) or id_van.get(aangevulde_eaid(l["naar"]))
                if a and b:
                    administratie_vorig.add(canon(a, b, l["type"]))
        except (ValueError, KeyError, TypeError):
            rapport["fouten"].append({"term": t["name"], "fout": f"{PROP_DATA} onleesbaar; genegeerd"})
    if alleen_eaids is not None:
        scope_ids = {id_van[e] for e in alleen_eaids if e in id_van}
        administratie_vorig = {l for l in administratie_vorig if l[0] in scope_ids or l[1] in scope_ids}
        actueel = {l for l in actueel if l[0] in scope_ids or l[1] in scope_ids}

    eerste_lading = not heeft_administratie
    plan = maak_plan(gewenst, actueel, administratie_vorig, eerste_lading, ggm_leidend)
    if eerste_lading:
        log("  Eerste lading met administratie: bestaande relatedTo-lijnen worden zo nodig omgezet.")

    def eaid_lijn(l):
        return {"van": naam_van_eaid.get(eaid_van.get(l[0])), "naar": naam_van_eaid.get(eaid_van.get(l[1])), "type": l[2]}

    rapport["omgezet_eerste_lading"] = [{**eaid_lijn(x["lijn"]), "was": x["was"]} for x in plan["omgezet"]]
    rapport["vervallen_in_ggm"] = [eaid_lijn(x["lijn"]) for x in plan["vervallen"]]
    rapport["lokale_afwijkingen"] = [{**eaid_lijn(x["lijn"]), "aard": x["aard"], "hersteld": x["hersteld"],
                                      "ggm_relaties": gewenst.get(x["lijn"], [])} for x in plan["afwijkingen"]]

    # Wijzigingen per term: toevoegen op de eerste term van de lijn, verwijderen
    # op een term die de lijn toont (ook de eerste term)
    per_term_toe, per_term_weg = defaultdict(list), defaultdict(list)
    for l in plan["toevoegen"]:
        per_term_toe[l[0]].append(l)
    for l in plan["verwijderen"]:
        per_term_weg[l[0]].append(l)

    for tid in sorted(set(per_term_toe) | set(per_term_weg)):
        vers = session.get(f"{session.base_url}/api/v1/glossaryTerms/{tid}", params={"fields": "relatedTerms"})
        if not vers.ok:
            rapport["fouten"].append({"term": term_van_id[tid]["name"], "fout": f"ophalen {vers.status_code}"})
            continue
        huidig = vers.json().get("relatedTerms") or []
        ops = []
        weg = set(per_term_weg.get(tid, []))
        for i in range(len(huidig) - 1, -1, -1):
            r = huidig[i]
            doel = (r.get("term") or {}).get("id")
            if doel in objecttype_ids and canon(tid, doel, r.get("relationType") or "relatedTo") in weg:
                ops.append({"op": "remove", "path": f"/relatedTerms/{i}"})
        for l in sorted(per_term_toe.get(tid, [])):
            ops.append({"op": "add", "path": "/relatedTerms/-",
                        "value": {"relationType": l[2], "term": {"id": l[1], "type": "glossaryTerm"}}})
        if not huidig and any(o["op"] == "add" for o in ops):
            ops = [{"op": "add", "path": "/relatedTerms",
                    "value": [o["value"] for o in ops if o["op"] == "add"]}]
        if not ops:
            continue
        resp = _patch(session, tid, ops)
        if resp.ok:
            rapport["toegevoegd"] += len(per_term_toe.get(tid, []))
            rapport["verwijderd"] += len(weg)
        else:
            rapport["fouten"].append({"term": term_van_id[tid]["name"],
                                      "fout": f"relaties {resp.status_code}: {resp.text[:300]}"})

    # Properties per objecttype: administratie = alle gewenste lijnen (de claim van de pipeline)
    lijnen_per_term = defaultdict(set)
    for l in gewenst:
        lijnen_per_term[l[0]].add((eaid_van[l[0]], eaid_van[l[1]], l[2]))
    scope_terms = objecttypen if alleen_eaids is None else [t for t in objecttypen if t["extension"]["ggmEaId"] in alleen_eaids]
    for t in scope_terms:
        eaid = t["extension"]["ggmEaId"]
        tabel, tekst = bouw_properties(eaid, relaties, naam_van_eaid, lijnen_per_term.get(t["id"], set()), release)
        ext = t.get("extension") or {}
        if ext.get(PROP_DATA) == tekst and (ext.get(PROP_TABEL) or None) == tabel:
            continue
        ops = []
        if not t.get("extension"):
            ext_nieuw = {PROP_DATA: tekst}
            if tabel:
                ext_nieuw[PROP_TABEL] = tabel
            ops.append({"op": "add", "path": "/extension", "value": ext_nieuw})
        else:
            ops.append({"op": "add", "path": f"/extension/{PROP_DATA}", "value": tekst})
            if tabel:
                ops.append({"op": "add", "path": f"/extension/{PROP_TABEL}", "value": tabel})
            elif PROP_TABEL in ext:
                ops.append({"op": "remove", "path": f"/extension/{PROP_TABEL}"})
        resp = _patch(session, t["id"], ops)
        if resp.ok:
            rapport["properties_bijgewerkt"] += 1
        else:
            rapport["fouten"].append({"term": t["name"], "fout": f"properties {resp.status_code}: {resp.text[:300]}"})

    rapport["lijnen_gewenst"] = len(gewenst)
    rapport["eerste_lading"] = eerste_lading
    log(f"  Relaties: {len(gewenst)} lijnen volgens GGM, {rapport['toegevoegd']} toegevoegd, "
        f"{rapport['verwijderd']} verwijderd, {len(rapport['omgezet_eerste_lading'])} omgezet, "
        f"{len(rapport['lokale_afwijkingen'])} lokale afwijkingen"
        f"{' (hersteld)' if ggm_leidend and rapport['lokale_afwijkingen'] else ''}, "
        f"{rapport['properties_bijgewerkt']} termen met bijgewerkte properties, "
        f"{len(rapport['fouten'])} fouten")
    return rapport
