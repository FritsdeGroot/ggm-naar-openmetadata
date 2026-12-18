#!/usr/bin/env python3
"""
Verweesde termen en de goedkeuringsworkflow van OpenMetadata 2.x (issue #23).

Een term is verweesd als zijn ggmEaId niet (meer) in de bron van deze lading
staat: het element is uit het GGM verdwenen. Bij GGM 3.0.0 zijn dat er 378
(vervallen objecttypen, in IMBOR 2025 verwijderde attributen, restanten van
samengevoegde attributen en de rolnamen die alleen de XMI als attribuut gaf).
Termen zonder ggmEaId (lokaal toegevoegd) zijn nooit verweesd.

Afhandeling (--verweesd):
  laten        alleen melden in het runrapport (gedrag t/m v1.2.0);
  deprecated   entityStatus 'Deprecated' (standaard): de term blijft met zijn
               aanvullingen en classificaties, is zichtbaar als vervallen en kan
               niet meer nieuw aan een asset worden gekoppeld;
  verwijderen  definitief verwijderen (hard delete, met attributen). Bedoeld voor
               omgevingen zonder lokale gegevens, zoals een demo. Soft delete is
               niet genoeg: een soft-verwijderde term houdt zijn naam bezet.

OpenMetadata 2.1: de lifecycle-status (entityStatus) van woordenlijsttermen is
eigendom van de workflow 'GlossaryTermApprovalWorkflow'. Zolang die actief is,
geeft een directe wijziging 403. Deprecated zetten kan dus alleen in een
servicewindow met de workflow opgeschort (Govern -> workflows -> Suspend).
Bovendien start elke bijgewerkte term de workflow; heeft de woordenlijst
reviewers, dan wordt dat per term een goedkeuringstaak.
"""

import json

WORKFLOW_NAAM = "GlossaryTermApprovalWorkflow"
VERWEESD_STANDEN = ("laten", "deprecated", "verwijderen")


def workflow_status(session):
    """'afwezig' (geen workflow, bijv. OpenMetadata < 2.1), 'opgeschort',
    'niet actief', 'actief' of 'onbekend'."""
    r = session.get(f"{session.base_url}/api/v1/governance/workflowDefinitions/name/{WORKFLOW_NAAM}")
    if r.status_code == 404:
        return "afwezig"
    if not r.ok:
        return "onbekend"
    d = r.json()
    if d.get("suspended"):
        return "opgeschort"
    if d.get("deployed") is False:
        return "niet actief"
    return "actief"


def glossary_reviewers(session, glossary_naam):
    r = session.get(f"{session.base_url}/api/v1/glossaries/name/{glossary_naam}", params={"fields": "reviewers"})
    if not r.ok:
        return []
    return [x.get("name") or x.get("displayName") for x in (r.json().get("reviewers") or [])]


def verweesde_termen(index):
    """Termen met een ggmEaId die niet in de bron van deze lading staat."""
    return [t for eaid, t in index.op_eaid.items() if not index.in_bron(eaid)]


def _parent_naam(term):
    return (term.get("parent") or {}).get("name")


def _patch(session, term_id, ops):
    return session.patch(f"{session.base_url}/api/v1/glossaryTerms/{term_id}", data=json.dumps(ops),
                         headers={"Content-Type": "application/json-patch+json"})


