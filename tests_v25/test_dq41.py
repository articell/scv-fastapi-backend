"""Synthetic DQ_41 matching and submission integration checks."""
import unittest

from scv_v25.submission_import import validate_submission
from test_dq28 import component
from scv_v25.validation_engine import CHECK_INDEX, GRADING_CHECKS
from scv_v25.validation_lab import run_lab


CODE = "DQ_41"
INDEX = CHECK_INDEX[CODE]
ACTION = "Please confirm whether this record is eligible under PRA Depositor Protection Rules"


class DQ41Tests(unittest.TestCase):
    def lab(self, values):
        report = run_lab(CODE, [{"SCVID": "SYNTH", **values}], "", {}, None)
        self.assertEqual(report["severity"], "High Severity Failures")
        for finding in report["findings"]:
            self.assertEqual(finding["cells"][5], [ACTION])
        return report["findings"]

    def test_each_field_uses_the_same_canonical_mapping(self):
        fields = ("Customer First Forename", "Customer Second Forename", "Customer Third Forename",
                  "Customer Surname or Company Name", "Previous Name",
                  *(f"Address Line {i}" for i in range(1, 7)), "Post Code", "Country", "Account Title", "Product Name")
        value = "  Example-(bRoKeR)  "
        for field in fields:
            with self.subTest(field=field):
                finding, = self.lab({field: value, "Company Number": "12345678"})
                self.assertEqual(finding["cells"][2:5],
                                 [[field], [value], [f"Potential ineligibility keyword found in {field}: BROKER"]])
                self.assertEqual(finding["sources"][0]["value"], value)

    def test_approved_terms_and_whole_word_phrase_precedence(self):
        terms = ("AUTHORITY", "BANK", "BANK OF", "BROKER", "CLOSED", "COLLECTIVE", "COUNCIL",
                 "CREDIT UNION", "GOVERN", "GOVERNMENT", "INSURANCE", "INVESTMENT", "MUNICIPAL", "PUBLIC", "TEST", "TRADER")
        finding, = self.lab({"Account Title": " / ".join(term.lower() for term in terms)})
        self.assertEqual(finding["reason"], "Potential ineligibility keyword found in Account Title: " + ", ".join(terms))
        cases = (
            ("Bank of England", "BANK OF"),
            ("Bank Road", "BANK"),
            ("Bank ofx Road", "BANK"),
            ("Bank of England; BANK Road; bank-of-Avalon", "BANK OF, BANK"),
            ("Bank of́ Road", "BANK"),
            ("CrEdIt\u2011UnIoN (Credit Union)", "CREDIT UNION"),
            ("Govern / Government; governmental, govern", "GOVERN, GOVERNMENT"),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                found, = self.lab({"Product Name": value})
                self.assertEqual(found["reason"], f"Potential ineligibility keyword found in Product Name: {expected}")
        self.assertFalse(self.lab({
            "Account Title": "Banking Services, Contest Savings, Credit Unions, Governmental, Governing",
            "Product Name": "Credit Unionized; aBank; Test123",
            "Country": " ",
        }))

    def test_full_custom_and_split_submissions_report_both_checks(self):
        row = {"SCVID": "SYNTH", "Company Number": "12345678", "Customer Surname or Company Name": "Public Trust",
               "Address Line 6": "Bank Road", "Account Number": "00123", "Account Title": " PENSION Bank of England ",
               "Product Name": "Credit Union Savings"}
        layouts = (
            [component("ABCD", "Full", 48, [row])],
            [component("ABCD", "Full", 51, [row])],
            [component("ABD", "CustomerAndAccountInformation", 27, [row]),
             component("C", "DetailsOfAccount", 22, [row])],
            [component("ABD", "CustomerAndAccountInformation", 29, [row]),
             component("C", "DetailsOfAccount", 22, [row])],
            [component("A", "CustomerDetails", 13, [row]), component("B", "ContactDetails", 13, [row]),
             component("C", "DetailsOfAccount", 22, [row]), component("D", "AggregateBalanceDetails", 3, [row])],
        )
        for files in layouts:
            with self.subTest(files=[file.name for file in files]):
                full = validate_submission(files)
                custom = validate_submission(files, ["DQ_28", CODE])
                findings = custom["results"][INDEX]
                self.assertEqual(full["results"][INDEX], findings)
                self.assertEqual([item["cells"][2][0] for item in findings],
                                 ["Customer Surname or Company Name", "Address Line 6", "Account Title", "Product Name"])
                self.assertEqual([item["cells"][2][0] for item in custom["results"][CHECK_INDEX["DQ_28"]]],
                                 ["Customer Surname or Company Name", "Account Title"])
                source, = findings[2]["sources"]
                self.assertEqual((source["row"], source["field"], source["value"]),
                                 (2, "Account Title", row["Account Title"]))
                self.assertEqual(custom["gradingAffected"], 0)
                self.assertNotIn(INDEX, GRADING_CHECKS)
