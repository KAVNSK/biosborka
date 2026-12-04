import copy
import unittest
from pathlib import Path

import httpx

from patentbridge.pct_claims import build_pct_claims
from patentbridge.prior_art_import import import_hits, search_ops
from patentbridge.prior_art_review import review_prior_art


class PctClaimsTests(unittest.TestCase):
    def setUp(self):
        self.unified = {
            "status": "EXACT_SHARED_TEMPLATE", "coverage": 2,
            "positions": [{"position": 1, "variants": {"P1.1": {"smiles": "c1ccc([*:1])cc1"}}},
                          {"position": 2, "variants": {"P2.1": {"smiles": "F[*:1]"},
                                                       "P2.2": {"smiles": "Cl[*:1]"}}}],
            "allowed": {"F": ["P1.1", "P2.1"], "Cl": ["P1.1", "P2.2"]},
        }
        self.bundle = {"scientific_data": {"compounds": [
            {"id": "C1", "smiles": "Fc1ccccc1", "evidence_ids": ["E1"]},
            {"id": "C2", "smiles": "Clc1ccccc1", "evidence_ids": ["E2"]},
        ], "evidence": [{"id": "E1", "kind": "REPORTED_STRUCTURE", "original_text": "Fc1ccccc1"},
                        {"id": "E2", "kind": "REPORTED_STRUCTURE", "original_text": "Clc1ccccc1"}]}}

    def test_builds_one_reviewable_claim_with_both_source_compounds(self):
        result = build_pct_claims(self.unified, self.bundle)
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertFalse(result["export_ready"])
        self.assertEqual([claim["number"] for claim in result["claims"]], [1])
        self.assertEqual([row["evidence_ids"] for row in result["structural_scope"]["allowed"]], [["E1"], ["E2"]])

    def test_rejects_an_undefined_variant_and_an_unobserved_graph(self):
        for variant in ("P2.99", "P2.2"):
            altered = copy.deepcopy(self.unified)
            if variant == "P2.2":
                altered["positions"][1]["variants"][variant]["smiles"] = "Br[*:1]"
            altered["allowed"]["Cl"][-1] = variant
            with self.subTest(variant=variant):
                result = build_pct_claims(altered, self.bundle)
                self.assertEqual(result["status"], "BLOCKED")
                self.assertEqual(result["claims"], [])
                self.assertTrue(result["errors"])

    def test_blocks_mismatched_ports_and_unknown_evidence(self):
        invalid = copy.deepcopy(self.unified)
        invalid["positions"][1]["variants"]["P2.2"]["smiles"] = "Cl[*:2]"
        self.assertEqual(build_pct_claims(invalid, self.bundle)["checks"]["positions_and_options"], "FAIL")
        incomplete = copy.deepcopy(self.bundle)
        incomplete["scientific_data"]["evidence"].pop()
        self.assertEqual(build_pct_claims(self.unified, incomplete)["status"], "BLOCKED")
        incomplete = copy.deepcopy(self.bundle)
        incomplete["scientific_data"]["evidence"][1]["original_text"] = "Br"
        self.assertEqual(build_pct_claims(self.unified, incomplete)["status"], "BLOCKED")


class PriorArtTests(unittest.TestCase):
    def test_public_csv_keeps_two_findings_and_both_chronologies(self):
        path = Path(__file__).parent / "fixtures" / "prior_art_public.csv"
        result = import_hits(path, "EPO publications", "Verified public examples", "2026-12-04", "2025-04-01")
        self.assertEqual(result["input_rows"], 3)
        self.assertEqual(result["unique_publications"], 2)
        newer, earlier = result["hits"]
        self.assertEqual(newer["publication_id"], "EP4582427A1")
        self.assertEqual(len(newer["evidence_locators"]), 2)
        self.assertEqual(newer["chronology"], "LATER_PUBLICATION_EARLIER_PRIORITY_REVIEW")
        self.assertEqual(earlier["chronology"], "PUBLISHED_BEFORE_CUTOFF")
        self.assertEqual(result["novelty_and_inventive_step"], "NOT_ASSESSED")

    def test_prior_art_review_checks_ids_and_sends_only_public_passages(self):
        path = Path(__file__).parent / "fixtures" / "prior_art_public.csv"
        report = import_hits(path, "public", "private query marker", "2026-12-04")
        parent = self

        class FakeModel:
            name = "fixture"

            def complete(self, system, user):
                parent.assertNotIn("private query marker", user)
                return '{"items":[{"passage_id":"PUBLIC-02","focus":"STRUCTURE_REVIEW"},' \
                       '{"passage_id":"UNKNOWN","focus":"STRUCTURE_REVIEW"},' \
                       '{"passage_id":"PUBLIC-03","focus":"NOVEL"}]}'

        result = review_prior_art(report, FakeModel())
        self.assertEqual(result["novelty_and_inventive_step"], "NOT_ASSESSED")
        self.assertEqual(result["rejected"], 2)
        self.assertEqual(result["recommendations"][0]["locator"], "Paragraph [0006]")

    def test_ops_uses_oauth_and_the_requested_query_and_range(self):
        xml = b"""<ops:world-patent-data xmlns:ops="http://ops.epo.org">
        <ops:biblio-search total-result-count="9"><ops:search-result>
        <exchange-documents><exchange-document country="EP" doc-number="4582427" kind="A1" family-id="99">
        <bibliographic-data><publication-reference><document-id document-id-type="docdb"><date>20250709</date></document-id></publication-reference>
        <invention-title lang="en">USP1 inhibitor</invention-title></bibliographic-data>
        </exchange-document></exchange-documents></ops:search-result></ops:biblio-search></ops:world-patent-data>"""

        def send(request):
            self.assertEqual(request.url.host, "ops.epo.org")
            if request.method == "POST":
                self.assertEqual(request.url.path, "/3.2/auth/accesstoken")
                self.assertIn(b"grant_type=client_credentials", request.content)
                self.assertTrue(request.headers["Authorization"].startswith("Basic "))
                return httpx.Response(200, json={"access_token": "fixture-token"})
            self.assertEqual(request.url.path, "/3.2/rest-services/published-data/search/biblio")
            self.assertEqual(request.headers["Authorization"], "Bearer fixture-token")
            self.assertEqual(request.url.params["q"], "ta=USP1")
            self.assertEqual(request.url.params["Range"], "1-5")
            return httpx.Response(200, content=xml)

        with httpx.Client(transport=httpx.MockTransport(send)) as client:
            result, raw = search_ops(client, "ta=USP1", "test-key", "test-secret", limit=5)
        self.assertEqual(raw, xml)
        self.assertEqual(result["requested_range"], "1-5")
        self.assertEqual(result["hits"][0]["family_id"], "99")
        self.assertEqual(result["hits"][0]["publication_date"], "2025-07-09")


if __name__ == "__main__":
    unittest.main()