def verwerk_verweesd(session, index, modus, workflow, rapport):
    """Voer --verweesd uit op alle verweesde termen in de index.

    workflow: uitkomst van workflow_status(). Bij 'deprecated' en een actieve
    workflow worden geen statussen gewijzigd (zou per term 403 geven); er komt
    één melding met uitleg en de termen staan in verweesd_niet_gemarkeerd.

    Rapportsleutels: verweesd_deprecated, verweesd_al_deprecated,
    verweesd_verwijderd, verweesd_niet_gemarkeerd, verweesd_niet_verwijderd.
    Retourneert een korte samenvatting voor de uitvoer."""
    for k in ("verweesd_deprecated", "verweesd_al_deprecated", "verweesd_verwijderd",
              "verweesd_niet_gemarkeerd", "verweesd_niet_verwijderd"):
        rapport.setdefault(k, [])
    termen = verweesde_termen(index)
    if modus == "laten" or not termen:
        return f"{len(termen)} verweesd; geen actie (--verweesd {modus})"

    if modus == "deprecated":
        open_termen = []
        for t in termen:
            item = {"ea_id": (t.get("extension") or {}).get("ggmEaId"), "fqn": t.get("fullyQualifiedName")}
            if t.get("entityStatus") == "Deprecated":
                rapport["verweesd_al_deprecated"].append(item)
            else:
                open_termen.append((t, item))
        if workflow == "actief" and open_termen:
            rapport["verweesd_niet_gemarkeerd"] = [dict(item, reden=f"workflow {WORKFLOW_NAAM} actief")
                                                   for _, item in open_termen]
            return (f"{len(open_termen)} verweesd NIET op Deprecated gezet: de workflow {WORKFLOW_NAAM} is actief "
                    f"({len(rapport['verweesd_al_deprecated'])} waren het al). Schort hem op in een "
                    f"servicewindow en laad opnieuw (zie wiki, upgradeprocedure)")
        for t, item in open_termen:
            r = _patch(session, t["id"], [{"op": "replace", "path": "/entityStatus", "value": "Deprecated"}])
            if r.ok:
                t["entityStatus"] = "Deprecated"
                rapport["verweesd_deprecated"].append(item)
            else:
                rapport["verweesd_niet_gemarkeerd"].append(dict(item, reden=f"{r.status_code}: {r.text[:300]}"))
        return (f"{len(rapport['verweesd_deprecated'])} verweesd op Deprecated gezet, "
                f"{len(rapport['verweesd_al_deprecated'])} waren het al, "
                f"{len(rapport['verweesd_niet_gemarkeerd'])} mislukt")

    # verwijderen: hard delete. Eerst de verweesde objecttypen (met hun
    # attributen, recursief); een objecttype met een attribuut dat NIET verweesd
    # is, blijft staan. Daarna de verweesde attributen waarvan het objecttype
    # niet is verwijderd.
    verweesd_ids = {t["id"] for t in termen}
    toppen = [t for t in termen if (t.get("parent") or {}).get("id") not in verweesd_ids]
    weg = set()

    def verwijder(t, kinderen):
        item = {"ea_id": (t.get("extension") or {}).get("ggmEaId"), "fqn": t.get("fullyQualifiedName")}
        r = session.delete(f"{session.base_url}/api/v1/glossaryTerms/{t['id']}",
                           params={"recursive": "true", "hardDelete": "true"})
        if not r.ok:
            rapport["verweesd_niet_verwijderd"].append(dict(item, reden=f"{r.status_code}: {r.text[:300]}"))
            return
        for k in kinderen:
            index.verwijder(k)
            weg.add(k["id"])
        index.verwijder(t)
        weg.add(t["id"])
        rapport["verweesd_verwijderd"].append(dict(item, attributen=len(kinderen)))

    for t in sorted(toppen, key=lambda x: x.get("fullyQualifiedName") or ""):
        kinderen = index.kinderen_van(t["name"])
        levend = [k for k in kinderen if k["id"] not in verweesd_ids]
        if levend:
            rapport["verweesd_niet_verwijderd"].append({
                "ea_id": (t.get("extension") or {}).get("ggmEaId"), "fqn": t.get("fullyQualifiedName"),
                "reden": (f"{len(levend)} attribuut/attributen nog in het GGM, "
                          f"bijv. '{levend[0].get('fullyQualifiedName')}'")})
            continue
        verwijder(t, kinderen)
    for t in sorted(termen, key=lambda x: x.get("fullyQualifiedName") or ""):
        if t["id"] not in weg and t not in toppen:
            if (t.get("parent") or {}).get("id") in weg:
                continue
            verwijder(t, [])
    n = sum(1 + x["attributen"] for x in rapport["verweesd_verwijderd"])
    return (f"{n} verweesde termen definitief verwijderd, "
            f"{len(rapport['verweesd_niet_verwijderd'])} niet verwijderd")
