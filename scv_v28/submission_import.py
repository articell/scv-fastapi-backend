"""Inspect and link headered SCV text components for the local Studio."""

from dataclasses import dataclass
from datetime import datetime
import re

from .validation_engine import CHECK_INDEX, LAYOUT48, LAYOUT51, ValidationError, evaluate_records, parse_text, scvid_key, trim


TABLES = ("A", "B", "C", "D")
A, B, C, D = (LAYOUT51[start:end] for start, end in ((0, 13), (13, 26), (26, 48), (48, 51)))
SCHEMAS = {
    "A": (A,), "B": (B,), "C": (C,), "D": (D,),
    "ABD": (A + B[1:] + D[1:], A + B + D), "ABCD": (LAYOUT48, LAYOUT51),
}
FORMATS = {1: TABLES, 2: ("ABD", "C"), 3: ("ABCD",)}
INTEGRITY_TABLE_NAMES = {
    "A": "Table A (customer details)", "B": "Table B (contact details)",
    "C": "Table C (account details)", "D": "Table D (aggregate balance details)",
    "ABD": "the combined ABD component (customer, contact and aggregate balance details)",
}
LABELS = {
    "customerdetails": "A", "depositordetails": "A", "contactdetails": "B",
    "detailsofaccount": "C", "aggregatebalancedetails": "D",
    "customerandaccountinformation": "ABD", "depositorandaccountinformation": "ABD", "full": "ABCD",
}
FILENAME = re.compile(r"([0-9]{6})-([0-9]{14})(SCV|EXC)(.*)", re.I | re.ASCII)
HEADER_ALIASES = {
    "SCVID": "Single Customer View Record Number",
    "Customer Surname or Company Name": "Surname [or Company Name or Name of Account Holder]",
    "Customer Date of Birth": "Date of Birth",
    "Post Code": "Postcode",
    "Daytime Phone Number": "Main Phone Number",
    "BRRD Marking": "Bank Recovery And Resolution Marking",
    "Account Balance in Sterling": "Account Balance In Sterling",
    "Currency of Account": "Currency Of Account",
    "Account Balance in Original Currency": "Account Balance In Original Currency",
}
COMBINED_OWNERS = {field: owner for owner, fields in zip(TABLES, (A, B, C, D))
                   for field in (fields if owner == "A" else fields[1:])}
FIELD_INDICES = {field: i for i, field in enumerate(LAYOUT48)}
FIELD_OWNERS = tuple(TABLES.index(COMBINED_OWNERS[field]) for field in LAYOUT48)
# FFSTP_6D compares each submitted Aggregate Balance against the account total.
REPEATED_CUSTOMER_FIELDS = tuple(
    field for field in LAYOUT48[1:] if COMBINED_OWNERS[field] != "C" and field != "Aggregate Balance"
)


@dataclass(slots=True)
class Component:
    slot: str
    columns: list
    rows: list


@dataclass(slots=True)
class SourceRow:
    filename: str
    headers: list
    number: int
    values: list
    quotes: dict | None
    columns: dict
    id_columns: tuple

    def reference(self, column):
        return {"filename": self.filename, "row": self.number, "column": column + 1, "field": self.headers[column]}


