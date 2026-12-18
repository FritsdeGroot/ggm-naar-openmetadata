#!/usr/bin/env python3
"""
GGM-herkomstmetadata op OpenMetadata GlossaryTerms (sinds v1.1.0).

Verantwoordelijk voor:
  - het (idempotent) aanmaken van de custom properties op het entiteittype
    glossaryTerm (ensure_custom_properties);
  - het gepagineerd ophalen van alle termen van een glossary en het bouwen van
    een index op EAID en op (parent, naam) (TermIndex);
  - het bijwerken van extension, references (GEMMA-link) en synoniemen van één
    term in één JSON Patch (werk_ggm_metadata_bij).

Custom properties (alle op glossaryTerm):
  ggmEaId           EA-GUID van het element in het GGM (XMI-export of .qea);
                    matchsleutel bij herladen
  ggmRelease        GGM-release waaruit de term het laatst is geladen
  ggmEersteRelease  eerste GGM-release waarin de pipeline deze EAID zag
                    (wordt eenmalig gezet en nooit overschreven)
  ggmInhoudHash     hash over de GGM-inhoud (definitie, toelichting, attributen);
                    wijzigt alleen bij inhoudelijke wijziging in het GGM
  ggmToelichting    toelichting uit het GGM (markdown)
  ggmAuteur         auteur volgens EA (informatief)
  gemmaType         type van het gekoppelde GEMMA-object (bijv. business-object)

De velden van EA zelf (version, modified) worden bewust NIET overgenomen: in
GGM 2.5.0 zijn die voor vrijwel alle objecttypen tegelijk gewijzigd door een
bulkbewerking, waardoor ze geen betrouwbaar wijzigingssignaal zijn.
"""

import hashlib
import html
import json
import re
import time

CUSTOM_PROPERTIES = [
    ("ggmEaId", "string",
     "Enterprise Architect-GUID van dit element in het GGM (uit de XMI-export of "
     "het EA-bestand .qea). Blijft gelijk bij hernoemen en is de matchsleutel bij "
     "het herladen van nieuwe GGM-versies."),
    ("ggmRelease", "string",
     "GGM-release waaruit deze term het laatst is geladen (bijv. v2.5.1)."),
    ("ggmEersteRelease", "string",
     "Eerste GGM-release waarin de pipeline dit element (op EAID) zag. Wordt "
     "eenmalig gezet. Bij migratie van v1.0.0-termen is dit de migratierelease."),
    ("ggmInhoudHash", "string",
     "Hash over de GGM-inhoud van dit element (definitie, toelichting, "
     "attributen/type/waardelijst). Wijzigt alleen bij een inhoudelijke wijziging "
     "in het GGM en is het signaal om classificaties opnieuw te beoordelen."),
    ("ggmToelichting", "markdown",
     "Toelichting uit het GGM (tagged value 'Toelichting')."),
    ("ggmAuteur", "string",
     "Auteur van het element volgens Enterprise Architect (informatief)."),
    ("gemmaType", "string",
     "Type van het gekoppelde GEMMA-object (bijv. business-object)."),
    ("ggmOmschrijvingHash", "string",
     "Vingerafdruk van de omschrijving volgens het GGM bij de laatste lading. Wijkt "
     "de huidige omschrijving daarvan af, dan is die lokaal aangepast en laat de "
     "pipeline hem staan (stand ggm-volgen). Gevuld door de pipeline; niet "
     "handmatig bewerken."),
]

GGM_EXTENSION_KEYS = [naam for naam, _, _ in CUSTOM_PROPERTIES]
GEMMA_REFERENCE_PREFIX = "GEMMA: "

TERM_FIELDS = "parent,extension,references,synonyms,relatedTerms,domains,tags"


# ==============================================================================
# Custom properties
# ==============================================================================

