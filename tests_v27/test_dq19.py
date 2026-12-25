"""Synthetic individual name cases for DQ_19."""
import csv
from io import StringIO
from types import SimpleNamespace
import unittest

from scv_v27.submission_import import SCHEMAS, validate_submission
from scv_v27.validation_engine import CHECK_INDEX, GRADING_CHECKS, MARKER
from scv_v27.validation_lab import run_lab


CODE = "DQ_19"
INDEX = CHECK_INDEX[CODE]
FIRST = "Customer First Forename"
SECOND = "Customer Second Forename"
THIRD = "Customer Third Forename"
SURNAME = "Customer Surname or Company Name"
PREVIOUS = "Previous Name"
LIST = '0-9!$%*+;<=>?@|~^_"'
ACTION = "Please confirm whether the names are correctly reported in the SCV file as per the depositor’s identification documents"


def component(slot, label, width, row):
    fields = next(layout for layout in SCHEMAS[slot] if len(layout) == width)
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(fields)
    writer.writerow([row.get(field, "") for field in fields])
    writer.writerow([MARKER])
    return SimpleNamespace(name=f"123456-20261217090000SCV{label}.csv", source=stream.getvalue(), assignment=None)


class DQ19Tests(unittest.TestCase):
    def lab(self, row):
        result = run_lab(CODE, [{"SCVID": "SYNTH", **row}], "", {}, None)
        self.assertEqual(result["severity"], "High Severity Failures")
        for finding in result["findings"]:
            self.assertEqual(finding["cells"][5], [ACTION])
            self.assertNotIn("classification", finding)
        return result["findings"]

    def test_identical_pairs_and_whole_values(self):
        hits = self.lab({FIRST: "  Alex\t", SECOND: "alex", THIRD: "ALEX", SURNAME: "aLeX", PREVIOUS: " Alex "})
        expected = [(FIRST, SECOND), (FIRST, THIRD), (SECOND, THIRD), (SURNAME, FIRST),
                    (SURNAME, SECOND), (SURNAME, THIRD), (SURNAME, PREVIOUS)]
        self.assertEqual([tuple(hit["cells"][2]) for hit in hits], expected)
        self.assertEqual([source["value"] for source in hits[0]["sources"]], ["  Alex\t", "alex"])
        self.assertFalse(self.lab({FIRST: "Alex", SECOND: "Alex James", THIRD: "", SURNAME: "Smith", PREVIOUS: " "}))

    def test_length_full_name_and_company_classification(self):
        one, = self.lab({FIRST: "Alex", SURNAME: "\u00a0X "})
        self.assertEqual(one["reason"], "Surname contains only 1 character.")
        full, = self.lab({FIRST: " alex ", SURNAME: "ALEX Smith"})
        self.assertEqual(full["reason"], "Full name potentially in the surname field")
        for surname in ("Alexander Smith", "De Silva", "O'Neil", "Anne-Marie"):
            with self.subTest(surname=surname):
                self.assertFalse(self.lab({FIRST: "Alex", SURNAME: surname}))
        self.assertFalse(self.lab({FIRST: "X9<>", SECOND: "x9<>", SURNAME: "X", "Company Number": " 12345678 "}))

    def test_exact_list_in_each_field(self):
        labels = ("First forename", "Second forename", "Third forename", "Surname", "Previous name")
        for field, label in zip((FIRST, SECOND, THIRD, SURNAME, PREVIOUS), labels):
            for character in ('0', '9', *LIST[3:]):
                with self.subTest(field=field, character=character):
                    hit, = self.lab({field: f"A{character}B"})
                    self.assertEqual(hit["reason"], f"{label} contains characters in the list {LIST}")
        self.assertFalse(self.lab({FIRST: "Name\u0661", SURNAME: "De Silva", PREVIOUS: "O\\Neil, Jr."}))

    def test_full_custom_layouts_preserve_values_and_other_rules(self):
        row = {"SCVID": "SYNTH", PREVIOUS: ' Example|"< > ', "Account Number": "001234",
               "Account Holder Indicator": "002", "Account Status Code": "FFSTP"}
        for files in (
            [component("ABCD", "Full", 48, row)],
            [component("ABCD", "Full", 51, row)],
            [component("ABD", "CustomerAndAccountInformation", 27, row),
             component("C", "DetailsOfAccount", 22, row)],
            [component("ABD", "CustomerAndAccountInformation", 29, row),
             component("C", "DetailsOfAccount", 22, row)],
            [component("A", "CustomerDetails", 13, row), component("B", "ContactDetails", 13, row),
             component("C", "DetailsOfAccount", 22, row), component("D", "AggregateBalanceDetails", 3, row)],
        ):
            with self.subTest(files=[file.name for file in files]):
                custom = validate_submission(files, [CODE])
                full = validate_submission(files)
                finding, = custom["results"][INDEX]
                self.assertEqual(full["results"][INDEX], [finding])
                self.assertEqual(finding["cells"][3:6], [[row[PREVIOUS]], [f"Previous name contains characters in the list {LIST}"], [ACTION]])
                source, = finding["sources"]
                self.assertEqual((source["field"], source["row"], source["value"]), (PREVIOUS, 2, row[PREVIOUS]))
                self.assertEqual(custom["gradingAffected"], 0)
                self.assertNotIn(INDEX, GRADING_CHECKS)
                self.assertTrue(full["results"][CHECK_INDEX["FFSTP_9"]])
                self.assertTrue(full["results"][CHECK_INDEX["DQ_37"]])
