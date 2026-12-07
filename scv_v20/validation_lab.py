"""Testing Lab adapter using the production Python engine."""
from .validation_engine import (
    ACCOUNT_FIELD_CHECKS, CHECKS, CATALOGUE, IMPORT_REASON, LAYOUT48, ValidationError, evaluate, evaluate_records,
    make_test_file, scvid_key, speech_marks_reason, trim,
)

FIRST = "Customer First Forename"
SURNAME = "Customer Surname or Company Name"
ACCOUNT_CHECKS = frozenset((*ACCOUNT_FIELD_CHECKS, "DQ_38"))


def run_account_check(code, records, check_index, lookup):
    if not records:
        raise ValidationError("The file has headings but no records.")
    # Lab inputs are already structured. Preserve literal characters and whitespace
    # rather than serializing them through the delimited-file importer.
    rows = [[str(record.get(field, "")) for field in LAYOUT48] for record in records]
    result = evaluate_records(LAYOUT48, rows, [code], lookup, physical_rows=range(1, len(rows) + 2))
    headings = CHECKS[check_index][2]
    findings = []
    for row in result["results"][check_index]:
        values = dict(zip(headings, row["cells"]))
        finding = {**row, "reason": "\n".join(values["Failure Description"])}
        if "Field" in values:
            finding.update(field=values["Field"][0], submittedValue="\n".join(values["Submitted Value"]))
        findings.append(finding)
    report = {"findings": findings, "records": result["records"], "severity": CATALOGUE["severityByCheck"][code]}
    if code == "DQ_38":
        report.update(dq38AffectedAccounts=result["dq38AffectedAccounts"],
                      affectedCustomers=result["affectedCustomers"][check_index])
    return report


def run_lab(code, records, file, condition, lookup):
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
        return run_account_check(code, records, codes.index(code), lookup)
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
            findings.extend({"id": scvid, "field": cells[2][0], "reason": reason} for reason in cells[4])
        elif code == "FFSTP_6D":
            findings.append({"id": scvid, "field": "Aggregate Balance", "submittedValue": cells[2][0],
                             "expectedValue": cells[3][0], "difference": cells[4][0], "reason": cells[5][0]})
        elif code == "DQ_1":
            findings.append({"id": scvid, "field": cells[2][0], "reason": "Non-standard characters: " + " ".join(cells[3])})
        elif code == "FFSTP_10":
            findings.extend({"id": scvid, "field": "Title", "reason": "Title is blank and Company Number is blank." if value == "[Blank]" else "Unrecognised title: " + value} for value in cells[2])
        elif code == "FFSTP_9":
            for reason in cells[2]:
                if reason.startswith("First Forename and"):
                    field = FIRST + ", " + SURNAME
                elif reason.startswith(("Surname is blank", "Surname contains")):
                    field = SURNAME
                elif reason.startswith("Surname is populated"):
                    field = FIRST + ", Company Number"
                elif reason.startswith("Numerical"):
                    fields = [FIRST, "Customer Second Forename", "Customer Third Forename", SURNAME]
                    field = ", ".join(name for name in fields if any(
                        scvid_key(record.get("SCVID", "")) == scvid_key(scvid)
                        and (name != SURNAME or not record.get("Company Number", "").strip(" "))
                        and any(char.isdecimal() for char in record.get(name, "")) for record in records))
                else:
                    field = FIRST
                findings.append({"id": scvid, "field": field, "reason": reason})
        elif code == "FFSTP_12":
            for reason in cells[3]:
                field = reason.removesuffix(" is missing") if reason.startswith("Address Line") else "Post Code"
                findings.append({"id": scvid, "field": field, "reason": reason})
        elif code == "FFSTP_2D":
            findings.extend({"id": scvid, "field": finding["field"], "reason": finding["reason"],
                             "reasonCode": finding["reasonCode"], "gradingEligible": finding["gradingEligible"]}
                            for finding in row["findings"])
    return {"findings": findings, "records": result["records"]}
