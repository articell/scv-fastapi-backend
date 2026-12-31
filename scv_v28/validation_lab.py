"""Testing Lab adapter using the production Python engine."""
import csv
from io import StringIO
from types import SimpleNamespace
from .validation_engine import (
    ACCOUNT_FIELD_CHECKS, CUSTOMER_RULE_FIELDS, CHECKS, CATALOGUE, IMPORT_REASON, LAYOUT48, ValidationError, evaluate, evaluate_records,
    make_test_file, scvid_key, speech_marks_reason, trim,
)

FIRST = "Customer First Forename"
SURNAME = "Customer Surname or Company Name"
ACCOUNT_CHECKS = frozenset((*ACCOUNT_FIELD_CHECKS, *CUSTOMER_RULE_FIELDS, "DQ_23", "DQ_28", "DQ_31", "DQ_34", "DQ_37", "DQ_38", "DQ_41", "FFSTP_7", "FFSTP_19"))


def run_account_check(code, records, check_index, lookup, context):
    if not records:
        raise ValidationError("The file has headings but no records.")
    # Lab inputs are already structured. Preserve literal characters and whitespace
    # rather than serializing them through the delimited-file importer.
    physical_rows = [1]
    rows = []
    for i, record in enumerate(records, 2):
        if code == "DQ_23" and not scvid_key(record.get("SCVID", "")):
            continue
        rows.append([str(record.get(field, "")) for field in LAYOUT48])
        physical_rows.append(i)
    result = evaluate_records(LAYOUT48, rows, [code], lookup, physical_rows=physical_rows, context=context,
                              allow_unresolved_scvid=code in {"DQ_34", "DQ_37", "FFSTP_19"})
    headings = CHECKS[check_index][2]
    findings = []
    for row in result["results"][check_index]:
        values = dict(zip(headings, row["cells"]))
        finding = {**row, "reason": "\n".join(values.get("Failure Description", values.get("Qualifying Evidence", [])))}
        if "Field" in values:
            finding.update(field=values["Field"][0], submittedValue="\n".join(values["Submitted Value"]))
        findings.append(finding)
    report = {"findings": findings, "records": len(records), "severity": CATALOGUE["severityByCheck"][code]}
    if result.get("unverified"):
        report["unverified"] = result["unverified"]
    if "firmContext" in result:
        report["firmContext"] = result["firmContext"]
    if "compensationContext" in result:
        report["compensationContext"] = result["compensationContext"]
    if "accountStatusContext" in result:
        report["accountStatusContext"] = result["accountStatusContext"]
        report["affectedCustomers"] = result["affectedCustomers"][check_index]
        report["gradingAffectedCustomers"] = result["gradingAffectedCustomers"][check_index]
    if code == "DQ_31":
        report["addressGroups"] = result["addressGroups"]
    if code == "DQ_23":
        report["ninoGroups"] = result["ninoGroups"]
    if code == "DQ_38":
        report.update(dq38AffectedAccounts=result["dq38AffectedAccounts"],
                      affectedCustomers=result["affectedCustomers"][check_index])
    if code == "DQ_34":
        report["dq34"] = result["dq34"]
    return report