@dataclass(slots=True)
class AccountRow:
    parts: tuple
    customer: str | None
    disputed: dict[str, tuple[str, ...]] | None = None
    aggregate_blocked: bool = False
    aggregate_context: str = ""

    def has(self, i):
        return i == 0 or self.parts[FIELD_OWNERS[i]] is not None

    def cell(self, i):
        if i == 0:
            return self.identity()
        row = self.parts[FIELD_OWNERS[i]]
        return row, row.columns[LAYOUT48[i]]

    def __len__(self):
        return len(LAYOUT48)

    def __getitem__(self, i):
        row = self.parts[FIELD_OWNERS[i]]
        if row is not None:
            return row.values[row.columns[LAYOUT48[i]]]
        if i == 0:
            row, column = self.identity()
            return row.values[column]
        return ""

    def is_account(self, i):
        return FIELD_OWNERS[i] == 2

    def physical_rows(self):
        first, second, account, total = self.parts
        if first is not None and first is account:
            return (first,)
        if first is not None and first is second:
            return (first, account) if account is not None else (first,)
        return tuple(part for part in (first, second, account, total) if part is not None)

    def identity(self):
        row = self.parts[0] or self.parts[2] or next(part for part in self.parts if part is not None)
        return row, row.id_columns[0]

    def name_and_address_linked(self):
        if self.customer is not None:
            return True
        name, address = self.parts[:2]
        if name is None or name is not address:
            return False
        if len(name.id_columns) == 1:
            return True  # Both sections are submitted under a single identifier field.
        first, second = (scvid_key(name.values[column]) for column in name.id_columns[:2])
        return bool(first) and first == second

    def identifiers(self):
        for row in self.physical_rows():
            for column in row.id_columns:
                yield row.values[column], (row, column)

    def occurrences(self, *, quoted=False, value_filter=None):
        for row in self.physical_rows():
            cells = (row.quotes or {}).items() if quoted else enumerate(row.values)
            for column, value in cells:
                if value_filter is None or value_filter(value):
                    yield FIELD_INDICES[row.headers[column]], value, (row, column)


def component_rows(filename, slot, source, capture_quotes, issues):
    lines = []
    quotes = [] if capture_quotes and any(mark in source for mark in ('"', '“', '”')) else None
    headers, parsed = parse_text(source, physical_rows=lines, quote_rows=quotes)
    expected = next((schema for schema in SCHEMAS[slot] if len(schema) == len(headers)), None)
    if expected is None:
        widths = " or ".join(str(len(schema)) for schema in SCHEMAS[slot])
        raise ValidationError(f"{slot} requires {widths} columns. The header has {len(headers)}.", "FAILED_IMPORT")
    for i, (actual, field) in enumerate(zip(headers, expected), 1):
        if actual != field and actual != HEADER_ALIASES.get(field):
            raise ValidationError(f'{slot}, row {lines[0]}, column {i}: expected the header "{field}".',
                                  "FAILED_IMPORT")
    if not parsed:
        raise ValidationError("The file has headings but no records.", "FAILED_IMPORT")
    non_id_columns = {field: i for i, field in enumerate(expected) if field != "SCVID"}
    id_columns = tuple(i for i, field in enumerate(expected) if field == "SCVID")
    non_id_columns["SCVID"] = id_columns[0]
    rows = []
    for i, (number, values) in enumerate(zip(lines[1:], parsed), 1):
        if len(values) != len(expected):
            issues.append({"code": "FAILED_IMPORT", "message": f"Row {number} has {len(values)} fields. Expected {len(expected)}.",
                           "sources": [{"filename": filename, "row": number}]})
            continue
        rows.append(SourceRow(filename, expected, number, values, quotes[i] if quotes else None,
                              non_id_columns, id_columns))
    return Component(slot, expected, rows)


def issue(issues, code, message, sources=()):
    issues.append({"code": code, "message": message, "sources": list(sources)})


def evidence(row, columns):
    return [dict(row.reference(column), value=row.values[column]) for column in columns]


