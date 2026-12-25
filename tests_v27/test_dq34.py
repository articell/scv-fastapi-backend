"""Synthetic DQ_34 v1 scoring, grouping and importer coverage."""
import unittest
from unittest.mock import patch

from scv_v27 import dq34
from scv_v27.submission_import import SCHEMAS, validate_submission
from test_dq28 import component
from scv_v27.validation_engine import CHECK_INDEX, PostcodeReferenceUnavailable, duplicate_profile_signature
from scv_v27.validation_lab import run_lab


FIRST = "Customer First Forename"
SURNAME = "Customer Surname or Company Name"
DOB = "Customer Date of Birth"
POSTCODE = "Post Code"
NINO = "National Insurance Number"
PASSPORT = "Passport Number"
COMPANY = "Company Number"
INDEX = CHECK_INDEX["DQ_34"]


def pair(left, right):
    return run_lab("DQ_34", [{"SCVID": "A", **left}, {"SCVID": "B", **right}], "", {}, None)["dq34"]["groups"]


class DQ34Tests(unittest.TestCase):
    def test_per_member_comparisons_use_cached_scores(self):
        base = {FIRST: "Alex", SURNAME: "Smith", DOB: "13051980", POSTCODE: "E1 3DT"}
        rows = [{"SCVID": name, **base} for name in ("A", "B", "C")]
        report = run_lab("DQ_34", rows, "", {}, None)
        group, = report["dq34"]["groups"]
        for finding in report["findings"]:
            others = [name for name in ("A", "B", "C") if name != finding["id"]]
            self.assertTrue(finding["cells"][4][0].startswith("Matches " + " and ".join(others) + "."))
            self.assertEqual(finding["cells"][4][0].count("First Forename Exact (+15)"), 1)
        self.assertEqual((group["score"], group["band"]), (80, "High"))
        rows[2][DOB] = ""
        report = run_lab("DQ_34", rows, "", {}, None)
        group, = report["dq34"]["groups"]
        self.assertEqual((group["score"], group["band"]), (50, "Low"))
        self.assertIn("Matches B. Comparison score 80; displayed group score 50.", group["memberEvidence"]["a"])
        self.assertIn("Matches C. First Forename", group["memberEvidence"]["a"])
        self.assertNotIn("Matches A and B. Comparison score 80", group["memberEvidence"]["c"])
        self.assertIn("DOB Blank for SCVID C", group["memberEvidence"]["a"])
        expected = {finding["id"]:finding["cells"][4][0] for finding in report["findings"]}
        for files in ([component('ABCD','Full',width,rows)] for width in (48,51)):
            combined = validate_submission(files, ['DQ_34'])
            self.assertEqual({finding['id']:finding['cells'][4][0] for finding in combined['results'][INDEX]}, expected)
            self.assertEqual(combined['dq34']['groups'][0]['score'],50)
            self.assertEqual(combined['gradingAffectedCustomers'][INDEX],0)
            self.assertTrue(all(finding['sources'] for finding in combined['results'][INDEX]))
        for width in (27,29):
            split = validate_submission([component('ABD','CustomerAndAccountInformation',width,rows),
                                         component('C','DetailsOfAccount',len(SCHEMAS['C'][0]),rows)],['DQ_34'])
            self.assertEqual({finding['id']:finding['cells'][4][0] for finding in split['results'][INDEX]},expected)
        # Three signatures/one self-signature comparison are scored during search;
        # presentation must never call compare again.
        signature = duplicate_profile_signature({COMPANY:{""}, **{field:{value} for field,value in base.items()}}, set())
        with patch.object(dq34, "compare", wraps=dq34.compare) as compare:
            groups, omissions = dq34.review_groups({str(i):signature for i in range(1000)})
        self.assertEqual(compare.call_count, 1)
        self.assertFalse(omissions)
        self.assertEqual(len(groups[0]["memberEvidence"]), 1000)
        self.assertIn("all other 999 members of Group 001", groups[0]["memberEvidence"]["999"])

    def test_simplified_evidence_and_member_specific_statuses(self):
        rows = [{"SCVID": str(i), FIRST: "Alex", SURNAME: "Smith", DOB: "13051980", POSTCODE: "E1 3DT",
                 PASSPORT: "001234" if i == 11001 else ""} for i in (11001, 11002)]
        group, = run_lab("DQ_34", rows, "", {}, None)["dq34"]["groups"]
        self.assertIn("Passport Number Blank for SCVID 11002", group["narrative"])
        initial, = pair({FIRST: "A", SURNAME: "Smith", POSTCODE: "E1 3DT"},
                        {FIRST: "Alex", SURNAME: "Smith", POSTCODE: "E1 3DT"})
        self.assertIn("First Forename Initial Matches", initial["narrative"])
        swapped, = pair({FIRST: "Alex", SURNAME: "Smith", DOB: "12051980"},
                        {FIRST: "Alex", SURNAME: "Smith", DOB: "05121980"})
        self.assertIn("DOB Day and Month Swapped", swapped["narrative"])
        for item in (group, initial, swapped):
            self.assertNotRegex(item["narrative"], r"before cap|Lowest pair score|Qualifying evidence:")

    def test_v2_minimum_and_caps(self):
        names = {FIRST: "Alex", SURNAME: "Smith", DOB: "13051980"}
        for extra, expected in (({},80), ({POSTCODE:"E1 3DT"},80), ({NINO:"AB123456C"},85)):
            group, = pair({**names, **extra}, {**names, **extra})
            self.assertEqual(group["score"],expected)
            self.assertIn("First Forename Exact (+15)",group["narrative"])
        group, = pair({**names,NINO:"AB123456C"}, {**names,NINO:"AC123456A"})
        self.assertEqual(group["score"],79)
        self.assertIn("Final score limited to 79",group["narrative"])
        self.assertEqual(pair({**names,DOB:"bad"},{**names,DOB:"bad"})[0]["score"],35)
        self.assertLess(pair({**names,FIRST:"A"},{**names,FIRST:"A"})[0]["score"],80)
        self.assertEqual(dq34.VERSION,"DQ_34 v2.1")
        self.assertEqual([f"{i:03d}" for i in (1,999,1000,1001)], ["001","999","1000","1001"])
        mixed = run_lab("DQ_34", [
            {"SCVID": "A", **names, DOB:"12051980", PASSPORT:"AAA"},
            {"SCVID": "B", **names, DOB:"12051980", PASSPORT:"BBB"},
            {"SCVID": "C", **names, DOB:"05121980", PASSPORT:"CCC"}], "", {}, None)["dq34"]["groups"]
        self.assertLess(mixed[0]["score"],80)
        profiles = {f"{i}-{j}": (True, (("usable",str(i)),("blank",None),("blank",None)))
                    for i in range(1001) for j in range(2)}
        groups, omissions = dq34.review_groups(profiles)
        self.assertFalse(omissions)
        self.assertEqual(len(groups),1001)
        self.assertEqual([g["id"] for g in groups[998:]], ["999","1000","1001"])

    def test_reported_disputed_nino_minimum(self):
        names = {FIRST:"Alex",SURNAME:"Smith",DOB:"13051980",POSTCODE:"E1 3DT"}
        rows = [{"SCVID":"123456C001A",**names,NINO:"AB123456C"},
                {"SCVID":"123456C001A",**names,NINO:"AC123456A"},
                {"SCVID":"123456C001B",**names,NINO:"AD123456B"}]
        result = run_lab("DQ_34",rows,"",{},None)
        group, = result["dq34"]["groups"]
        self.assertEqual((group["score"],group["band"]),(80,"High"))
        self.assertIn("NINO Has Conflicting Submitted Values for SCVID 123456C001A",group["narrative"])
        self.assertNotIn("Final score limited",group["narrative"])
        self.assertIn("Postcode Exact (+15)",group["narrative"])

    def test_names_addresses_and_candidate_routes(self):
        names = {FIRST: " Alex  James ", SURNAME: "SMITH"}
        match, = pair(names, {FIRST: "alex james", SURNAME: "Smith"})
        self.assertEqual((match["score"], match["band"]), (35, "Low"))
        self.assertEqual(pair({SURNAME: "Smith", POSTCODE: "E1 3DT"}, {SURNAME: "Smith", POSTCODE: "E13DT"}), [])
        self.assertEqual(pair({POSTCODE: "E1 3DT"}, {POSTCODE: "e13dt"}), [])
        cases = (
            ({FIRST: "Alice", SURNAME: "Smith", POSTCODE: "E1 3DT"},
             {FIRST: "Elise", SURNAME: "Smith", POSTCODE: "e13dt"}, None),
            ({FIRST: "Alice", SURNAME: "Smith", POSTCODE: "E1 3DT"},
             {FIRST: "Ailce", SURNAME: "Smith", POSTCODE: "e13dt"}, 45),
            ({FIRST: "A", SURNAME: "Smith", POSTCODE: "E1 3DT"},
             {FIRST: "Alice", SURNAME: "Smith", POSTCODE: "e13dt"}, 40),
            ({FIRST: "Alex", SURNAME: "Smith", DOB: "13051980"},
             {FIRST: "Aelx", SURNAME: "Smtih", DOB: "13051980"}, 47),
            ({FIRST: "Alex", SURNAME: "Smith", DOB: "12051980"},
             {FIRST: "Alex", SURNAME: "Smith", DOB: "05121980"}, 45),
            ({DOB: "12051980", POSTCODE: "E1 3DT"}, {DOB: "05121980", POSTCODE: "E1 3DT"}, None),
            ({DOB: "31021980", POSTCODE: "E1 3DT"}, {DOB: "31021980", POSTCODE: "E1 3DT"}, None),
            ({DOB: "12051980", POSTCODE: "bad"}, {DOB: "12051980", POSTCODE: "bad"}, None),
            ({DOB: "12051980", POSTCODE: "E1 3DT"}, {DOB: "12051980", POSTCODE: "E13DT"}, 40),
        )
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual([item["score"] for item in pair(left, right)], [] if expected is None else [expected])
        for variant in ("Alce", "Ailce", "Elice", "Alicee"):
            self.assertTrue(dq34.fuzzy("Alice", variant))
        self.assertFalse(dq34.fuzzy("Ali", "Ari"))

    def test_identifiers_caps_and_company_address(self):
        names = {FIRST: "Alex", SURNAME: "Smith", DOB: "13051980", POSTCODE: "E1 3DT"}
        passport, = pair({PASSPORT: " 00Ab123 "}, {PASSPORT: "00aB123"})
        self.assertEqual(passport["score"], 25)
        self.assertIn("Passport Number Exact", passport["narrative"])
        self.assertEqual(pair({PASSPORT: "00123"}, {PASSPORT: "0123"}), [])
        self.assertEqual(pair({PASSPORT: " UNKNOWN "}, {PASSPORT: "unknown"}), [])
        self.assertEqual(pair({NINO: "QQ123456C"}, {NINO: "QQ123456C"}), [])
        self.assertEqual(pair({NINO: "AB123456C"}, {NINO: "AC123456A"}), [])
        both, = pair({**names, PASSPORT: "A123", NINO: "AB123456C"},
                     {**names, PASSPORT: "A123", NINO: "AB123456C"})
        self.assertEqual(both["score"], 100)
        cap, = pair({**names, PASSPORT: "A123", NINO: "AB123456C"},
                    {**names, PASSPORT: "A123", NINO: "AC123456A"})
        self.assertEqual(cap["score"], 79)
        self.assertIn("National Insurance Numbers Differ", cap["narrative"])
        no_cap, = pair({**names, PASSPORT: "A123", NINO: "AB123456C"},
                       {**names, PASSPORT: "A124", NINO: "AB123456C"})
        self.assertEqual(no_cap["score"], 100)
        self.assertEqual(pair({COMPANY: " 00123 "}, {COMPANY: "00123"})[0]["score"], 65)
        self.assertEqual(pair({COMPANY: "00123"}, {COMPANY: "0123"}), [])
        self.assertEqual(pair({COMPANY: "n/a"}, {COMPANY: "N/A"}), [])
        company = {COMPANY: "00123", SURNAME: "Example Ltd"}
        self.assertEqual(pair(company, {**company, SURNAME: " Example   LTD "})[0]["score"], 90)
        home = {"Address Line 1": "Flat 1, Example House", "Address Line 2": "Example Street",
                "Address Line 6": "North Wing", POSTCODE: "E1 3DT", "Country": "GB"}
        cap, = pair({**company, **home}, {**company, **home, COMPANY: "09000"})
        self.assertEqual(cap["score"], 35)
        self.assertNotIn("Different usable Company Numbers", cap["narrative"])
        fuzzy, = pair({**company, **home}, {**company, **home, COMPANY: "n/a", SURNAME: "Exampel Ltd"})
        self.assertEqual(fuzzy["score"], 25)
        self.assertEqual(pair({**company, **home}, {**company, **home, COMPANY: "n/a", SURNAME: "Exampel Ltd",
                                                    "Address Line 1": "Flat 2, Example House"}), [])
        self.assertEqual(pair({**company, **home}, {**company, **home, COMPANY: "n/a", SURNAME: "Exampel Ltd",
                                                    "Address Line 2": ""}), [])
        self.assertEqual(pair({**company, **home}, {**home, SURNAME: "Example Ltd"}), [])
        self.assertEqual([dq34.band(i) for i in (59, 60, 79, 80)], ["Low", "Medium", "Medium", "High"])

    def test_grouping_split_repeat_accounts_disputed_values_and_postcode_partial(self):
        rows = [{"SCVID": str(i), FIRST: "Alex", SURNAME: "Smith", DOB: "13051980", POSTCODE: "E1 3DT",
                 "Country": "GB", "Address Line 1": "1 Example Road", "Address Line 2": "Example Town",
                 "Account Number": str(i)} for i in (11001, 11002, 11003)]
        files = [component("ABD", "CustomerAndAccountInformation", 29, rows),
                 component("C", "DetailsOfAccount", 22, [*rows, {**rows[0], "Account Number": "0001"}])]
        def outage(keys):
            self.assertEqual(keys, ["E13DT"])
            raise PostcodeReferenceUnavailable()
        report = validate_submission(files, ["DQ_34", "DQ_23", "FFSTP_12"], outage)
        self.assertTrue(report["partial"])
        group, = report["dq34"]["groups"]
        self.assertEqual((group["id"], group["score"], group["band"]), ("001", 80, "High"))
        self.assertEqual([item["id"] for item in report["results"][INDEX]], [row["SCVID"] for row in rows])
        self.assertEqual(report["gradingAffected"], 0)
        self.assertFalse(report["results"][CHECK_INDEX["DQ_23"]])
        self.assertTrue(any(item["code"] == "FFSTP_12" for item in report["unverified"]))
        with_nino = [{**row, NINO: "AB123456C"} for row in rows]
        independent = validate_submission([component("ABCD", "Full", 51, with_nino)], ["DQ_23", "DQ_34"])
        self.assertEqual(len(independent["results"][CHECK_INDEX["DQ_23"]]), 3)
        self.assertEqual(independent["gradingAffected"], 0)
        disputed = validate_submission([component("ABCD", "Full", 51, [
            rows[0], {**rows[0], FIRST: "Sample", "Account Number": "0001"}, rows[1]
        ])], ["DQ_34"])
        self.assertTrue(disputed["partial"])
        group, = disputed["dq34"]["groups"]
        self.assertEqual(group["score"], 60)
        self.assertIn("First Forename Has Conflicting Submitted Values", group["narrative"])

    def test_overlapping_and_large_indexed_groups(self):
        rows = [{"SCVID": "A", FIRST: "Alex", SURNAME: "Smith"},
                {"SCVID": "B", FIRST: "Alex", SURNAME: "Smith", PASSPORT: "B123"},
                {"SCVID": "C", FIRST: "John", SURNAME: "Taylor", PASSPORT: "B123"}]
        report = run_lab("DQ_34", rows, "", {}, None)
        self.assertEqual([group["members"] for group in report["dq34"]["groups"]], [("a", "b"), ("b", "c")])
        matched = {FIRST: "Alex", SURNAME: "Smith", POSTCODE: "E1 3DT"}
        mixed = run_lab("DQ_34", [{"SCVID": "A", **matched, DOB: "13051980"},
                                 {"SCVID": "B", **matched, DOB: "13051980"},
                                 {"SCVID": "C", **matched}], "", {}, None)["dq34"]["groups"]
        self.assertEqual([(group["members"], group["score"]) for group in mixed], [(("a", "b", "c"), 50)])
        common = duplicate_profile_signature({COMPANY: {""}, FIRST: {"Jane"}, SURNAME: {"Sample"}}, set())
        groups, incomplete = dq34.review_groups({str(i): common for i in range(5_000)}, candidate_limit=1)
        self.assertFalse(incomplete)
        self.assertEqual((len(groups), groups[0]["score"], len(groups[0]["members"])), (1, 35, 5_000))
        groups, incomplete = dq34.review_groups({str(i): common for i in range(4)}, row_limit=3)
        self.assertEqual(groups, [])
        self.assertIn("1 groups were omitted", incomplete[0])
