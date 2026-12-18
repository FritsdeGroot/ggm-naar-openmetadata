"""Tests voor issue #22: naamconflict bij een nieuw objecttype.

Scenario's uit de testlading van GGM 3.0.0 (16/17-12-2026):
  - Verkeerslicht: de oude term (Beheer Openbare Ruimte) is verweesd; het
    nieuwe Verkeerslicht (IMBOR) moet kunnen worden aangemaakt.
  - Geo-object: 'Geo-Object' staat nog in het GGM, maar heet in 3.0.0
    'IMGeo-object'; het nieuwe 'Geo-object' botst hoofdletterongevoelig.
  - Een soft-verwijderde term houdt zijn naam bezet.
  - Een echt conflict blijft een fout.

Draaien vanuit de hoofdmap van de repo:  python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
sys.path.insert(0, HIER)

from fake_om import FakeOM  # noqa: E402
from om_ggm_metadata import TermIndex, OmschrijvingBeleid  # noqa: E402
import ggm_objecttypen_naar_openmetadata as loader  # noqa: E402

G = "GGM_Objecttypen"


def nieuw_rapport():
    return {"hernoemd_via_eaid": [], "eaid_hersteld": [], "inhoud_gewijzigd": [], "eaid_conflicten": [],
            "hernoemen_mislukt": [], "naam_vrijgemaakt": [], "verplaatst": [], "fouten": [],
            "attributen_overgeslagen": [], "omschrijvingen": "ggm-volgen", "omschrijving_bijgewerkt": [],
            "omschrijving_lokaal_ggm_gewijzigd": [], "omschrijving_lokaal_behouden": [],
            "omschrijving_lokaal_overschreven": [], "verplaatsen_mislukt": [], "_geziene_eaids": set()}


def index_voor(om, bron):
    """bron: {ea_id: gewenste termnaam} volgens de 'nieuwe' GGM-release."""
    levend = om.get(f"{om.base_url}/api/v1/glossaryTerms", params={"include": "non-deleted"}).json()["data"]
    weg = om.get(f"{om.base_url}/api/v1/glossaryTerms", params={"include": "deleted"}).json()["data"]
    idx = TermIndex(levend, bron_eaids=set(bron), gewenste_naam=bron)
    idx.voeg_verwijderd_toe(weg)
    return idx


def objecttype(om, idx, rapport, naam, ea_id):
    return loader.get_or_create_term(
        om, G, naam, f"Omschrijving van {naam}", beleid=OmschrijvingBeleid("ggm-volgen", ["pipeline"]),
        ggm_item={"ea_id": ea_id}, index=idx, release="v3.0.0", rapport=rapport)


def attribuut(om, idx, rapport, parent_naam, attr, ea_id):
    parent = om.op_naam(parent_naam)
    return loader.get_or_create_attribute_term(
        om, G, parent["fullyQualifiedName"], parent_naam, attr, f"Omschrijving van {attr}",
        beleid=OmschrijvingBeleid("ggm-volgen", ["pipeline"]), ggm_item={"ea_id": ea_id}, index=idx,
        release="v3.0.0", rapport=rapport, parent_id=parent["id"])


class NaamconflictTest(unittest.TestCase):

    def test_verkeerslicht_verweesde_term_wordt_vrijgemaakt(self):
        om = FakeOM()
        om.maak("Verkeerslicht", ea_id="EAID_OUD")
        om.maak("Verkeerslicht lensdiameter", parent_naam="Verkeerslicht", ea_id="EAID_OUD_A")
        bron = {"EAID_NIEUW": "Verkeerslicht", "EAID_NIEUW_A": "Verkeerslicht lensdiameter"}
        idx, rapport = index_voor(om, bron), nieuw_rapport()

        fqn, status, _ = objecttype(om, idx, rapport, "Verkeerslicht", "EAID_NIEUW")
        self.assertTrue(status.startswith("aangemaakt"), status)
        self.assertIn("naam vrijgemaakt", status)
        self.assertEqual(fqn, f"{G}.Verkeerslicht")
        self.assertIsNotNone(om.op_naam("Verkeerslicht (vervallen)"))
        self.assertIsNotNone(om.op_naam("Verkeerslicht (vervallen) lensdiameter"))
        self.assertEqual(om.op_naam("Verkeerslicht")["extension"]["ggmEaId"], "EAID_NIEUW")

        _, status = attribuut(om, idx, rapport, "Verkeerslicht", "lensdiameter", "EAID_NIEUW_A")
        self.assertTrue(status.startswith("aangemaakt"), status)
        self.assertEqual(om.op_naam("Verkeerslicht lensdiameter")["parent"]["name"], "Verkeerslicht")
        self.assertEqual(rapport["eaid_conflicten"], [])
        self.assertEqual(len(rapport["naam_vrijgemaakt"]), 2)

    def test_geo_object_wordt_vooraf_hernoemd(self):
        om = FakeOM()
        om.maak("Geo-Object", ea_id="EAID_GEO_BOR")
        om.maak("Geo-Object geometrie", parent_naam="Geo-Object", ea_id="EAID_GEO_BOR_A")
        bron = {"EAID_GEO_BOR": "IMGeo-object", "EAID_GEO_BOR_A": "IMGeo-object geometrie",
                "EAID_GEO_IMBOR": "Geo-object"}
        idx, rapport = index_voor(om, bron), nieuw_rapport()

        # Het nieuwe IMBOR-supertype komt eerder in de run dan IMGeo-object
        fqn, status, _ = objecttype(om, idx, rapport, "Geo-object", "EAID_GEO_IMBOR")
        self.assertTrue(status.startswith("aangemaakt"), status)
        self.assertIn("vooraf hernoemd", status)
        self.assertEqual(om.op_naam("IMGeo-object")["extension"]["ggmEaId"], "EAID_GEO_BOR")
        self.assertEqual(om.op_naam("Geo-object")["extension"]["ggmEaId"], "EAID_GEO_IMBOR")

        # Later in de run: IMGeo-object zelf, daarna zijn attribuut
        _, status, _ = objecttype(om, idx, rapport, "IMGeo-object", "EAID_GEO_BOR")
        self.assertTrue(status.startswith("bestaat al"), status)
        self.assertNotIn("hernoemd", status)
        _, status = attribuut(om, idx, rapport, "IMGeo-object", "geometrie", "EAID_GEO_BOR_A")
        self.assertIn("hernoemd via EAID", status)
        self.assertEqual(om.op_naam("IMGeo-object geometrie")["parent"]["name"], "IMGeo-object")
        self.assertEqual(rapport["eaid_conflicten"], [])
        self.assertTrue(any(h.get("vooraf") for h in rapport["hernoemd_via_eaid"]))

    def test_echt_conflict_blijft_fout(self):
        om = FakeOM()
        om.maak("Gebouw", ea_id="EAID_A")
        bron = {"EAID_A": "Gebouw", "EAID_B": "gebouw"}
        idx, rapport = index_voor(om, bron), nieuw_rapport()

        _, status, _ = objecttype(om, idx, rapport, "gebouw", "EAID_B")
        self.assertTrue(status.startswith("FOUT"), status)
        self.assertEqual(len(rapport["eaid_conflicten"]), 1)
        self.assertNotIn(("POST", "/api/v1/glossaryTerms"), om.aanroepen)
        self.assertEqual(om.op_naam("Gebouw")["extension"]["ggmEaId"], "EAID_A")

    def test_soft_verwijderde_term_houdt_naam_bezet(self):
        om = FakeOM()
        om.maak("Vordering", ea_id="EAID_OUD", deleted=True)
        bron = {"EAID_NIEUW": "Vordering"}
        idx, rapport = index_voor(om, bron), nieuw_rapport()

        _, status, _ = objecttype(om, idx, rapport, "Vordering", "EAID_NIEUW")
        self.assertTrue(status.startswith("FOUT"), status)
        self.assertIn("soft delete", status)
        self.assertNotIn(("POST", "/api/v1/glossaryTerms"), om.aanroepen)

    def test_alleen_hoofdletters_anders_hernoemt_zichzelf(self):
        om = FakeOM()
        om.maak("Functie (HR)", ea_id="EAID_F")
        om.maak("Functie (HR) Code", parent_naam="Functie (HR)", ea_id="EAID_F_CODE")
        bron = {"EAID_F": "Functie (HR)", "EAID_F_CODE": "Functie (HR) code"}
        idx, rapport = index_voor(om, bron), nieuw_rapport()

        _, status = attribuut(om, idx, rapport, "Functie (HR)", "code", "EAID_F_CODE")
        self.assertIn("hernoemd via EAID", status)
        self.assertIsNotNone(om.op_naam("Functie (HR) code"))
        self.assertIsNone(om.op_naam("Functie (HR) Code"))

    def test_nieuwe_naam_vrij_geen_extra_aanroepen(self):
        om = FakeOM()
        bron = {"EAID_X": "Zwembad"}
        idx, rapport = index_voor(om, bron), nieuw_rapport()
        _, status, _ = objecttype(om, idx, rapport, "Zwembad", "EAID_X")
        self.assertTrue(status.startswith("aangemaakt"), status)
        self.assertNotIn("vrijgemaakt", status)


if __name__ == "__main__":
    unittest.main()
