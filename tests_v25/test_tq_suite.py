"""TQ reports reuse integrity detection and retain unresolved identities."""
import unittest

from scv_v25.submission_import import validate_submission
from test_dq28 import component
from scv_v25.validation_engine import CHECK_INDEX
from scv_v25.validation_lab import run_lab


class TQSuiteTests(unittest.TestCase):
    def test_all_issue_types_and_independent_selection(self):
        cases = [
            ("TQ_02", [{"SCVID": ""}, {"SCVID": ""}], 2),
            ("TQ_03", [{"SCVID": "A", "SCVID (Table B)": "B"}], 1),
            ("TQ_04", [{"SCVID": "A", "Component": table} for table in "ABCD"] +
             [{"SCVID": "A", "Component": "A"}], 2),
            ("TQ_05", [{"SCVID": "B" if table == "C" else "A", "Component": table}
                       for table in "ABCD"], 6),
        ]
        for code, records, expected in cases:
            with self.subTest(code=code):
                report = run_lab(code, records, "", {}, None)
                self.assertTrue(report["partial"])
                self.assertEqual(len(report["findings"]), expected)
                self.assertTrue(all(finding["sources"] for finding in report["findings"]))
                self.assertEqual(report["severity"], "High Severity Failures")
        rows = [{"SCVID": "", "Account Number": "01"}, {"SCVID": "", "Account Number": "02"}]
        files = [component("ABCD", "Full", 48, rows)]
        selected = validate_submission(files, ["TQ_02"])
        unselected = validate_submission(files, [])
        self.assertEqual(selected["integrity"], unselected["integrity"])
        self.assertTrue(unselected["partial"])
        self.assertEqual(unselected["unselectedIntegrityChecks"], ["TQ_02"])
        self.assertEqual(selected["gradingAffected"], 0)
        self.assertEqual(selected["affectedCustomers"][CHECK_INDEX["TQ_02"]], 0)
        self.assertEqual(selected["unmappedIntegrityIssues"], [])
        findings = selected["results"][CHECK_INDEX["TQ_02"]]
        self.assertEqual([row["sources"][0]["row"] for row in findings], [2, 3])

    def test_combined_multiple_accounts_and_alias(self):
        rows = [{"SCVID": "A", "Account Number": number, "Passport Number": passport}
                for number, passport in (("01", "P1"), ("02", "P2"))]
        for width in (48, 51):
            files = [component("ABCD", "Full", width, rows)]
            legacy = validate_submission(files, ["TQ01"])
            current = validate_submission(files, ["TQ_01"])
            self.assertEqual(legacy, current)
            full = validate_submission(files)
            self.assertFalse(full["results"][CHECK_INDEX["TQ_04"]])
            self.assertEqual(full["results"][CHECK_INDEX["TQ_01"]],
                             current["results"][CHECK_INDEX["TQ_01"]])
            self.assertEqual(full["integrityPresentation"], "tq-checks")
            self.assertTrue(all(code in full["checksRun"] for code in ("TQ_01", "TQ_02", "TQ_03", "TQ_04", "TQ_05")))

    def test_unresolved_counterpart_and_split_variants(self):
        for width in (27, 29):
            shared = [{"SCVID": "OTHER"}]
            account = [{"SCVID": "A", "Account Number": "01"}]
            files = [component("ABD", "CustomerAndAccountInformation", width, shared),
                     component("C", "DetailsOfAccount", 22, account)]
            result = validate_submission(files, ["TQ_05", "FFSTP_6D"])
            self.assertTrue(result["partial"])
            self.assertEqual(len(result["results"][CHECK_INDEX["TQ_05"]]), 2)
            self.assertTrue(any(row["code"] == "FFSTP_6D" for row in result["unverified"]))
        records = [{"SCVID": "A", "SCVID (Table B)": "B", "Component": "ABD"},
                   {"SCVID": "A", "Component": "C"}]
        report = run_lab("TQ_05", records, "", {}, None)
        self.assertTrue(any("could not be reliably matched" in finding["reason"] for finding in report["findings"]))