def ensure_custom_properties(session):
    """Maak ontbrekende custom properties aan op glossaryTerm en werk de
    beschrijving bij van een bestaande property waarvan die afwijkt van
    CUSTOM_PROPERTIES (zo krijgen bestaande catalogi een aangepaste tekst ook).
    Idempotent. Vereist rechten op het 'type'-resource (Create/EditAll).
    Retourneert de namen die zijn aangemaakt; bijwerken wordt gemeld met print.
    Mislukt het bijwerken van een beschrijving, dan volgt een waarschuwing en
    gaat de lading door."""
    base = session.base_url
    resp = session.get(f"{base}/api/v1/metadata/types/name/glossaryTerm",
                       params={"fields": "customProperties"})
    resp.raise_for_status()
    term_type = resp.json()
    bestaand = {cp["name"]: cp for cp in (term_type.get("customProperties") or [])}

    resp = session.get(f"{base}/api/v1/metadata/types",
                       params={"category": "field", "limit": 100})
    resp.raise_for_status()
    veldtypen = {t["name"]: t["id"] for t in resp.json().get("data", [])}

    aangemaakt = []
    for naam, veldtype, omschrijving in CUSTOM_PROPERTIES:
        huidig = bestaand.get(naam)
        if huidig is not None and _norm(huidig.get("description")) == _norm(omschrijving):
            continue
        if veldtype not in veldtypen:
            raise RuntimeError(f"Veldtype '{veldtype}' niet gevonden in OpenMetadata "
                               f"(beschikbaar: {sorted(veldtypen)})")
        payload = {
            "name": naam,
            "description": omschrijving,
            "propertyType": {"id": veldtypen[veldtype], "type": "type"},
        }
        r = session.put(f"{base}/api/v1/metadata/types/{term_type['id']}", json=payload)
        if huidig is None:
            if not r.ok:
                raise RuntimeError(f"Aanmaken custom property '{naam}' mislukt: "
                                   f"{r.status_code} {r.text}")
            aangemaakt.append(naam)
        elif r.ok:
            print(f"  Beschrijving custom property '{naam}' bijgewerkt.")
        else:
            print(f"  WAARSCHUWING: beschrijving custom property '{naam}' niet bijgewerkt: "
                  f"{r.status_code} {r.text[:300]}")
    return aangemaakt


# ==============================================================================
# Termen ophalen en indexeren
# ==============================================================================

def haal_alle_termen(session, glossary_id, fields=TERM_FIELDS, toon_voortgang=True, paginagrootte=500,
                     include=None):
    """Haal ALLE termen van een glossary op, gepagineerd (v1.0.0 haalde er
    maximaal 1000 op, terwijl GGM_Objecttypen er ruim 5.000 bevat).
    Toont per pagina hoeveel termen al binnen zijn en hoe lang dat duurde.
    include: None (standaard: niet verwijderde termen), 'deleted' of 'all'."""
    termen = []
    after = None
    while True:
        params = {"glossary": glossary_id, "limit": paginagrootte, "fields": fields}
        if include:
            params["include"] = include
        if after:
            params["after"] = after
        t = time.monotonic()
        resp = session.get(f"{session.base_url}/api/v1/glossaryTerms", params=params)
        resp.raise_for_status()
        body = resp.json()
        termen.extend(body.get("data", []))
        paging = body.get("paging") or {}
        after = paging.get("after")
        if toon_voortgang:
            totaal = paging.get("total")
            print(f"  … {len(termen)}" + (f"/{totaal}" if totaal else "")
                  + f" termen opgehaald ({time.monotonic() - t:.1f}s voor deze pagina)")
        if not after:
            break
    return termen


def _parent_naam(term):
    p = term.get("parent")
    return p.get("name") if p else None


# ==============================================================================
# Herstelde EAID's (GGM 3.0.0)
# ==============================================================================
#
# In GGM 2.5.1 was de GUID van 58 IMBOR-objecttypen één hexcijfer te kort
# (laatste groep 11 in plaats van 12 tekens). In 3.0.0 is daar een '0' achter
# gezet, waardoor de EAID verandert terwijl het hetzelfde element is. De loader
# herkent die vorm en behandelt de oude en de nieuwe EAID als dezelfde.

