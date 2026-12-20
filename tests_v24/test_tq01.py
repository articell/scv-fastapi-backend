"""TQ01 projects existing integrity evidence without changing its safeguards."""
import unittest

from scv_v24.submission_import import REPEATED_CUSTOMER_FIELDS, validate_submission
from test_dq28 import component
from scv_v24.validation_engine import CHECK_INDEX
from scv_v24.validation_lab import run_lab


class TQ01Tests(unittest.TestCase):
    def test_shared_outer_whitespace_comparison_preserves_raw_evidence(self):
        for left, right, conflict in (("Alex", " Alex ", False), ("", "   ", False),
                                      ("Alex", "Alexander", True), ("", "Alex", True),
                                      ("\tAlex\u00a0", "Alex", False)):
            for width in (48, 51):
                with self.subTest(left=left, right=right, width=width):
                    rows = [{"SCVID": "SYNTH", "Customer First Forename": value, "Account Number": str(i)}
                            for i, value in enumerate((left, right))]
                    report = validate_submission([component("ABCD", "Full", width, rows)], ["TQ_01"])
                    self.assertEqual(bool(report["integrity"]), conflict)
                    self.assertEqual(bool(report["results"][CHECK_INDEX["TQ_01"]]), conflict)
                    if conflict:
                        sources = report["results"][CHECK_INDEX["TQ_01"]][0]["sources"]
                        self.assertEqual([source["value"] for source in sources], [left, right])
        rows = [{"SCVID": "SYNTH", "Passport Number": value} for value in ("00123", " 00123 ")]
        files = [component("ABD", "CustomerAndAccountInformation", 27, rows),
                 component("C", "DetailsOfAccount", 22, [{"SCVID": "SYNTH"}])]
        report = validate_submission(files, ["TQ_01"])
        self.assertTrue(any(issue["code"] == "DUPLICATE_SCVID" for issue in report["integrity"]))
        self.assertFalse(report["results"][CHECK_INDEX["TQ_01"]])

    def test_combined_conflicts_and_unselected_safeguards(self):
        for field, values in (
            ("National Insurance Number", ("AB123456C", "AC123456A")),
            ("Passport Number", ("00123", "00456")),
            ("Customer Date of Birth", ("13051980", "14051980")),
        ):
            for width in (48, 51):
                rows = [{"SCVID": "SYNTH", field: value, "Account Number": str(i)}
                        for i, value in enumerate(values)]
                files = [component("ABCD", "Full", width, rows)]
                report = validate_submission(files, ["TQ_01"])
                self.assertTrue(report["partial"])
                hit, = report["results"][CHECK_INDEX["TQ_01"]]
                self.assertEqual(hit["cells"][2], list(values))
                self.assertEqual(hit["cells"][3], [f"{field} has conflicting values for the same SCVID."])
                self.assertEqual([source["row"] for source in hit["sources"]], [2, 3])
                self.assertEqual(report["gradingAffected"], 0)
                unselected = validate_submission(files, [])
                self.assertEqual(unselected["integrity"], report["integrity"])
                self.assertTrue(unselected["partial"])
                self.assertFalse(unselected["results"][CHECK_INDEX["TQ_01"]])

    def test_clean_accounts_split_and_lab(self):
        rows = [{"SCVID": "SYNTH", "Account Number": str(i), "Product Name": str(i),
                 "Account Balance in Sterling": str(i), "Aggregate Balance": str(i)}
                for i in range(2)]
        self.assertFalse(validate_submission([component("ABCD", "Full", 51, rows)],
                                            ["TQ_01"])["results"][CHECK_INDEX["TQ_01"]])
        rows = [{"SCVID": "SYNTH", "Passport Number": value} for value in ("00123", "00456")]
        for files in (
            [component("ABD", "CustomerAndAccountInformation", 27, rows),
             component("C", "DetailsOfAccount", 22, [{"SCVID": "SYNTH"}])],
            [component("A", "CustomerDetails", 13, rows),
             component("B", "ContactDetails", 13, [{"SCVID": "SYNTH"}]),
             component("C", "DetailsOfAccount", 22, [{"SCVID": "SYNTH"}]),
             component("D", "AggregateBalanceDetails", 3, [{"SCVID": "SYNTH"}])],
        ):
            report = validate_submission(files, ["TQ_01"])
            self.assertTrue(report["partial"])
            hit, = report["results"][CHECK_INDEX["TQ_01"]]
            self.assertEqual(hit["cells"][2], ["00123", "00456"])
        lab = run_lab("TQ_01", rows, "", {}, None)
        self.assertEqual(len(lab["findings"]), 1)
        self.assertEqual(lab["findings"][0]["cells"][2], ["00123", "00456"])
        self.assertFalse(run_lab("TQ_01", [rows[0], rows[0]], "", {}, None)["findings"])
        self.assertNotIn("Account Title", REPEATED_CUSTOMER_FIELDS)
