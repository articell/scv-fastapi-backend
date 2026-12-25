"""Synthetic exclusion-keyword cases across all supported layouts."""
from types import SimpleNamespace
import unittest

from scv_v27.submission_import import SCHEMAS, validate_submission
from scv_v27.validation_engine import CHECK_INDEX, GRADING_CHECKS, MARKER
from scv_v27.validation_lab import run_lab


CODE = "DQ_28"
INDEX = CHECK_INDEX[CODE]
ACTION = ("Please confirm whether this record is an exclusion (i.e. beneficiary account, legally dormant "
          "account, legally disputed account or sanctioned depositor)")


def component(slot, label, width, rows):
    fields = next(layout for layout in SCHEMAS[slot] if len(layout) == width)
    lines = ["|".join(fields), *("|".join(row.get(field, "") for field in fields) for row in rows), MARKER]
    return SimpleNamespace(name=f"123456-20261217090000SCV{label}.txt", source="\n".join(lines), assignment=None)


class DQ28Tests(unittest.TestCase):
    def lab(self, values):
        report = run_lab(CODE, [{"SCVID": "SYNTH", **values}], "", {}, None)
        self.assertEqual(report["severity"], "High Severity Failures")
        for finding in report["findings"]:
            self.assertEqual(finding["cells"][5], [ACTION])
        return report["findings"]

    def test_each_canonical_field_including_company_name(self):
        fields = ("Customer First Forename", "Customer Second Forename", "Customer Third Forename",
                  "Customer Surname or Company Name", "Previous Name",
                  *(f"Address Line {i}" for i in range(1, 7)), "Post Code", "Country", "Account Title", "Product Name")
        for field in fields:
            with self.subTest(field=field):
                finding, = self.lab({field: "  Sample (Trustee)  ", "Company Number": "12345678"})
                self.assertEqual(finding["cells"][2:5],
                                 [[field], ["  Sample (Trustee)  "], [f"Potential exclusion keyword found in {field}: TRUSTEE"]])
                self.assertEqual(finding["sources"][0]["value"], "  Sample (Trustee)  ")

    def test_all_keywords_and_boundaries(self):
        words = ("CLIENT", "CTF", "DISPUTE", "FRIENDS", "FUND", "GROUP", "GUARDIAN", "HMT", "LAWYER",
                 "LEAGUE", "PENSION", "RETIREMENT", "SCHEME", "SIPP", "SOLICITOR", "STOP", "TRST",
                 "TRUST", "TRUSTEE", "TRUSTEES")
        title = " · ".join(words)
        finding, = self.lab({"Account Title": title})
        self.assertEqual(finding["reason"], "Potential exclusion keyword found in Account Title: " + ", ".join(words))
        mixed, = self.lab({"Product Name": "cLiEnT Account PENSION-SCHEME [trustees], CLIENT, Trust, Trustee"})
        self.assertEqual(mixed["reason"],
                         "Potential exclusion keyword found in Product Name: CLIENT, PENSION, SCHEME, TRUSTEES, TRUST, TRUSTEE")
        self.assertFalse(self.lab({"Account Title": "Clientele Fundraiser Trusted Truste es",
                                   "Product Name": "aClient Client123", "Previous Name": "  ",
                                   "Email Address": "client@example.com", "Account Number": "TRUST"}))

    def test_combined_and_split_layouts_keep_dq44_independent(self):
        row = {"SCVID": "SYNTH", "Customer Surname or Company Name": "Client Group", "Company Number": "12345678",
               "Address Line 6": "Sample Fund", "Account Number": "00123", "Account Title": "PENSION-SCHEME",
               "Product Name": "Savings (Trustee)", "Exclusion Type": "TEST"}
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
                custom = validate_submission(files, ["DQ_28", "DQ_44"])
                full = validate_submission(files)
                self.assertEqual(full["results"][INDEX], custom["results"][INDEX])
                self.assertEqual([item["cells"][2][0] for item in custom["results"][INDEX]],
                                 ["Customer Surname or Company Name", "Address Line 6", "Account Title", "Product Name"])
                self.assertEqual(len(custom["results"][CHECK_INDEX["DQ_44"]]), 1)
                self.assertEqual(custom["gradingAffected"], 0)
                self.assertNotIn(INDEX, GRADING_CHECKS)
                self.assertTrue(all(len(finding["sources"]) == 1 for finding in custom["results"][INDEX]))

    def test_shared_split_values_are_reported_once(self):
        depositor = {"SCVID": "SYNTH", "Previous Name": "Client", "Address Line 1": "Trust Road"}
        accounts = [{"SCVID": "SYNTH", "Account Number": number, "Account Title": "Client fund"}
                    for number in ("00123", "00456")]
        files = [component("ABD", "CustomerAndAccountInformation", 27, [depositor]),
                 component("C", "DetailsOfAccount", 22, accounts)]
        report = validate_submission(files, [CODE])
        hits = report["results"][INDEX]
        self.assertEqual([hit["cells"][2][0] for hit in hits],
                         ["Previous Name", "Address Line 1", "Account Title", "Account Title"])
        self.assertEqual([hit["accountNumber"] for hit in hits[2:]], ["00123", "00456"])
        self.assertEqual([hit["sources"][0]["row"] for hit in hits], [2, 2, 2, 3])
