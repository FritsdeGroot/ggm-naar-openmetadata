"""Controle op domeinen uit de SKOS zonder regel in ggm_pad_naar_domain.json.

Aanleiding: GGM 3.0.0 heeft Jeugdbescherming en reclassering als eigen
subdomein van Sociaal domein; de mapping stuurde de objecttypen nog naar
Wmo en Jeugd, waardoor het nieuwe domein leeg bleef.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ggm_naar_openmetadata_domains import build_index, domein_fqns, domeinen_zonder_pad  # noqa: E402

BASIS = "https://example.org/id/concept/"


def concept(slug, label, broader=None, niveau=1):
    node = {
        "@id": BASIS + slug,
        "@type": "skos:Concept",
        "skos:prefLabel": {"@value": label, "@language": "nl"},
        "ggm:niveau": niveau,
    }
    if broader:
        node["skos:broader"] = {"@id": BASIS + broader}
    return node


GRAPH = [
    concept("sociaal-domein", "Sociaal domein"),
    concept("sd--wmo", "Wmo en Jeugd", "sociaal-domein", 2),
    concept("sd--jeugdbescherming", "Jeugdbescherming en reclassering", "sociaal-domein", 2),
    concept("sd--schulden", "Schulden", "sociaal-domein", 2),
    concept("sd--schulden--shv", "Schuldhulpverlening", "sd--schulden", 3),
    concept("onderwijs", "Onderwijs"),
    concept("onderwijs--onderwijs", "Onderwijs", "onderwijs", 2),
]


class TestDomeinen(unittest.TestCase):
    def setUp(self):
        self.by_id, self.children = build_index(GRAPH)

    def test_fqns_zoals_walk(self):
        fqns = domein_fqns(self.by_id, self.children)
        self.assertIn("Sociaal domein.Schulden.Schuldhulpverlening", fqns)
        self.assertIn("Onderwijs.Onderwijs (subdomein)", fqns)
        self.assertEqual(len(fqns), len(GRAPH))

    def test_oude_mapping_laat_jeugdbescherming_leeg(self):
        mapping = {
            "_comment": "genegeerd",
            "6 Sociaal Domein > Generiek Jeugd en Wmo": "Sociaal domein.Wmo en Jeugd",
            "6 Sociaal Domein > Jeugdbescherming en reclassering": "Sociaal domein.Wmo en Jeugd",
            "6 Sociaal Domein > Schulden > Schuldhulpverlening": "Sociaal domein.Schulden.Schuldhulpverlening",
            "4 Onderwijs > Onderwijs": "Onderwijs.Onderwijs (subdomein)",
        }
        leeg = domeinen_zonder_pad(domein_fqns(self.by_id, self.children), mapping)
        # Schulden telt als gebruikt via het diepere subdomein; hoofddomeinen tellen niet mee.
        self.assertEqual(leeg, ["Sociaal domein.Jeugdbescherming en reclassering"])

    def test_nieuwe_mapping_dekt_alles(self):
        mapping = {
            "6 Sociaal Domein > Generiek Jeugd en Wmo": "Sociaal domein.Wmo en Jeugd",
            "6 Sociaal Domein > Jeugdbescherming en reclassering":
                "Sociaal domein.Jeugdbescherming en reclassering",
            "6 Sociaal Domein > Schulden > Schuldhulpverlening": "Sociaal domein.Schulden.Schuldhulpverlening",
            "4 Onderwijs > Onderwijs": "Onderwijs.Onderwijs (subdomein)",
        }
        self.assertEqual(domeinen_zonder_pad(domein_fqns(self.by_id, self.children), mapping), [])


if __name__ == "__main__":
    unittest.main()