def link_components(format_number, components, *, preview_only=False):
    issues, keys, indexed, tainted, disputed = [], {}, {}, {}, {}
    unassigned_accounts = False
    by_slot = {component.slot: component for component in components}
    source_components = {id(row): component.slot for component in components for row in component.rows}

    def report(code, message, rows, *, customer=None, columns=None, target=None, unresolved=False):
        finding = {"code": code}
        if not preview_only:
            sources = [source for row in rows for source in evidence(row, columns if columns is not None else row.id_columns)]
            first = rows[0]
            finding.update(message=message, customer=customer, scvid=first.values[first.id_columns[0]], sources=sources)
            finding["component"] = source_components[id(first)]
            if target:
                finding.update(targetComponent=target, unresolvedLink=unresolved)
        issues.append(finding)

    for component in components:
        slot = component.slot
        index = indexed[slot] = {}
        uncertain = tainted[slot] = set()
        for row in component.rows:
            submitted = {scvid_key(row.values[column]) for column in row.id_columns}
            blank_id = "" in submitted
            submitted.discard("")
            if blank_id:
                report("BLANK_SCVID", "A required SCVID is blank. This record cannot be reliably linked to a depositor.", (row,))
            if len(submitted) > 1:
                report("SCVID_CONFLICT", "Repeated SCVIDs disagree within the same record. The correct depositor identifier could not be reliably determined.", (row,))
            if blank_id or len(submitted) != 1:
                uncertain.update(submitted)
                if slot in ("C", "ABCD") and not submitted:
                    unassigned_accounts = True
                continue
            key = submitted.pop()
            if not preview_only:
                keys[id(row)] = key
            index.setdefault(key, []).append(row)
        if slot in ("A", "B", "D", "ABD"):
            for key, rows in index.items():
                if len(rows) > 1:
                    first = rows[0]
                    columns = None if preview_only else tuple(
                        i for i, value in enumerate(first.values)
                        if i in first.id_columns or any(trim(row.values[i]) != trim(value) for row in rows[1:]))
                    report("DUPLICATE_SCVID", f"{slot} has multiple rows for this SCVID.", rows, customer=key, columns=columns)
        elif slot == "ABCD":
            for key, rows in index.items():
                if len(rows) < 2:
                    continue
                first, *remaining = rows
                for field in REPEATED_CUSTOMER_FIELDS:
                    column = first.columns[field]
                    if any(trim(row.values[column]) != trim(first.values[column]) for row in remaining):
                        if not preview_only:
                            disputed.setdefault(key, {})[field] = tuple(dict.fromkeys(row.values[column] for row in rows))
                        report("REPEATED_FIELD_CONFLICT", f"Repeated {field} values for this SCVID disagree.",
                               rows, customer=key, columns=(column,))
    def aggregate_context(row, key, slot):
        if key is None:
            ids = [scvid_key(row.values[column]) for column in row.id_columns]
            if len(set(ids) - {""}) > 1:
                return "This record has conflicting SCVIDs."
            return "This record has a blank required SCVID."
        if unassigned_accounts:
            return "An account with no SCVID could belong to this depositor."
        if key in tainted[slot]:
            return "An account with unresolved SCVIDs could belong to this depositor."
        return ""

    if format_number == 3:
        linked = []
        if not preview_only:
            for row in by_slot["ABCD"].rows:
                key = keys.get(id(row))
                blocked = unassigned_accounts or key is None or key in tainted["ABCD"]
                linked.append(AccountRow((row,) * 4, key, disputed.get(key),
                                         blocked, aggregate_context(row, key, "ABCD") if blocked else ""))
        return issues, linked

    accounts = indexed["C"]
    shared_slots = tuple(slot for slot in FORMATS[format_number] if slot != "C")
    for slot in shared_slots:
        table = INTEGRITY_TABLE_NAMES[slot]
        for key, rows in accounts.items():
            if key not in indexed[slot]:
                message = (f"Conflicting or incomplete SCVIDs in {table} prevent a reliable match to this account."
                           if key in tainted[slot] else f"This account’s SCVID was not found in {table}.")
                report("UNMATCHED_SCVID", message, rows, customer=key, target=slot,
                       unresolved=key in tainted[slot] or any(
                           not all(scvid_key(row.values[column]) for column in row.id_columns)
                           for row in by_slot[slot].rows))
        for key, rows in indexed[slot].items():
            if key not in accounts:
                origin = "" if slot == "A" else f" from {table}"
                report("UNMATCHED_SCVID", f"This customer’s SCVID{origin} was not found in {INTEGRITY_TABLE_NAMES['C']}.",
                       rows, customer=key, target="C", unresolved=key in tainted["C"] or unassigned_accounts)

    if preview_only:
        return issues, []

    def unique(slot, key):
        rows = indexed[slot].get(key, ())
        return rows[0] if len(rows) == 1 and key not in tainted[slot] else None

    linked = []
    used = set()
    for account in by_slot["C"].rows:
        key = keys.get(id(account))
        total_slot = "ABD" if format_number == 2 else "D"
        if format_number == 2:
            shared = unique("ABD", key)
            parts = (shared, shared, account, shared)
        else:
            parts = (unique("A", key), unique("B", key), account, unique("D", key))
        used.update(id(row) for row in parts if row is not None)
        blocked = unassigned_accounts or key is None or key in tainted["C"]
        context = aggregate_context(account, key, "C") if blocked else ""
        if not blocked and parts[3] is None:
            if len(indexed[total_slot].get(key, ())) > 1:
                context = f"Duplicate {total_slot} rows provide competing submitted totals."
            elif key in tainted[total_slot]:
                context = f"The {total_slot} total cannot be linked by SCVID."
            else:
                context = f"The matching {total_slot} total row is missing."
        linked.append(AccountRow(parts, key, aggregate_blocked=blocked, aggregate_context=context))
    for slot in shared_slots:
        for row in by_slot[slot].rows:
            if id(row) in used:
                continue
            parts = tuple(row if owner == slot or (slot == "ABD" and owner != "C") else None for owner in TABLES)
            key = keys.get(id(row))
            context = "This submitted total has no unambiguous account link."
            if key is None and parts[3] is not None:
                context = aggregate_context(row, key, slot)
            elif key is not None and len(indexed[slot][key]) > 1:
                context = f"Duplicate {slot} rows prevent this submitted total from being assigned to the accounts."
            linked.append(AccountRow(parts, key, aggregate_blocked=True, aggregate_context=context))
    return issues, linked


