"""Synthetic checks for the v22 API served alongside existing v20 endpoints."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from scv_v22.submission_import import SCHEMAS
from scv_v22.validation_engine import CHECKS, CHECK_INDEX


def component(role, label, records):
    fields = SCHEMAS[role][-1]
    lines = ["|".join(fields), *["|".join(row.get(field, "") for field in fields) for row in records], "9" * 20]
    return {"name": "123456-20261208090000SCV" + label + ".txt", "source": chr(10).join(lines)}


class V22Tests(unittest.TestCase):
    def test_v22_authenticated_full_custom_and_lab(self):
        codes = [code for code, *_ in CHECKS]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(sum(code.startswith("DQ_") for code in codes), 26)
        self.assertEqual(sum(code.startswith("FFSTP_") for code in codes), 8)
        record = {"SCVID": "SYNTH001", "Title": "Mr", "Customer First Forename": "Alex",
                  "Customer Surname or Company Name": "Example", "National Insurance Number": "AB123456C",
                  "Country": "GB", "Post Code": "AB10 1AB", "Mobile Phone Number": "0100000",
                  "Account Number": "00123456", "Account Status Code": "FFSTP"}
        rows = [record, {**record, "SCVID": "SYNTH002", "National Insurance Number": " ab123456c ", "Account Number": "00876543"}]
        full = [component("ABCD", "Full", rows)]
        split = [component("ABD", "CustomerAndAccountInformation", rows), component("C", "DetailsOfAccount", rows)]
        headers = {"Authorization": "Bearer unit-test-only"}
        def postcode(batch):
            return {"postcode_release": "2026-11", "results": {key: "Found" for key in batch.postcode_keys}}
        with (patch.dict(os.environ, {"SCV_LOOKUP_TOKEN": "unit-test-only"}),
              patch.object(main, "lookup", side_effect=postcode) as lookup, TestClient(main.app) as client):
            self.assertEqual(client.post("/api/v22/submission/validate", json={"files": full}).status_code, 401)
            for files, selected in ((full, None), (split, ["DQ_7", "DQ_23", "FFSTP_12"])):
                response = client.post("/api/v22/submission/inspect", json={"files": files}, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertTrue(response.json()["canValidate"])
                response = client.post("/api/v22/submission/validate", json={"files": files, "selected": selected}, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertTrue(result["complete"])
                self.assertEqual(result["checksRun"], [code for code in codes if selected is None or code in selected])
                self.assertEqual(len(result["results"]), len(codes))
                self.assertFalse(result["results"][CHECK_INDEX["DQ_7"]])
                self.assertEqual([row["cells"][2] for row in result["results"][CHECK_INDEX["DQ_23"]]],
                                 [["AB123456C"], [" ab123456c "]])
                self.assertEqual(lookup.call_args.args[0].postcode_keys, ["AB101AB"])
                self.assertEqual(result["postcodeRelease"], "2026-11")
            response = client.post("/api/v22/lab/run", json={"code": "DQ_7", "records": [record]}, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["findings"], [])


    def test_two_key_lookup_logs_failed_stage(self):
        from unittest.mock import MagicMock

        keys = ["E13DT", "E14RG"]
        with patch.dict(os.environ, {"SCV_LOOKUP_TOKEN": "unit-test-only"}), TestClient(main.app) as client:
            for stage, failure_at in (("database_connection", None), ("reference_release", 1), ("postcode_query", 3)):
                with self.subTest(stage=stage), patch.object(main.psycopg, "connect") as connect:
                    if failure_at is None:
                        connect.side_effect = main.psycopg.OperationalError("synthetic connection error")
                    else:
                        database = connect.return_value.__enter__.return_value
                        results = []
                        for value in (None, ("2026-11",), (True,), None):
                            cursor = MagicMock()
                            cursor.fetchone.return_value = value
                            results.append(cursor)
                        results[failure_at] = main.psycopg.OperationalError("synthetic query error")
                        database.execute.side_effect = results
                    with self.assertLogs("uvicorn.error", level="WARNING") as logs:
                        response = client.post("/postcodes/lookup", json={"postcode_keys": keys},
                                               headers={"Authorization": "Bearer unit-test-only"})
                    self.assertEqual(response.status_code, 503)
                    self.assertIn("stage=" + stage, logs.output[0])
                    self.assertNotIn("synthetic ", logs.output[0])

    def test_v22_postcode_outage_returns_partial_without_dropping_dq(self):
        rows = [{"SCVID": f"SYNTH{i}", "Country": "GB", "Post Code": postcode,
                 "Address Line 1": "Sample street", "Address Line 2": "Sample town", "Mobile Phone Number": "0100"}
                for i, postcode in enumerate(("BF1 0AB", "BF1 0AB", "E1 3DT", "E1 4RG"))]
        rows[0]["Mobile Phone Number"] = "malformed"
        full = [component("ABCD", "Full", rows)]
        with (patch.dict(os.environ, {"SCV_LOOKUP_TOKEN": "unit-test-only"}),
              patch.object(main, "lookup", side_effect=main.HTTPException(503, "Reference unavailable")) as lookup,
              TestClient(main.app) as client):
            response = client.post("/api/v22/submission/validate", json={"files": full, "selected": ["DQ_7", "FFSTP_12"]},
                                   headers={"Authorization": "Bearer unit-test-only"})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertTrue(report["partial"])
        self.assertFalse(report["complete"])
        self.assertEqual(report["gradingAffected"], 0)
        self.assertEqual(report["resultsByScvid"]["total"], 1)
        self.assertEqual(lookup.call_args.args[0].postcode_keys, ["E13DT", "E14RG"])
        self.assertEqual([entry["sources"][0]["value"] for entry in report["unverified"]], ["E1 3DT", "E1 4RG"])