_EAID_VOLLEDIG = re.compile(r"^EAID_[0-9A-Fa-f]{8}_[0-9A-Fa-f]{4}_[0-9A-Fa-f]{4}_[0-9A-Fa-f]{4}_[0-9A-Fa-f]{12}$")
_EAID_AFGEKAPT = re.compile(r"^EAID_[0-9A-Fa-f]{8}_[0-9A-Fa-f]{4}_[0-9A-Fa-f]{4}_[0-9A-Fa-f]{4}_[0-9A-Fa-f]{11}$")


def afgekapte_eaid(ea_id):
    """Volledige EAID die op '0' eindigt -> de afgekapte vorm zonder die '0'
    (zoals in GGM 2.5.1), anders None."""
    if ea_id and ea_id.endswith("0") and _EAID_VOLLEDIG.match(ea_id):
        return ea_id[:-1]
    return None


def aangevulde_eaid(ea_id):
    """Afgekapte EAID (laatste groep 11 tekens) -> de met '0' aangevulde vorm
    (zoals in GGM 3.0.0), anders None."""
    if ea_id and _EAID_AFGEKAPT.match(ea_id):
        return ea_id + "0"
    return None


def naamsleutel(naam):
    """Vergelijkingsvorm van een termnaam. OpenMetadata behandelt termnamen
    binnen een glossary hoofdletterongevoelig: 'Geo-object' kon niet worden
    aangemaakt zolang 'Geo-Object' bestond (issue #22)."""
    return naam.casefold() if isinstance(naam, str) else naam