def prepare_submission(files, *, capture_quotes=False, preview_only=False):
    issues, entries, components = [], [], []
    slots, submission_keys = set(), set()
    for file in files:
        filename, source, assignment = file.name, file.source, file.assignment
        entry = {"filename": filename, "component": None, "manual": False}
        entries.append(entry)
        stem, _, ext = filename.rpartition(".")
        matched = FILENAME.fullmatch(stem)
        if matched and matched[3].casefold() == "exc":
            entry["excluded"] = True
            issue(issues, "EXCLUDED_EXC", "Exclusions View file excluded from the SCV submission.", (entry,))
            continue
        if ext.casefold() not in ("csv", "txt"):
            issue(issues, "FILE_TYPE", "Phase 1 accepts headered CSV or TXT files.", (entry,))
            continue
        slot = LABELS.get(matched[4].casefold()) if matched else None
        if matched:
            try:
                datetime.strptime(matched[2], "%Y%m%d%H%M%S")
            except ValueError:
                issue(issues, "FILENAME_TIMESTAMP", "The filename has an invalid creation timestamp.", (entry,))
                continue
            submission_keys.add((matched[1], matched[2]))
            entry.update(frn=matched[1], timestamp=matched[2])
        if slot and assignment and assignment != slot:
            issue(issues, "FILENAME_CONFLICT", f"The filename assigns this file to {slot}.", (entry,))
        if not slot:
            entry["manual"] = True
            slot = assignment
        entry["component"] = slot
        if slot is None:
            issue(issues, "ASSIGN_COMPONENT", "We couldn't determine the submission layout from the file name. Please select the layout for this file.", (entry,))
            continue
        if slot in slots:
            issue(issues, "DUPLICATE_COMPONENT", f"Multiple files are assigned to {slot}.",
                  (item for item in entries if item["component"] == slot))
            continue
        slots.add(slot)
        try:
            component = component_rows(filename, slot, source, capture_quotes, issues)
        except ValidationError as error:
            issue(issues, error.code or "FAILED_IMPORT", str(error), ({"filename": filename},))
            continue
        components.append(component)
        entry.update(columns=len(component.columns), rows=len(component.rows))
    if len({frn for frn, _ in submission_keys}) > 1:
        issue(issues, "MIXED_FRN", "Files have different FRNs.")
    if len({timestamp for _, timestamp in submission_keys}) > 1:
        issue(issues, "MIXED_TIMESTAMP", "Files have different creation timestamps.")
    candidates = [number for number, required in FORMATS.items() if slots <= set(required)] if slots else []
    format_number = candidates[0] if len(candidates) == 1 else None
    missing = list(set(FORMATS[format_number]) - slots) if format_number else []
    if slots and not candidates:
        issue(issues, "INCOMPATIBLE_COMPONENTS", "These files cannot be combined in one submission layout.")
    elif missing:
        issue(issues, "MISSING_COMPONENTS", "Add the missing layout files: " + ", ".join(sorted(missing)) + ".")
    elif not format_number:
        message = ("Add ABD, or add A, B and D. C can be used in either format." if slots == {"C"} else
                   "Add files and select their layouts to identify a complete submission layout.")
        issue(issues, "UNDETERMINED_FORMAT", message)
    blocked = any(item["code"] != "EXCLUDED_EXC" for item in issues)
    integrity, linked = ([], []) if blocked else link_components(format_number, components, preview_only=preview_only)
    preview = {"format": format_number, "files": entries, "missing": sorted(missing),
               "issues": issues, "canValidate": not blocked, "integrityCount": len(integrity)}
    preview["accountStatusCodes"] = list(dict.fromkeys(
        row.values[row.columns["Account Status Code"]] for component in components
        if "Account Status Code" in component.columns for row in component.rows))
    return preview, integrity, linked


