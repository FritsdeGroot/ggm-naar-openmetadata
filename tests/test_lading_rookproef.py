"""Rookproef: de hele lading (main) tegen de nagebootste OpenMetadata, met een
klein GGM waarin de drie gevallen uit de testlading van GGM 3.0.0 zitten:
  #22 Geo-object (botst met Geo-Object, dat IMGeo-object wordt) en
      Verkeerslicht (oude term verweesd);
  #21 Pomp model -> Installatie modelnaam (verplaatst, zelfde EAID);
  #23 Vordering (verweesd objecttype met attribuut) en de oude Verkeerslicht.
Daarna een tweede lading: die mag niets schrijven.

Draaien vanuit de hoofdmap van de repo:  python3 -m unittest discover -s tests -v
"""
import contextlib
import glob
import io
import json
import os
import sys
import tempfile
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
sys.path.insert(0, HIER)

from fake_om import FakeOM, Antwoord  # noqa: E402
import ggm_objecttypen_naar_openmetadata as loader  # noqa: E402
from om_ggm_metadata import CUSTOM_PROPERTIES  # noqa: E402

loader.VERPLAATS_INTERVAL = 0
SCHRIJVEN = ("POST", "PATCH", "PUT", "DELETE")


class FakeOMVolledig(FakeOM):
    """Plus de endpoints die main() verder gebruikt (classificatie, tags,
    domeinen, custom properties); die bestaan hier al."""

    def get(self, url, params=None):
        pad = url.replace(self.base_url, "")
        if pad.startswith(("/api/v1/classifications/name/", "/api/v1/tags/name/", "/api/v1/domains/name/")):
            naam = pad.split("/")[-1]
            self.aanroepen.append(("GET", pad))
            return Antwoord(200, {"id": f"id-{naam}", "name": naam.split(".")[-1], "fullyQualifiedName": naam})
        if pad == "/api/v1/metadata/types/name/glossaryTerm":
            self.aanroepen.append(("GET", pad))
            return Antwoord(200, {"id": "type-glossaryTerm", "customProperties": [
                {"name": n, "description": d} for n, _, d in CUSTOM_PROPERTIES]})
        if pad == "/api/v1/metadata/types":
            self.aanroepen.append(("GET", pad))
            return Antwoord(200, {"data": [{"name": "string", "id": "s"}, {"name": "markdown", "id": "m"}]})
        return super().get(url, params)


def obj(naam, ea_id, attrs=()):
    return {"naam": naam, "pad": ["8 Openbare Ruimte", "Model IMBOR"], "domein": "Openbare ruimte",
            "ea_id": ea_id, "definitie": f"Definitie van {naam}",
            "attributen": [{"naam": a, "type": "CharacterString"} for a, _ in attrs]}


# Bron GGM "3.0.0" (Geo-object staat vóór IMGeo-object, zoals in de echte run)
BRON = [
    obj("Geo-object", "EAID_GEO_IMBOR"),
    obj("IMGeo-object", "EAID_GEO_BOR", [("geometrie", "EAID_GEO_BOR_A")]),
    obj("Installatie", "EAID_INST", [("modelnaam", "EAID_MODEL")]),
    obj("Pomp", "EAID_POMP"),
    obj("Verkeerslicht", "EAID_VL_NIEUW", [("lensdiameter", "EAID_VL_NIEUW_A")]),
]


def schrijf_bron(map_):
    attrs = [{"naam": o["naam"], "pad": o["pad"],
              "attributen": [{"naam": a, "ea_id": e, "type": "CharacterString", "definitie": f"Def {a}"}
                             for a, e in ([("geometrie", "EAID_GEO_BOR_A")] if o["naam"] == "IMGeo-object" else
                                          [("modelnaam", "EAID_MODEL")] if o["naam"] == "Installatie" else
                                          [("lensdiameter", "EAID_VL_NIEUW_A")] if o["naam"] == "Verkeerslicht"
                                          else [])]}
             for o in BRON]
    for naam, inhoud in (("ggm_objecttypen.json", BRON), ("ggm_attributen.json", attrs),
                         ("ggm_pad_naar_domain.json", {}), ("ggm_naam_disambiguatie.json", {})):
        with open(os.path.join(map_, naam), "w", encoding="utf-8") as f:
            json.dump(inhoud, f)


def catalogus_251():
    """Catalogus zoals na GGM 2.5.1."""
    om = FakeOMVolledig()
    om.maak("Geo-Object", ea_id="EAID_GEO_BOR")
    om.maak("Geo-Object geometrie", parent_naam="Geo-Object", ea_id="EAID_GEO_BOR_A")
    om.maak("Geo-Object oudVeld", parent_naam="Geo-Object", ea_id="EAID_GEO_BOR_OUD")   # verweesd in 3.0.0
    om.maak("Installatie", ea_id="EAID_INST")
    om.maak("Pomp", ea_id="EAID_POMP")
    om.maak("Pomp model", parent_naam="Pomp", ea_id="EAID_MODEL")
    om.maak("Verkeerslicht", ea_id="EAID_VL_OUD")
    om.maak("Verkeerslicht lensdiameter", parent_naam="Verkeerslicht", ea_id="EAID_VL_OUD_A")
    om.maak("Vordering", ea_id="EAID_VORD")
    om.maak("Vordering bedragBTW", parent_naam="Vordering", ea_id="EAID_VORD_BTW")
    om.maak("Lokale term")
    return om