class TermIndex:
    """Index op bestaande termen: op ggmEaId, op (parentnaam, naam) en op naam
    (termnamen zijn glossary-breed uniek, hoofdletterongevoelig; de sleutels op
    naam zijn daarom naamsleutel(...)).

    bron_eaids: alle EAID's in de bronbestanden van deze lading (objecttypen en
    attributen). Daarmee is te bepalen of een term verweesd is (EAID niet meer
    in het GGM) en of zijn naam mag worden vrijgemaakt (issue #18).

    gewenste_naam: EAID -> termnaam volgens de bron van deze lading. Daarmee kan
    een term die nog onder een oude naam staat, vooraf worden hernoemd als een
    nieuw element zijn naam nodig heeft (issue #22).

    Soft-verwijderde termen (voeg_verwijderd_toe) houden in OpenMetadata hun naam
    bezet; ze tellen alleen mee bij de controle of een naam vrij is."""

    def __init__(self, termen, bron_eaids=None, gewenste_naam=None):
        self.op_eaid = {}
        self.op_naam = {}
        self.op_termnaam = {}
        self.verwijderd_op_termnaam = {}
        self.dubbele_eaid = []
        self.bron_eaids = set(bron_eaids or ())
        self.gewenste_naam = dict(gewenste_naam or {})
        for t in termen:
            self.voeg_toe(t)

    def voeg_toe(self, term):
        eaid = (term.get("extension") or {}).get("ggmEaId")
        if eaid:
            if eaid in self.op_eaid and self.op_eaid[eaid]["id"] != term["id"]:
                self.dubbele_eaid.append((eaid, self.op_eaid[eaid]["fullyQualifiedName"],
                                          term["fullyQualifiedName"]))
            self.op_eaid[eaid] = term
        self.op_naam[(naamsleutel(_parent_naam(term)), naamsleutel(term["name"]))] = term
        self.op_termnaam[naamsleutel(term["name"])] = term

    def verwijder(self, term):
        eaid = (term.get("extension") or {}).get("ggmEaId")
        if eaid and self.op_eaid.get(eaid, {}).get("id") == term["id"]:
            del self.op_eaid[eaid]
        key = (naamsleutel(_parent_naam(term)), naamsleutel(term["name"]))
        if self.op_naam.get(key, {}).get("id") == term["id"]:
            del self.op_naam[key]
        if self.op_termnaam.get(naamsleutel(term["name"]), {}).get("id") == term["id"]:
            del self.op_termnaam[naamsleutel(term["name"])]

    def voeg_verwijderd_toe(self, termen):
        """Soft-verwijderde termen: alleen voor de controle of een naam vrij is."""
        for t in termen:
            self.verwijderd_op_termnaam[naamsleutel(t["name"])] = t

    def term_op_naam(self, parent_naam, naam):
        return self.op_naam.get((naamsleutel(parent_naam), naamsleutel(naam)))

    def term_op_termnaam(self, naam):
        return self.op_termnaam.get(naamsleutel(naam))

    def verwijderd_met_naam(self, naam):
        return self.verwijderd_op_termnaam.get(naamsleutel(naam))

    def naam_bezet(self, naam):
        """Is deze naam in gebruik (ook door een soft-verwijderde term)?"""
        return self.term_op_termnaam(naam) is not None or self.verwijderd_met_naam(naam) is not None

    def kinderen_van(self, naam):
        """Termen waarvan de parent deze naam heeft (attributen van een objecttype)."""
        k = naamsleutel(naam)
        return [t for (p, _), t in list(self.op_naam.items()) if p == k]

    def gewenste_naam_van(self, ea_id):
        """Termnaam volgens de bron voor deze EAID (of zijn aangevulde vorm)."""
        if not ea_id:
            return None
        return self.gewenste_naam.get(ea_id) or self.gewenste_naam.get(aangevulde_eaid(ea_id))

    def in_bron(self, ea_id):
        """Staat deze EAID (of zijn aangevulde vorm) in de bron van deze lading?"""
        return bool(ea_id) and (ea_id in self.bron_eaids or aangevulde_eaid(ea_id) in self.bron_eaids)

    def zoek(self, ea_id, parent_naam, naam):
        """Retourneert (term, hoe): hoe = 'eaid' | 'eaid_hersteld' | 'naam' |
        'conflict' | None.
        'eaid_hersteld': de term draagt nog de afgekapte vorm van deze EAID.
        Een naam-match op een term die al een ANDERE EAID draagt telt niet:
        dan is de naam hergebruikt door een ander GGM-element ('conflict').
        Namen worden hoofdletterongevoelig vergeleken, zoals OpenMetadata doet."""
        if ea_id and ea_id in self.op_eaid:
            return self.op_eaid[ea_id], "eaid"
        oud = afgekapte_eaid(ea_id)
        if oud and oud in self.op_eaid:
            return self.op_eaid[oud], "eaid_hersteld"
        term = self.term_op_naam(parent_naam, naam)
        if term is not None:
            bestaande = (term.get("extension") or {}).get("ggmEaId")
            if ea_id and bestaande and bestaande != ea_id:
                return None, "conflict"
            return term, "naam"
        return None, None


# ==============================================================================
# Patchen
# ==============================================================================

def _patch(session, term_id, ops):
    return session.patch(
        f"{session.base_url}/api/v1/glossaryTerms/{term_id}",
        data=json.dumps(ops),
        headers={"Content-Type": "application/json-patch+json"},
    )


def hernoem_term(session, term, nieuwe_naam):
    """Hernoem een term (name + displayName). Retourneert de bijgewerkte term of
    raise bij fout."""
    ops = [
        {"op": "replace", "path": "/name", "value": nieuwe_naam},
        {"op": "replace", "path": "/displayName", "value": nieuwe_naam},
    ]
    r = _patch(session, term["id"], ops)
    if not r.ok:
        raise RuntimeError(f"{r.status_code}: {r.text}")
    nieuw = r.json()
    # PATCH-respons bevat niet altijd alle velden; neem ze over van het origineel
    for k in ("extension", "references", "synonyms", "relatedTerms", "domains", "tags", "parent"):
        nieuw.setdefault(k, term.get(k))
    return nieuw