def inspect_submission(files):
    preview, _, _ = prepare_submission(files, preview_only=True)
    return preview


TQ01_ACTION = "Please review the conflicting values and ensure the depositor details are consistent across all records for this SCVID."


def report_conflicts(result, integrity):
    """Project existing integrity evidence into selected TQ01 results."""
    grouped = {}
    for issue in integrity:
        if issue["code"] not in {"REPEATED_FIELD_CONFLICT", "DUPLICATE_SCVID"} or issue.get("customer") is None:
            continue
        for source in issue.get("sources", ()):
            field = source["field"]
            if field in REPEATED_CUSTOMER_FIELDS:
                key = (issue["customer"], field)
                group = grouped.setdefault(key, {"id": issue["scvid"], "sources": {}})
                group["sources"][(source["filename"], source["row"], source["column"])] = source
    findings, customers, physical_rows = [], set(), set()
    for (customer, field), group in grouped.items():
        sources = list(group["sources"].values())
        values = list(dict.fromkeys(source["value"] for source in sources))
        if len({trim(value) for value in values}) < 2:
            continue
        customers.add(customer)
        physical_rows.update((source["filename"], source["row"]) for source in sources)
        findings.append({"id": group["id"], "displayId": group["id"].strip(" "),
                         "cells": [[group["id"]], [field], values,
                                   [f"{field} has conflicting values for the same SCVID."], [TQ01_ACTION], []],
                         "sources": sources})
    result["hasRepeatedFieldConflicts"] = bool(findings)
    if "TQ_01" not in result["checksRun"]:
        return
    index = CHECK_INDEX["TQ_01"]
    result["results"][index] = findings
    result["affectedCustomers"][index] = len(customers)
    result["affectedRecords"][index] = len(physical_rows)
    for scvid, codes in result["resultsByScvid"]["rows"]:
        if scvid_key(scvid) in customers:
            codes.append("TQ_01")
    result["resultsByScvid"]["total"] += len(customers)
    affected = {scvid_key(scvid) for scvid, codes in result["resultsByScvid"]["rows"] if codes}
    result["affected"] = max(result["affected"], len(affected))


def validate_submission(files, selected=None, lookup=None, *, context=None):
    if selected is not None:
        selected = list(dict.fromkeys("TQ_01" if code == "TQ01" else code for code in selected))
    preview, integrity, linked = prepare_submission(files, capture_quotes=selected is None or "FFSTP_5" in selected)
    if not preview["canValidate"]:
        return {"complete": False, "submission": preview}
    result = evaluate_records(LAYOUT48, linked, selected, lookup, linked=True, context=context)
    report_conflicts(result, integrity)
    report_integrity_checks(result, integrity)
    partial = bool(integrity or result.get("postcodeReferenceUnavailable") or result.get("dq34", {}).get("incomplete"))
    result.update(complete=not partial, partial=partial, integrity=integrity,
                  submission=preview, accountRecords=sum(row.parts[2] is not None for row in linked),
                  records=sum(file.get("rows", 0) for file in preview["files"]))
    return result