def draai(om, map_, *extra):
    argv = ["loader", "--data", f"{map_}/ggm_objecttypen.json", "--mapping", f"{map_}/ggm_pad_naar_domain.json",
            "--namen", f"{map_}/ggm_naam_disambiguatie.json", "--attributen", f"{map_}/ggm_attributen.json",
            "--release", "v3.0.0", "--alle", "--met-attributen", *extra]
    oud_argv, oud_sessie, oud_instr = sys.argv, loader.get_session, loader.instrumenteer_sessie
    sys.argv, loader.get_session, loader.instrumenteer_sessie = argv, (lambda: om), (lambda s, v: s)
    uitvoer = io.StringIO()
    try:
        with contextlib.redirect_stdout(uitvoer):
            loader.main()
    finally:
        sys.argv, loader.get_session, loader.instrumenteer_sessie = oud_argv, oud_sessie, oud_instr
    rapporten = sorted(glob.glob(os.path.join(map_, "run_ggm_metadata_*.json")))
    with open(rapporten[-1], encoding="utf-8") as f:
        rapport = json.load(f)
    for r in rapporten:
        os.remove(r)
    return rapport, uitvoer.getvalue()


class RookproefTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        schrijf_bron(self.tmp.name)
        self.oud_cwd = os.getcwd()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.oud_cwd)
        self.tmp.cleanup()

    def test_demo_verwijderen(self):
        om = catalogus_251()
        rapport, uitvoer = draai(om, self.tmp.name, "--verweesd", "verwijderen")
        self.assertEqual(rapport["fouten"], [], uitvoer)
        self.assertEqual(rapport["niet_verwerkt"], [])
        # #22
        self.assertEqual(om.op_naam("Geo-object")["extension"]["ggmEaId"], "EAID_GEO_IMBOR")
        self.assertEqual(om.op_naam("IMGeo-object")["extension"]["ggmEaId"], "EAID_GEO_BOR")
        self.assertIsNotNone(om.op_naam("IMGeo-object geometrie"))
        self.assertEqual(om.op_naam("Verkeerslicht")["extension"]["ggmEaId"], "EAID_VL_NIEUW")
        self.assertIsNotNone(om.op_naam("Verkeerslicht lensdiameter"))
        # #21
        self.assertEqual(om.op_naam("Installatie modelnaam")["extension"]["ggmEaId"], "EAID_MODEL")
        self.assertEqual(len(rapport["verplaatst"]), 1)
        # #23: Vordering en de oude Verkeerslicht (nu '(vervallen)') zijn weg
        for naam in ("Vordering", "Vordering bedragBTW", "Verkeerslicht (vervallen)",
                     "Verkeerslicht (vervallen) lensdiameter"):
            self.assertIsNone(om.op_naam(naam), naam)
        self.assertIsNotNone(om.op_naam("Lokale term"))
        self.assertEqual(len(rapport["verweesd"]), 5)

        # Tweede lading: niets te doen
        om.aanroepen.clear()
        rapport2, uitvoer2 = draai(om, self.tmp.name, "--verweesd", "verwijderen")
        schrijf = [a for a in om.aanroepen if a[0] in SCHRIJVEN]
        self.assertEqual(schrijf, [], uitvoer2)
        self.assertEqual(rapport2["fouten"], [])
        self.assertEqual(rapport2["verweesd"], [])

    def test_gemeente_deprecated_in_servicewindow(self):
        om = catalogus_251()
        om.workflow = "opgeschort"
        rapport, uitvoer = draai(om, self.tmp.name)            # standaard: --verweesd deprecated
        self.assertEqual(rapport["fouten"], [], uitvoer)
        self.assertEqual(len(rapport["verweesd_deprecated"]), 5)
        self.assertEqual(om.op_naam("Vordering")["entityStatus"], "Deprecated")
        self.assertEqual(om.op_naam("Verkeerslicht (vervallen)")["entityStatus"], "Deprecated")
        self.assertEqual(om.op_naam("Installatie modelnaam")["entityStatus"], "Approved")

        # Tweede lading na het servicewindow (workflow weer actief): niets schrijven.
        # Verweesde attributen van een hernoemd objecttype (Geo-Object -> IMGeo-object)
        # mogen niet door de correctie-pass 'oude stijl' worden hernoemd; dat zou in
        # OpenMetadata 2.1 via de workflow hun status terugzetten naar Approved.
        om.workflow = "actief"
        om.aanroepen.clear()
        rapport2, uitvoer2 = draai(om, self.tmp.name)
        self.assertEqual([a for a in om.aanroepen if a[0] in SCHRIJVEN], [], uitvoer2)
        self.assertEqual(rapport2["verweesd_niet_gemarkeerd"], [])
        self.assertIsNotNone(om.op_naam("Geo-Object oudVeld"))

    def test_workflow_actief_met_reviewers_stopt_vooraf(self):
        om = catalogus_251()
        om.reviewers = ["gegevensbeheer"]
        with self.assertRaises(SystemExit) as e:
            draai(om, self.tmp.name)
        self.assertIn("GESTOPT", str(e.exception))
        self.assertFalse([a for a in om.aanroepen if a[0] in SCHRIJVEN])

    def test_workflow_actief_zonder_reviewers_laadt_maar_markeert_niet(self):
        om = catalogus_251()
        rapport, uitvoer = draai(om, self.tmp.name)
        self.assertEqual(rapport["fouten"], [], uitvoer)
        self.assertEqual(len(rapport["verweesd_niet_gemarkeerd"]), 5)
        self.assertIn("NIET op Deprecated", uitvoer)
        self.assertEqual(om.op_naam("Vordering")["entityStatus"], "Approved")


if __name__ == "__main__":
    unittest.main()