def gewenste_extensie(item, release, bestaande_ext):
    """Bepaal de gewenste waarden van de GGM-custom-properties voor één
    objecttype of attribuut (zoals in ggm_objecttypen.json / ggm_attributen.json)."""
    bestaande_ext = bestaande_ext or {}
    ea = item.get("ea") or {}
    gemma = item.get("gemma") or {}
    return {
        "ggmEaId": item.get("ea_id"),
        "ggmRelease": release,
        "ggmEersteRelease": bestaande_ext.get("ggmEersteRelease") or release,
        "ggmInhoudHash": item.get("inhoud_hash"),
        "ggmToelichting": item.get("toelichting"),
        "ggmAuteur": ea.get("auteur"),
        "gemmaType": gemma.get("type"),
        # Gezet door verwerk_omschrijving; anders blijft de bestaande waarde staan
        "ggmOmschrijvingHash": item.get("omschrijving_hash") or bestaande_ext.get("ggmOmschrijvingHash"),
    }


def werk_ggm_metadata_bij(session, term, item, release):
    """Werk extension, GEMMA-reference en synoniemen van één term bij.

    Retourneert (status_suffix, bijgewerkte_term, inhoud_gewijzigd):
      inhoud_gewijzigd is True als er al een ggmInhoudHash stond die afwijkt
      van de nieuwe (d.w.z. het GGM-element is inhoudelijk gewijzigd).
    """
    ops = []
    ext = term.get("extension") or {}
    gewenst = gewenste_extensie(item, release, ext)

    oude_hash = ext.get("ggmInhoudHash")
    inhoud_gewijzigd = bool(oude_hash and gewenst["ggmInhoudHash"]
                            and oude_hash != gewenst["ggmInhoudHash"])

    # --- extension (alleen onze eigen sleutels aanraken) ---
    if not ext:
        waarden = {k: v for k, v in gewenst.items() if v}
        if waarden:
            ops.append({"op": "add", "path": "/extension", "value": waarden})
    else:
        for k, v in gewenst.items():
            if v and ext.get(k) != v:
                ops.append({"op": "add", "path": f"/extension/{k}", "value": v})
            elif not v and k in ext and k in GGM_EXTENSION_KEYS and k != "ggmEersteRelease":
                ops.append({"op": "remove", "path": f"/extension/{k}"})

    # --- GEMMA-reference ---
    gemma = item.get("gemma") or {}
    url = gemma.get("url")
    refs = list(term.get("references") or [])
    eigen = [r for r in refs if (r.get("name") or "").startswith(GEMMA_REFERENCE_PREFIX)]
    overig = [r for r in refs if r not in eigen]
    gewenste_refs = overig[:]
    if url:
        gewenste_refs.append({
            "name": f"{GEMMA_REFERENCE_PREFIX}{gemma.get('naam') or gemma.get('type') or 'bedrijfsobject'}",
            "endpoint": url,
        })
    if [(r.get("name"), r.get("endpoint")) for r in gewenste_refs] != \
       [(r.get("name"), r.get("endpoint")) for r in refs]:
        ops.append({"op": "add", "path": "/references", "value": gewenste_refs})

    # --- synoniemen (alleen toevoegen; handmatig toegevoegde blijven staan) ---
    huidig = list(term.get("synonyms") or [])
    nieuw = [s for s in (item.get("synoniemen") or []) if s not in huidig]
    if nieuw:
        ops.append({"op": "add", "path": "/synonyms", "value": huidig + nieuw})

    if not ops:
        return "", term, inhoud_gewijzigd

    r = _patch(session, term["id"], ops)
    if not r.ok:
        return f" + FOUT bij GGM-metadata {r.status_code}: {r.text}", term, inhoud_gewijzigd
    bijgewerkt = r.json()
    bijgewerkt.setdefault("parent", term.get("parent"))
    for k in ("relatedTerms", "domains", "tags"):
        bijgewerkt.setdefault(k, term.get(k))
    delen = []
    if any(o["path"].startswith("/extension") for o in ops):
        delen.append("herkomst")
    if any(o["path"] == "/references" for o in ops):
        delen.append("GEMMA-link")
    if any(o["path"] == "/synonyms" for o in ops):
        delen.append("synoniemen")
    suffix = " + " + ", ".join(delen) + " bijgewerkt"
    if inhoud_gewijzigd:
        suffix += " [INHOUD GEWIJZIGD in GGM]"
    return suffix, bijgewerkt, inhoud_gewijzigd