INTEGRITY_CHECKS = {
    "REPEATED_FIELD_CONFLICT": "TQ_01", "BLANK_SCVID": "TQ_02", "SCVID_CONFLICT": "TQ_03",
    "DUPLICATE_SCVID": "TQ_04", "UNMATCHED_SCVID": "TQ_05",
}
INTEGRITY_ACTIONS = {
    "TQ_02": "Please populate the missing SCVID so this record can be linked to the correct depositor.",
    "TQ_03": "Please ensure all SCVID fields within this record identify the same depositor.",
    "TQ_04": "Please review the repeated records and provide one record per SCVID in this component.",
    "TQ_05": "Please review the SCVIDs across the required submission components and ensure the matching records are present and consistent.",
}


def report_integrity_checks(result, integrity):
    present = {"TQ_01"} if result.get("hasRepeatedFieldConflicts") else set()
    for issue in integrity:
        code = INTEGRITY_CHECKS.get(issue["code"])
        if code:
            present.add(code)
        if code == "TQ_01" or code not in result["checksRun"]:
            continue
        component = issue.get("component", "")
        label = INTEGRITY_TABLE_NAMES.get(component, component)
        target = issue.get("targetComponent")
        if code == "TQ_02":
            reason = "A required SCVID is missing."
        elif code == "TQ_03":
            reason = "SCVID values within this record disagree."
        elif code == "TQ_04":
            reason = f"This SCVID appears more than once in {label}."
        else:
            target_label = INTEGRITY_TABLE_NAMES.get(target, target)
            reason = (f"This SCVID could not be reliably matched to {target_label}."
                      if issue.get("unresolvedLink") else f"This SCVID was not found in {target_label}.")
        by_record = {}
        for source in issue["sources"]:
            by_record.setdefault((source["filename"], source["row"]), []).append(source)
        index = CHECK_INDEX[code]
        for references in by_record.values():
            raw_id = issue["scvid"]
            resolved = issue.get("customer")
            display = raw_id.strip(" ") if resolved else "[Unresolved SCVID]"
            fields = list(dict.fromkeys(source["field"] for source in references))
            scope = label + (" → " + INTEGRITY_TABLE_NAMES.get(target, target) if target else "")
            finding = {"id": display, "displayId": display, "customer": resolved,
                       "cells": [[display], [scope + ": " + ", ".join(fields)],
                                 list(dict.fromkeys(source["value"] for source in references)),
                                 [reason], [INTEGRITY_ACTIONS[code]], []], "sources": references}
            result["results"][index].append(finding)
        result["affectedRecords"][index] = len({
            (source["filename"], source["row"])
            for finding in result["results"][index] for source in finding["sources"]})
        customers = {finding["customer"] for finding in result["results"][index] if finding["customer"]}
        result["affectedCustomers"][index] = len(customers)
    result["integrityChecks"] = sorted(present)
    result["unselectedIntegrityChecks"] = sorted(present - set(result["checksRun"]))
    result["unmappedIntegrityIssues"] = sorted({issue["code"] for issue in integrity} - set(INTEGRITY_CHECKS))
    result["integrityPresentation"] = "tq-checks"
    for code in INTEGRITY_ACTIONS:
        index = CHECK_INDEX[code]
        customers = {finding["customer"] for finding in result["results"][index] if finding["customer"]}
        for scvid, failed in result["resultsByScvid"]["rows"]:
            if scvid_key(scvid) in customers and code not in failed:
                failed.append(code)
    result["resultsByScvid"]["total"] = sum(len(failed) for _, failed in result["resultsByScvid"]["rows"])
    result["affected"] = max(result["affected"], sum(bool(failed) for _, failed in result["resultsByScvid"]["rows"]))
