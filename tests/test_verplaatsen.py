"""Tests voor issue #21: attribuut dat in het GGM naar een ander objecttype is verplaatst.

Scenario uit de testlading van GGM 3.0.0: 'Pomp model' (EAID_2ebf6b45…) staat
in 3.0.0 onder Installatie als 'modelnaam'. Verwacht: dezelfde term (zelfde id
en ggmEaId) wordt verplaatst met moveAsync en hernoemd naar
'Installatie modelnaam'.

Draaien vanuit de hoofdmap van de repo:  python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
sys.path.insert(0, HIER)

from fake_om import FakeOM  # noqa: E402
import ggm_objecttypen_naar_openmetadata as loader  # noqa: E402
from test_naamconflict import nieuw_rapport, index_voor, attribuut  # noqa: E402

loader.VERPLAATS_INTERVAL = 0  # niet echt wachten in tests


class VerplaatsenTest(unittest.TestCase):

    def opbouw(self):
        om = FakeOM()
        om.maak("Pomp", ea_id="EAID_POMP")
        om.maak("Installatie", ea_id="EAID_INST")
        oud = om.maak("Pomp model", parent_naam="Pomp", ea_id="EAID_MODEL", description="Type: AN50")
        bron = {"EAID_POMP": "Pomp", "EAID_INST": "Installatie", "EAID_MODEL": "Installatie modelnaam"}
        return om, oud, index_voor(om, bron), nieuw_rapport()

    def test_verplaatsen_en_hernoemen_met_behoud_van_id(self):
        om, oud, idx, rapport = self.opbouw()
        fqn, status = attribuut(om, idx, rapport, "Installatie", "modelnaam", "EAID_MODEL")

        self.assertFalse(status.startswith("FOUT"), status)
        self.assertIn("verplaatst", status)
        self.assertIn("hernoemd via EAID", status)
        nieuw = om.op_naam("Installatie modelnaam")
        self.assertIsNotNone(nieuw)
        self.assertEqual(nieuw["id"], oud["id"])
        self.assertEqual(nieuw["extension"]["ggmEaId"], "EAID_MODEL")
        self.assertEqual(nieuw["parent"]["name"], "Installatie")
        self.assertEqual(nieuw["fullyQualifiedName"], "GGM_Objecttypen.Installatie.Installatie modelnaam")
        self.assertEqual(fqn, nieuw["fullyQualifiedName"])
        self.assertIsNone(om.op_naam("Pomp model"))
        self.assertEqual(len(rapport["verplaatst"]), 1)
        self.assertEqual(rapport["verplaatst"][0]["van"], "GGM_Objecttypen.Pomp.Pomp model")
        self.assertEqual(rapport["verplaatsen_mislukt"], [])
        # De omschrijving wordt daarna bijgewerkt zoals bij elke wijziging
        self.assertEqual(nieuw["description"], "Omschrijving van modelnaam")

    def test_tweede_lading_doet_niets(self):
        om, oud, idx, rapport = self.opbouw()
        attribuut(om, idx, rapport, "Installatie", "modelnaam", "EAID_MODEL")
        om.aanroepen.clear()
        _, status = attribuut(om, idx, nieuw_rapport(), "Installatie", "modelnaam", "EAID_MODEL")
        self.assertTrue(status.startswith("bestaat al"), status)
        self.assertNotIn("verplaatst", status)
        self.assertFalse([a for a in om.aanroepen if a[0] in ("PUT", "PATCH", "POST")], om.aanroepen)

    def test_verplaatsing_niet_doorgevoerd_geeft_fout(self):
        om, oud, idx, rapport = self.opbouw()
        om.move_vertraging = 10 ** 6
        oude_timeout = loader.VERPLAATS_TIMEOUT
        loader.VERPLAATS_TIMEOUT = 0
        try:
            _, status = attribuut(om, idx, rapport, "Installatie", "modelnaam", "EAID_MODEL")
        finally:
            loader.VERPLAATS_TIMEOUT = oude_timeout
        self.assertTrue(status.startswith("FOUT bij verplaatsen"), status)
        self.assertEqual(len(rapport["verplaatsen_mislukt"]), 1)
        self.assertIsNotNone(om.op_naam("Pomp model"))   # niet hernoemd
        self.assertEqual(rapport["verplaatst"], [])


if __name__ == "__main__":
    unittest.main()