def run_lab(code, records, file, condition, lookup, *, context=None):
    if code == "TQ01" or code.startswith("TQ_"):
        from submission_import import SCHEMAS, validate_submission
        if not records:
            raise ValidationError("The file has headings but no records.")
        components = {}
        for record in records:
            component = record.get("Component", "ABCD").upper()
            if component not in SCHEMAS:
                raise ValidationError("Choose A, B, C, D, ABD or ABCD for the Lab component.")
            components.setdefault(component, []).append(record)
        files = []
        for component, submitted in components.items():
            fields = SCHEMAS[component][-1]
            text = StringIO(newline="")
            writer = csv.writer(text)
            writer.writerow(fields)
            for record in submitted:
                values = [str(record.get(field, "")) for field in fields]
                if component in {"ABCD", "ABD"}:
                    for position, table in ((13, "B"), (26, "C"), (48 if component == "ABCD" else 26, "D")):
                        if position < len(fields) and fields[position] == "SCVID":
                            values[position] = record.get(f"SCVID (Table {table})", record.get("SCVID", ""))
                writer.writerow(values)
            writer.writerow(["9" * 20])
            files.append(SimpleNamespace(name=f"123456-20261219000000SCV{component}.csv",
                                        source=text.getvalue(), assignment=component))
        report = validate_submission(files, [code], context=context)
        if not report.get("partial") and not report.get("complete"):
            raise ValidationError("The Lab components do not form a supported submission.")
        return {"findings": [{**finding, "field": finding["cells"][1][0],
                             "submittedValue": "\n".join(finding["cells"][2]),
                             "reason": finding["cells"][3][0]} for finding in report["results"][next(i for i, check in enumerate(CHECKS) if check[0] == ("TQ_01" if code == "TQ01" else code))]],
                "records": len(records), "severity": CATALOGUE["severityByCheck"]["TQ_01" if code == "TQ01" else code],
                "partial": report["partial"], "integrity": report["integrity"]}
    if code == "DRAFT":
        field, op, value = condition.get("field"), condition.get("op"), condition.get("value", "")
        if field not in CATALOGUE["testFields"] or op not in {"blank", "equals", "contains"}:
            raise ValidationError("Choose a draft field and condition.")
        match = trim(value).lower()
        if op != "blank" and not match:
            raise ValidationError("Enter a match value for the draft condition.")
        findings = []
        for i, record in enumerate(records):
            source = trim(record.get(field, "")).lower()
            matched = not source if op == "blank" else source == match if op == "equals" else match in source
            if matched:
                findings.append({"id": record.get("SCVID") or f"Record {i + 1}", "field": field,
                                 "reason": "Draft condition matched in " + field + "."})
        return {"findings": findings, "records": len(records)}
    if code == "FAILED_IMPORT":
        try:
            return {"findings": [], "records": evaluate(file, [])["records"]}
        except ValidationError as error:
            if error.code != "FAILED_IMPORT":
                raise
            field = "Final line" if str(error) == IMPORT_REASON else "Quotation marks"
            return {"findings": [{"id": "File", "field": field, "reason": str(error)}], "records": 0}
    codes = [check[0] for check in CHECKS]
    if code not in codes:
        raise ValidationError("This check cannot run because its validation logic is unavailable.")
    if code in ACCOUNT_CHECKS:
        return run_account_check(code, records, codes.index(code), lookup, context)
    if code == "FFSTP_5":
        if not records:
            raise ValidationError("The file has headings but no records.")
        findings = []
        for i, record in enumerate(records, 1):
            scvid = record.get("SCVID", "").strip(" ")
            if not scvid:
                raise ValidationError(f"Record {i} is missing an SCVID.")
            for field in LAYOUT48:
                value = record.get(field, "")
                reason = speech_marks_reason(value)
                if reason:
                    findings.append({"id": scvid, "field": field, "submittedValue": value, "reason": reason})
        return {"findings": findings, "records": len(records)}
    result = evaluate(make_test_file(records), [code], lookup)
    findings = []
    for row in result["results"][codes.index(code)]:
        scvid, cells = row["id"], row["cells"]
        if code == "DQ_21":
            findings.append({"id": scvid, "field": cells[2][0], "submittedValue": cells[3][0],
                             "reason": cells[4][0], "sources": row["sources"]})
        elif code in {"DQ_4", "DQ_24", "DQ_27", "FFSTP_4"}:
            finding = {"id": scvid, "field": cells[2][0], "submittedValue": cells[3][0]}
            if row.get("classification"):
                finding["classification"] = row["classification"]
            findings.extend({**finding, "reason": reason} for reason in cells[4])
        elif code == "FFSTP_6D":
            findings.append({"id": scvid, "field": "Aggregate Balance", "submittedValue": cells[2][0],
                             "expectedValue": cells[3][0], "difference": cells[4][0], "reason": cells[5][0],
                             "classification": row.get("classification", "Graded")})
        elif code == "DQ_1":
            findings.append({"id": scvid, "field": cells[2][0], "reason": "Non-standard characters: " + " ".join(cells[3])})
        elif code == "FFSTP_10":
            findings.extend({"id": scvid, "field": "Title", "reason": "Title is blank and Company Number is blank." if value == "[Blank]" else "Unrecognised title: " + value} for value in cells[2])
        elif code == "FFSTP_9":
            for reason in cells[2]:
                if reason.startswith("First Forename"):
                    field = FIRST
                elif reason.startswith("Surname"):
                    field = SURNAME
                else:
                    field = ", ".join(row.get("fields", ()))
                findings.append({"id": scvid, "field": field, "reason": reason,
                                 "sources": [source for source in row.get("sources", ()) if source["field"] == field]})
        elif code == "FFSTP_12":
            for reason in cells[3]:
                field = reason.removesuffix(" is missing") if reason.startswith("Address Line") else "Post Code"
                finding = {"id": scvid, "field": field, "reason": reason}
                if row.get("classification"):
                    finding.update(classification=row["classification"], sources=row.get("sources", []),
                                   submittedValue="\n".join(row.get("submittedValues", {}).get(field, [])))
                findings.append(finding)
        elif code == "FFSTP_2D":
            findings.extend({"id": scvid, "field": finding["field"], "reason": finding["reason"],
                             "reasonCode": finding["reasonCode"], "gradingEligible": finding["gradingEligible"],
                             "classification": "Graded" if finding["gradingEligible"] else "Informational",
                             "submittedValue": "\n".join(finding["submittedValues"]), "sources": finding.get("sources", [])}
                            for finding in row["findings"])
    report = {"findings": findings, "records": result["records"]}
    if result.get("unverified"):
        report["unverified"] = result["unverified"]
    return report
