"""Tests voor issue #23: verweesde termen (Deprecated of verwijderen) en de
goedkeuringsworkflow van OpenMetadata 2.1.

Draaien vanuit de hoofdmap van de repo:  python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
sys.path.insert(0, HIER)

from fake_om import FakeOM  # noqa: E402
from om_ggm_verweesd import workflow_status, glossary_reviewers, verwerk_verweesd, verweesde_termen  # noqa: E402
from test_naamconflict import index_voor  # noqa: E402


def catalogus():
    """Na een lading van 3.0.0: Boom met een geldig en een verweesd attribuut,
    het verweesde objecttype Vordering met twee attributen, Kunstwerk (geldig)
    met één levend en één verweesd attribuut, en een lokale term zonder EAID."""
    om = FakeOM()
    om.maak("Boom", ea_id="EAID_BOOM")
    om.maak("Boom boomgrootte", parent_naam="Boom", ea_id="EAID_BOOM_GROOTTE")
    om.maak("Boom stamdiameter", parent_naam="Boom", ea_id="EAID_BOOM_STAM")          # verweesd
    om.maak("Vordering", ea_id="EAID_VORD")                                            # verweesd
    om.maak("Vordering bedragBTW", parent_naam="Vordering", ea_id="EAID_VORD_BTW")     # verweesd
    om.maak("Vordering datumAanmaak", parent_naam="Vordering", ea_id="EAID_VORD_DAT")  # verweesd
    om.maak("Lokale term")                                                             # geen EAID
    bron = {"EAID_BOOM": "Boom", "EAID_BOOM_GROOTTE": "Boom boomgrootte"}
    return om, index_voor(om, bron)


def objecttype_met_levend_attribuut(om):
    """Een verweesd objecttype dat nog een attribuut heeft dat WEL in het GGM staat
    (bijv. omdat het verplaatsen daarvan mislukte)."""
    om.maak("Pomp", ea_id="EAID_POMP")                                                 # verweesd
    om.maak("Pomp serienummer", parent_naam="Pomp", ea_id="EAID_SERIE")               # levend
    om.maak("Pomp model", parent_naam="Pomp", ea_id="EAID_POMP_MODEL")                # verweesd
    bron = {"EAID_BOOM": "Boom", "EAID_BOOM_GROOTTE": "Boom boomgrootte", "EAID_SERIE": "Pomp serienummer"}
    return index_voor(om, bron)


class WorkflowTest(unittest.TestCase):

    def test_workflow_status(self):
        om = FakeOM()
        self.assertEqual(workflow_status(om), "actief")
        om.workflow = "opgeschort"
        self.assertEqual(workflow_status(om), "opgeschort")
        om.workflow = None
        self.assertEqual(workflow_status(om), "afwezig")

    def test_reviewers(self):
        om = FakeOM()
        self.assertEqual(glossary_reviewers(om, "GGM_Objecttypen"), [])
        om.reviewers = ["gegevensbeheer"]
        self.assertEqual(glossary_reviewers(om, "GGM_Objecttypen"), ["gegevensbeheer"])


class VerweesdTest(unittest.TestCase):

    def test_verweesde_termen(self):
        om, idx = catalogus()
        namen = sorted(t["name"] for t in verweesde_termen(idx))
        self.assertEqual(namen, ["Boom stamdiameter", "Vordering", "Vordering bedragBTW", "Vordering datumAanmaak"])

    def test_laten_doet_niets(self):
        om, idx = catalogus()
        rapport = {}
        verwerk_verweesd(om, idx, "laten", "opgeschort", rapport)
        self.assertFalse([a for a in om.aanroepen if a[0] in ("PATCH", "DELETE")])

    def test_deprecated_met_workflow_opgeschort(self):
        om, idx = catalogus()
        om.workflow = "opgeschort"
        rapport = {}
        verwerk_verweesd(om, idx, "deprecated", "opgeschort", rapport)
        self.assertEqual(len(rapport["verweesd_deprecated"]), 4)
        self.assertEqual(om.op_naam("Boom stamdiameter")["entityStatus"], "Deprecated")
        self.assertEqual(om.op_naam("Vordering")["entityStatus"], "Deprecated")
        self.assertEqual(om.op_naam("Boom boomgrootte")["entityStatus"], "Approved")
        self.assertEqual(om.op_naam("Lokale term")["entityStatus"], "Approved")
        # Tweede keer: niets meer te doen
        om.aanroepen.clear()
        rapport2 = {}
        verwerk_verweesd(om, idx, "deprecated", "opgeschort", rapport2)
        self.assertEqual(len(rapport2["verweesd_al_deprecated"]), 4)
        self.assertFalse([a for a in om.aanroepen if a[0] == "PATCH"])

    def test_deprecated_met_workflow_actief_wijzigt_niets(self):
        om, idx = catalogus()
        rapport = {}
        samenvatting = verwerk_verweesd(om, idx, "deprecated", "actief", rapport)
        self.assertIn("NIET op Deprecated", samenvatting)
        self.assertEqual(len(rapport["verweesd_niet_gemarkeerd"]), 4)
        self.assertFalse([a for a in om.aanroepen if a[0] == "PATCH"])

    def test_al_deprecated_met_workflow_actief_geeft_geen_melding(self):
        # Tweede lading na het servicewindow: workflow weer actief, alles al Deprecated
        om, idx = catalogus()
        om.workflow = "opgeschort"
        verwerk_verweesd(om, idx, "deprecated", "opgeschort", {})
        om.workflow = "actief"
        om.aanroepen.clear()
        rapport = {}
        samenvatting = verwerk_verweesd(om, idx, "deprecated", "actief", rapport)
        self.assertNotIn("NIET", samenvatting)
        self.assertEqual(rapport["verweesd_niet_gemarkeerd"], [])
        self.assertEqual(len(rapport["verweesd_al_deprecated"]), 4)
        self.assertFalse([a for a in om.aanroepen if a[0] == "PATCH"])

    def test_verwijderen_is_hard_delete_en_naam_wordt_vrij(self):
        om, idx = catalogus()
        rapport = {}
        verwerk_verweesd(om, idx, "verwijderen", "actief", rapport)
        for naam in ("Boom stamdiameter", "Vordering", "Vordering bedragBTW", "Vordering datumAanmaak"):
            self.assertIsNone(om.op_naam(naam), naam)
        for naam in ("Boom", "Boom boomgrootte", "Lokale term"):
            self.assertIsNotNone(om.op_naam(naam), naam)
        # Vordering één keer recursief, Boom stamdiameter los
        self.assertEqual(len([a for a in om.aanroepen if a[0] == "DELETE"]), 2)
        self.assertEqual(sorted(x["attributen"] for x in rapport["verweesd_verwijderd"]), [0, 2])
        # Naam is vrij (hard delete)
        self.assertEqual(om.post(f"{om.base_url}/api/v1/glossaryTerms",
                                 json={"name": "Vordering", "glossary": "GGM_Objecttypen"}).status_code, 201)
        self.assertEqual(verweesde_termen(idx), [])

    def test_verwijderen_laat_objecttype_met_levend_attribuut_staan(self):
        om, _ = catalogus()
        idx = objecttype_met_levend_attribuut(om)
        rapport = {}
        verwerk_verweesd(om, idx, "verwijderen", "actief", rapport)
        self.assertIsNotNone(om.op_naam("Pomp"))
        self.assertIsNotNone(om.op_naam("Pomp serienummer"))
        self.assertIsNone(om.op_naam("Pomp model"))   # verweesd attribuut wel los verwijderd
        self.assertTrue(any("Pomp" == x["fqn"].split(".")[-1] for x in rapport["verweesd_niet_verwijderd"]))


if __name__ == "__main__":
    unittest.main()