# ==============================================================================
# Omschrijvingen: GGM volgen zonder lokale aanpassingen te overschrijven
# ==============================================================================

OMSCHRIJVING_STANDEN = ("behouden", "ggm-volgen", "overschrijven")


def _norm(tekst):
    """Vergelijkingsvorm van een omschrijving. OpenMetadata slaat '<' en '>'
    op als '&lt;' en '&gt;' (gezien op 2.1.0, bijv. 'Toegestane waarden: < 10
    jaar'); zonder unescape zou zo'n omschrijving na elke lading als lokaal
    aangepast tellen."""
    return " ".join(html.unescape(tekst or "").split())


def omschrijving_hash(tekst):
    """Vingerafdruk van een omschrijving (witruimte genormaliseerd, zodat
    opmaakverschillen van OpenMetadata niet als lokale aanpassing tellen)."""
    return "sha256:" + hashlib.sha256(_norm(tekst).encode("utf-8")).hexdigest()[:16]


class OmschrijvingBeleid:
    """Hoe de loader omgaat met de omschrijving van een bestaande term.

    behouden:      nooit bijwerken (gedrag t/m v1.2.0 zonder --forceer-omschrijving).
    ggm-volgen:    bijwerken naar het GGM, tenzij de omschrijving lokaal is
                   aangepast. Een lokaal aangepaste omschrijving blijft staan; is
                   de GGM-omschrijving sindsdien gewijzigd, dan komt de term in
                   het runrapport (omschrijving_lokaal_ggm_gewijzigd), zodat de
                   gemeente kan kiezen of zij de nieuwe tekst overneemt.
    overschrijven: altijd bijwerken (= --forceer-omschrijving); overschreven
                   lokale aanpassingen komen in het runrapport.

    Lokaal aangepast: de huidige omschrijving wijkt af van ggmOmschrijvingHash
    (de GGM-omschrijving bij de vorige lading). Ontbreekt die property nog
    (catalogi geladen met v1.2.0 of eerder), dan bepaalt de versiegeschiedenis
    het: wie heeft de omschrijving het laatst gewijzigd? Een pipeline-account
    (het account van de sessie plus --pipeline-accounts) telt als GGM, ieder
    ander account als lokale aanpassing."""

    def __init__(self, modus, pipeline_accounts=()):
        if modus not in OMSCHRIJVING_STANDEN:
            raise ValueError(f"onbekende stand '{modus}'")
        self.modus = modus
        self.accounts = {a.strip() for a in pipeline_accounts if a and a.strip()}
        self.historie_opgevraagd = 0

    def voeg_sessie_account_toe(self, session):
        r = session.get(f"{session.base_url}/api/v1/users/loggedInUser")
        if r.ok and r.json().get("name"):
            naam = r.json()["name"]
            self.accounts.add(naam)
            return naam
        return None

    def omschrijving_historie(self, session, term):
        """Uit de versiegeschiedenis van de term:
          schrijver:     account dat de omschrijving het laatst heeft gezet (de
                         nieuwste versie waarin 'description' wijzigde, anders de
                         aanmaakversie); None als de geschiedenis ontbreekt;
          vorige_ggm:    de omschrijving zoals een pipeline-account die het
                         laatst schreef (de vorige GGM-tekst); None als onbekend."""
        self.historie_opgevraagd += 1
        r = session.get(f"{session.base_url}/api/v1/glossaryTerms/{term['id']}/versions")
        if not r.ok:
            return None, None
        versies = [json.loads(v) if isinstance(v, str) else v for v in (r.json().get("versions") or [])]
        if not versies:
            return None, None
        versies.sort(key=lambda v: float(v.get("version") or 0), reverse=True)
        zetters = []
        for i, v in enumerate(versies):
            cd = v.get("changeDescription") or {}
            velden = {f.get("name") for k in ("fieldsAdded", "fieldsUpdated", "fieldsDeleted")
                      for f in (cd.get(k) or [])}
            if "description" in velden or i == len(versies) - 1:
                zetters.append(v)
        schrijver = zetters[0].get("updatedBy")
        vorige_ggm = next((v.get("description") for v in zetters if v.get("updatedBy") in self.accounts), None)
        return schrijver, vorige_ggm


