"""Synthetic account-holder indicator cases for combined, split and Lab runs."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from scv_v24.submission_import import SCHEMAS, validate_submission
from scv_v24.validation_engine import CHECK_INDEX, GRADING_CHECKS, PostcodeReferenceUnavailable
from scv_v24.validation_lab import run_lab


CODE = "DQ_37"
INDEX = CHECK_INDEX[CODE]
INDICATOR = "Account Holder Indicator"
FORMAT = "Account Holder Indicator must contain exactly three digits."
HIGH = "Account Holder Indicator value is more than the number of account found."
LOW = "Account Holder Indicator value is less than the number of account holders found."
ACTION = "Please ensure the Account Holder Indicator corresponds to the number of account holders."


def row(scvid, indicator, account="001234", *, account_scvid=None):
    return {"SCVID": scvid, "Account Number": account, INDICATOR: indicator,
            "account_scvid": account_scvid}


def component(slot, label, rows, width):
    fields = next(layout for layout in SCHEMAS[slot] if len(layout) == width)
    data = []
    for record in rows:
        values = [record.get(field, "") for field in fields]
        if slot == "ABCD" and width == 51 and record.get("account_scvid") is not None:
            values[26] = record["account_scvid"]
        data.append("|".join(values))
    return SimpleNamespace(name=f"123456-20261217090000SCV{label}.txt", assignment=None,
                           source="\n".join(("|".join(fields), *data, "9" * 20)))


class DQ37Tests(unittest.TestCase):
    def combined(self, rows, width=51):
        return validate_submission([component("ABCD", "Full", rows, width)], [CODE])

    def assert_findings(self, report, expected):
        findings = report["results"][INDEX]
        self.assertEqual([(item["id"], *(cell[0] for cell in item["cells"][1:6]))
                          for item in findings],
                         [(*entry, ACTION) for entry in expected])
        self.assertEqual(report["gradingAffected"], 0)
        self.assertNotIn(INDEX, GRADING_CHECKS)
        return findings

    def test_holder_counts_and_per_row_findings(self):
        cases = [
            ([row("A", " 001 ")], []),
            ([row("A", "003")], [("A", "001234", "003", "1", HIGH)]),
            ([row("A", "002"), row("B", "002")], []),
            ([row(c, "004") for c in "ABC"], [(c, "001234", "004", "3", HIGH) for c in "ABC"]),
            ([row(c, "002") for c in "ABC"], [(c, "001234", "002", "3", LOW) for c in "ABC"]),
            ([row("A", "003"), row("B", " 002")], [("A", "001234", "003", "2", HIGH)]),
            ([row("A", "001"), row(" a ", "003", " 001234"), row("A", "003")],
             [(" a ", " 001234", "003", "1", HIGH), ("A", "001234", "003", "1", HIGH)]),
            ([row("A", "001", "001234"), row("B", "001", "1234")], []),
        ]
        for width in (48, 51):
            for rows, expected in cases:
                with self.subTest(width=width, rows=rows):
                    self.assert_findings(self.combined(rows, width), expected)

    def test_format_and_unverifiable_counts_are_independent(self):
        invalid = ["", "1", "02", "００１", " 0-1 "]
        for indicator in invalid:
            with self.subTest(indicator=indicator):
                self.assert_findings(self.combined([row("A", indicator)]),
                                     [("A", "001234", indicator, "1", FORMAT)])
        report = self.combined([row("A", "002"), row("", "02"), row("B", "001", " "),
                                row("C", "001", "1234")])
        self.assertTrue(report["partial"])
        self.assert_findings(report, [("", "001234", "02", "", FORMAT)])
        self.assertEqual([(item["scvid"], item["outcome"]) for item in report["unverified"]],
                         [("A", "Could not verify"), ("B", "Could not verify")])
        conflict = self.combined([row("A", "002"), row("B", "002", account_scvid="C")])
        self.assert_findings(conflict, [])
        self.assertEqual(len(conflict["unverified"]), 2)
        self.assertTrue(all("conflicting SCVID" in item["message"] for item in conflict["unverified"]))

    def test_split_and_lab_keep_text_and_source_rows(self):
        rows = [row(c, "002" if c == "A" else "003") for c in "ABC"]
        for width in (27, 29):
            report = validate_submission([component("ABD", "CustomerAndAccountInformation", rows, width),
                                          component("C", "DetailsOfAccount", rows, 22)], [CODE])
            self.assertEqual(report["checksRun"], [CODE])
            finding, = self.assert_findings(report, [("A", "001234", "002", "3", LOW)])
            self.assertEqual([(source["field"], source["row"]) for source in finding["sources"]],
                             [("Account Number", 2), (INDICATOR, 2)])
            self.assertTrue(all(source["filename"].endswith("DetailsOfAccount.txt")
                                for source in finding["sources"]))
        lab = run_lab(CODE, rows, "", {}, None)
        finding, = lab["findings"]
        self.assertEqual(finding["cells"][2:6], [["002"], ["3"], [LOW], [ACTION]])
        self.assertEqual(lab["severity"], "High Severity Failures")
        self.assertEqual(finding["sources"][1]["row"], 2)
        lab = run_lab(CODE, [row("", "02"), row("A", "002")], "", {}, None)
        self.assertEqual([item["reason"] for item in lab["findings"]], [FORMAT])
        self.assertEqual([item["scvid"] for item in lab["unverified"]], ["A"])

    def test_full_and_custom_keep_postcode_outage_partial(self):
        rows = [{"Country": "GB", "Post Code": postcode, "Address Line 1": "Sample street",
                 "Address Line 2": "Sample town", **row(scvid, "003", account)}
                for scvid, postcode, account in (("A", "BF1 0AB", "001234"), ("B", "E1 3DT", "1234"))]
        files = [component("ABCD", "Full", rows, 51)]
        for selected in ([CODE, "FFSTP_12"], None):
            with self.subTest(selected=selected):
                lookup = Mock(side_effect=PostcodeReferenceUnavailable)
                report = validate_submission(files, selected, lookup)
                lookup.assert_called_once_with(["E13DT"])
                self.assertTrue(report["partial"])
                self.assertFalse(report["complete"])
                self.assertEqual([item["id"] for item in report["results"][INDEX]], ["A", "B"])
                self.assertEqual(report["gradingAffectedRecords"][INDEX], 0)
                self.assertEqual([(item["code"], item["scvid"], item["outcome"])
                                  for item in report["unverified"] if item["code"] == "FFSTP_12"],
                                 [("FFSTP_12", "B", "Could not verify")])