def verwerk_omschrijving(session, term, nieuwe, beleid, rapport, own_fqn, item, pakket=None):
    """Bepaal en voer uit wat er met de omschrijving van een bestaande term
    gebeurt. Retourneert (statussuffix, hash voor ggmOmschrijvingHash of None
    om de bestaande waarde te laten staan)."""
    huidig = term.get("description")
    ext = term.get("extension") or {}
    opgeslagen = ext.get("ggmOmschrijvingHash")
    h_nieuw = omschrijving_hash(nieuwe)

    if _norm(huidig) == _norm(nieuwe):
        return "", h_nieuw
    if beleid.modus == "behouden":
        return "", None

    vorige_ggm = None
    if opgeslagen:
        lokaal = omschrijving_hash(huidig) != opgeslagen
        ggm_gewijzigd = h_nieuw != opgeslagen
    else:
        # Eerste lading met deze versie: de versiegeschiedenis beslist
        schrijver, vorige_ggm = beleid.omschrijving_historie(session, term)
        lokaal = schrijver is None or schrijver not in beleid.accounts
        ggm_gewijzigd = vorige_ggm is None or _norm(vorige_ggm) != _norm(nieuwe)

    if lokaal and ggm_gewijzigd and opgeslagen:
        # Alleen voor de melding: de vorige GGM-tekst uit de geschiedenis
        _, vorige_ggm = beleid.omschrijving_historie(session, term)
    melding = {"ea_id": item.get("ea_id"), "fqn": own_fqn, "pakket": " > ".join(pakket or item.get("pad") or []),
               "release_vorige": ext.get("ggmRelease"), "lokaal": huidig, "ggm_vorige": vorige_ggm,
               "ggm_nieuw": nieuwe}

    if lokaal and beleid.modus == "ggm-volgen":
        if ggm_gewijzigd:
            rapport["omschrijving_lokaal_ggm_gewijzigd"].append(melding)
            return " + omschrijving lokaal aangepast, GGM gewijzigd (zie runrapport)", h_nieuw
        rapport["omschrijving_lokaal_behouden"].append(own_fqn)
        # De GGM-tekst vastleggen, zodat een volgende lading de geschiedenis
        # niet opnieuw opvraagt en een latere GGM-wijziging wel wordt gemeld
        return "", h_nieuw

    patch = [{"op": "replace" if huidig is not None else "add", "path": "/description", "value": nieuwe}]
    r = _patch(session, term["id"], patch)
    if not r.ok:
        return f" + FOUT bij omschrijving-update {r.status_code}: {r.text[:300]}", None
    if lokaal:
        rapport["omschrijving_lokaal_overschreven"].append(melding)
    else:
        rapport["omschrijving_bijgewerkt"].append(own_fqn)
    return " + omschrijving bijgewerkt", h_nieuw
