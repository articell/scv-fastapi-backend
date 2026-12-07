"""SCV parsing and validation shared by submissions and the Testing Lab."""
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_UP, localcontext
import json
from pathlib import Path
import re
import unicodedata

CATALOGUE = json.loads((Path(__file__).parent / "catalogue.json").read_text(encoding="utf-8"))
CHECKS = CATALOGUE["checks"]
LAYOUT51 = CATALOGUE["layout51"]
REPEATED = (13, 26, 48)
LAYOUT48 = [field for i, field in enumerate(LAYOUT51) if i not in REPEATED]
FIELD_MAX_LENGTHS = CATALOGUE["fieldMaxLengths"]
LENGTH_CHECK = next(i for i, check in enumerate(CHECKS) if check[0] == "FFSTP_4")
DEPOSIT_CHECK = next(i for i, check in enumerate(CHECKS) if check[0] == "DQ_4")
SPEECH_MARKS_CHECK = next(i for i, check in enumerate(CHECKS) if check[0] == "FFSTP_5")
AGGREGATE_CHECK = next(i for i, check in enumerate(CHECKS) if check[0] == "FFSTP_6D")
JOINT_ACCOUNT_CHECK = next(i for i, check in enumerate(CHECKS) if check[0] == "DQ_21")
CHECK_INDEX = {code: i for i, (code, _, _) in enumerate(CHECKS)}
CONVERSION_CHECK = CHECK_INDEX["DQ_38"]
ACCOUNT_FIELD_CHECKS = ("DQ_2", "DQ_3", "DQ_12", "DQ_14", "DQ_36", "DQ_43", "DQ_44")
GRADING_CHECKS = {i for i, (code, _, _) in enumerate(CHECKS) if code.startswith("FFSTP_") or code == "DQ_34"}
MARKER = "9" * 20
IMPORT_REASON = "Invalid or missing end-of-file marker. Every SCV file must end with exactly twenty consecutive 9s on the final line."
GENERIC = "Please update the missing/incorrectly populated name detail(s) based on whether is an individual or non-personal record"
COMPANY = "Please check if this is a company and update the missing/incorrectly populated name detail(s) based on whether it is an individual or non-personal record"
TITLE_ACTION = "Please confirm whether the Title would be suitable to be used in correspondence and in the payee name for a cheque payment."
NUMERIC = "Numerical characters are found in the name fields for potential individuals. Please check if they are individuals or companies and correct the record accordingly."
PERSONAL_REASON = "First forename is blank. The depositor may potentially be an individual based on other personal fields being populated (Customer 2nd forename, Customer 3rd forename, Date of Birth or NI Number)"
TRIM = "\u0009\u000a\u000b\u000c\u000d \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
UK = re.compile(r"^(?:UK|GB|GBR|U\.?K\.?|UNITED KINGDOM|GREAT BRITAIN|ENGLAND|SCOTLAND|WALES|NORTHERN IRELAND)$", re.I | re.ASCII)
POSTCODE = re.compile(r"^(?:GIR ?0AA|(?:[A-PR-UWYZ][0-9](?:[0-9]|[A-HJKPSTUW])?|[A-PR-UWYZ][A-HK-Y][0-9](?:[0-9]|[ABEHMNPRVWXY])?) ?[0-9][ABD-HJLNP-UW-Z]{2})$")
BFPO_POSTCODE = re.compile(r"BF1 ?[0-9][ABD-HJLNP-UW-Z]{2}")
BFPO_REFERENCE = json.loads(Path(__file__).with_name("bfpo_reference.json").read_text(encoding="utf-8"))
BFPO_KEYS = frozenset(postcode.upper().replace(" ", "") for postcode in BFPO_REFERENCE["postcodes"])
CURRENCY_CODES = frozenset(json.loads(Path(__file__).with_name("currency_reference.json").read_text(encoding="utf-8"))["codes"])
SPACE = "[" + re.escape(TRIM) + "-]+"
PHRASES = ["NO FIXED ADDRESS", "NAME NOT KNOWN", "ADDRESS UNKNOWN", "INVALID ADDRESS",
           "BAD ADDRESS", "NAME UNKNOWN", "NOT PROVIDED", "NO ADDRESS", "NOT KNOWN", "UNKNOWN"]
TIER_ONE = re.compile("|".join(SPACE.join(phrase.split()) for phrase in PHRASES), re.I)
COMMENTS = re.compile(SPACE.join(["HOLD", "MAIL"]) + "|" + SPACE.join(["GONE", "AWAY"]), re.I)
TIER_TWO = re.compile(r"^(?:N/A|NONE|NFA|TBC|TBA|TBD|NULL)$", re.I | re.ASCII)
NAME_FIELDS = {"Customer First Forename", "Customer Second Forename", "Customer Third Forename",
               "Customer Surname or Company Name", "Previous Name"}
JOINT_ACCOUNT_FIELDS = tuple(field for field in LAYOUT48 if field in NAME_FIELDS or field in {"Title", "Account Title"})
JOINT_ACCOUNT_MARKERS = re.compile(r"[-\u2010\u2011\u2013\u2014\u2212,/\\&+]")
JOINT_ACCOUNT_WORDS = re.compile(r"and|or", re.I | re.ASCII)
JOINT_ACCOUNT_REASON = ("Please confirm if this is a joint account. "
                        "For joint accounts, each account holder must be shown as a separate depositor record")
CONTROLS = {0: "NUL", 9: "Tab", 10: "LF", 13: "CR", 160: "Non-breaking space", 8203: "Zero-width space", 65279: "BOM"}
NON_STANDARD_ASCII = re.compile(r"[^\x20-\x7f]")
ADDRESS_FIELDS = {f"Address Line {i}" for i in range(1, 7)}
TEXT_LINE_ENDING = re.compile(r"\r\n|\n|\r")


class ValidationError(ValueError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def trim(value):
    return value.strip(TRIM)


def blank(value):
    return not value.strip(" ")


def title_key(value):
    return value.strip(" ").replace(".", "").lower()


TITLES = {title_key(value) for value in CATALOGUE["titles"]}


def speech_marks_reason(submitted_value):
    if any(mark in submitted_value for mark in ('"', "\u201c", "\u201d")):
        return "Speech marks were found."
    return None


def scvid_key(value):
    return value.strip(" ").casefold()


def parse(source, delimiter, *, submitted_rows=None, physical_rows=None, quote_rows=None):
    if '"' not in source:
        rows = []
        for number, line in enumerate(TEXT_LINE_ENDING.split(source), 1):
            if not line:
                continue
            row = line.split(delimiter)
            rows.append(row)
            if submitted_rows is not None:
                submitted_rows.append(row)
            if physical_rows is not None:
                physical_rows.append(number)
            if quote_rows is not None:
                quote_rows.append({i: value for i, value in enumerate(row) if speech_marks_reason(value)})
        return rows
    rows, row, field = [], [], []
    submitted_row, field_start = [], 0
    quotes = {}
    line = row_start = 1
    quoted = closed = False
    i = 0
    while i < len(source):
        char = source[i]
        if quoted:
            if char != '"':
                field.append(char)
                if char == "\n" or (char == "\r" and source[i + 1:i + 2] != "\n"):
                    line += 1
            elif i + 1 < len(source) and source[i + 1] == '"':
                field.append('"')
                i += 1
            else:
                quoted, closed = False, True
        elif char == delimiter or char in "\r\n":
            row.append("".join(field))
            if submitted_rows is not None:
                submitted_row.append(source[field_start:i])
            if quote_rows is not None:
                token = source[field_start:i]
                if speech_marks_reason(token):
                    quotes[len(row) - 1] = token
            field, closed = [], False
            if char in "\r\n":
                if char == "\r" and i + 1 < len(source) and source[i + 1] == "\n":
                    i += 1
                if len(row) > 1 or row[0]:
                    rows.append(row)
                    if submitted_rows is not None:
                        submitted_rows.append(submitted_row)
                    if physical_rows is not None:
                        physical_rows.append(row_start)
                    if quote_rows is not None:
                        quote_rows.append(quotes)
                line += 1
                row_start = line
                row, submitted_row = [], []
                quotes = {}
            field_start = i + 1
        elif closed:
            raise ValidationError(
                f"Invalid quotation marks in row {row_start}, column {len(row) + 1}: "
                "unexpected text after the closing double quotation mark.", "FAILED_IMPORT")
        elif char == '"' and not field:
            quoted = True
        else:
            field.append(char)
        i += 1
    if quoted:
        raise ValidationError(
            f"Invalid quotation marks in row {row_start}, column {len(row) + 1}: "
            "the opening double quotation mark was not closed.", "FAILED_IMPORT")
    row.append("".join(field))
    if len(row) > 1 or row[0]:
        rows.append(row)
        if submitted_rows is not None:
            submitted_rows.append([*submitted_row, source[field_start:]])
        if physical_rows is not None:
            physical_rows.append(row_start)
        if quote_rows is not None:
            token = source[field_start:]
            if speech_marks_reason(token):
                quotes[len(row) - 1] = token
            quote_rows.append(quotes)
    return rows


def parse_text(source, *, submitted_rows=None, physical_rows=None, quote_rows=None):
    source = source.removeprefix("\ufeff")
    file = re.sub(r"\r?\n\Z", "", source)
    boundary = file.rfind("\n")
    records_text = file[:boundary + 1] if boundary >= 0 else ""
    if file[boundary + 1:] != MARKER or re.search(r"(?:^|\n)9{20}\r?\n", records_text):
        raise ValidationError(IMPORT_REASON, "FAILED_IMPORT")
    header = re.split(r"\r\n|\n|\r", records_text, maxsplit=1)[0]
    separator, width = ",", 0
    for candidate in (",", "|", ";"):
        try:
            parsed = parse(header, candidate)
            candidate_width = len(parsed[0]) if parsed else 0
            if candidate_width > width:
                separator, width = candidate, candidate_width
        except ValidationError:
            pass
    parsed = parse(records_text, separator, submitted_rows=submitted_rows,
                   physical_rows=physical_rows, quote_rows=quote_rows)
    if not parsed:
        raise ValidationError("The file is empty.")
    return parsed[0], parsed[1:]


def parse_file(source, *, submitted_rows=None, physical_rows=None):
    headers, records = parse_text(source, submitted_rows=submitted_rows, physical_rows=physical_rows)
    if len(headers) not in (48, 51):
        raise ValidationError(f"SCV files must have 48 columns or 51 columns for the repeated SCVID layout. This file has {len(headers)} columns.")
    layout = LAYOUT51 if len(headers) == 51 else LAYOUT48
    for i, expected in enumerate(layout):
        if headers[i] != expected:
            raise ValidationError(f'Column {i + 1} must be headed "{expected}". Check the SCV column order.')
    if not records:
        raise ValidationError("The file has headings but no records.")
    return headers, records


def decode_upload(data):
    try:
        return {"source": data.decode("utf-8-sig"), "legacy": False}
    except UnicodeDecodeError:
        # WHATWG windows-1252 preserves undefined bytes as their C1 codepoints.
        source = "".join(bytes([byte]).decode("cp1252", errors="replace") if byte not in {129, 141, 143, 144, 157}
                         else chr(byte) for byte in data)
        try:
            evaluate(source, [])
        except ValidationError as error:
            if error.code == "FAILED_IMPORT":
                raise
            raise ValidationError("This file could not be read as UTF-8 or recognised as a Windows-1252 SCV file. Save a copy as UTF-8 and try again.") from None
        return {"source": source, "legacy": True}


def word_matches(pattern, value, *, word_categories="LN"):
    def word_character(char):
        return unicodedata.category(char)[0] in word_categories
    return [match[0].upper() for match in pattern.finditer(value)
            if (match.start() == 0 or not word_character(value[match.start() - 1]))
            and (match.end() == len(value) or not word_character(value[match.end()]))]


def keywords(value, contextual):
    matches = word_matches(TIER_ONE, value)
    if contextual:
        clean = trim(value)
        if TIER_TWO.fullmatch(clean):
            matches.append(clean.upper())
    return matches


def invalid_label(char):
    code = ord(char)
    if code < 32 or 128 <= code <= 159 or unicodedata.category(char) in {"Cc", "Cf", "Zs", "Zl", "Zp"}:
        return f"[{CONTROLS.get(code, 'Invisible character')} — code {code}]"
    return char


FIRST = "Customer First Forename"
SURNAME = "Customer Surname or Company Name"
PENNY_AMOUNT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]{1,2})?|\.[0-9]{1,2})")
SORT_CODE_FORMAT = re.compile(r"[0-9]{6}|[0-9]{2}([ -])[0-9]{2}\1[0-9]{2}")
COMPLETE_IBAN = re.compile(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}")
BIC_FORMAT = re.compile(r"[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?")
IBAN_LENGTHS = CATALOGUE["ibanReference"]["lengths"]
REPEATED_ACCOUNT_REASON = "Aggregate Balance could not be verified because repeated customer/account rows require review."
CURRENCY = "Currency of Account"
ORIGINAL_BALANCE = "Account Balance in Original Currency"
EXCHANGE_RATE = "Exchange Rate"
STERLING_BALANCE = "Account Balance in Sterling"
CONVERSION_INPUTS = (ORIGINAL_BALANCE, EXCHANGE_RATE, STERLING_BALANCE)
CONVERSION_FIELDS = (CURRENCY, *CONVERSION_INPUTS)
ACCOUNT_FIELDS = ("Sort Code", "Account Number", "IBAN", "BIC")
ACCOUNT_PRESENCE_RULES = {
    "DQ_36": ("Account Number", "Account Number is missing."),
    "DQ_43": ("Product Name", "Product Name is missing."),
    "DQ_44": ("Exclusion Type", "Exclusion Type must be blank in an SCV submission."),
}


def account_field_findings(get, selected):
    for code in selected:
        if code == "DQ_2":
            value = trim(get(CURRENCY))
            if value and (not value.isascii() or value.upper() not in CURRENCY_CODES):
                yield code, CURRENCY, "Currency of Account contains an invalid currency code. Please populate a valid three-letter currency code."
        elif code == "DQ_3":
            for field in (CURRENCY, ORIGINAL_BALANCE, EXCHANGE_RATE):
                if not trim(get(field)):
                    yield code, field, f"{field} is blank. Please populate the field."
        elif code == "DQ_12":
            field = "Sort Code"
            if not re.fullmatch(r"[0-9]{6}", trim(get(field))):
                yield code, field, "Invalid Sort Code"
        elif code == "DQ_14":
            field = "Recent Transactions"
            value = trim(get(field)).upper()
            if not value:
                yield code, field, "Recent Transactions is missing; enter YES or NO."
            elif value not in {"YES", "NO"}:
                yield code, field, "Recent Transactions must contain YES or NO."
        else:
            field, message = ACCOUNT_PRESENCE_RULES[code]
            if bool(trim(get(field))) == (code == "DQ_44"):
                yield code, field, message


def finite_decimal(value):
    try:
        amount = Decimal(trim(value))
    except InvalidOperation:
        return None
    if amount.is_finite():
        return amount if amount else Decimal(0)
    return None


def sterling_conversion(original, rate, submitted):
    # Reserve a carry digit for rounding and retain all submitted fractional digits for the difference.
    places = max(2, -submitted.as_tuple().exponent)
    digits = max(1, submitted.adjusted() + 1, original.adjusted() + rate.adjusted() + 2 if original else 1)
    if digits + places > 32764:  # The formatted result must fit in an Excel cell.
        return None
    with localcontext() as context:
        context.prec = max(digits + places + 1, len(original.as_tuple().digits) + len(rate.as_tuple().digits))
        try:
            calculated = (original * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return calculated, (calculated - submitted).copy_abs()
        except DecimalException:
            return None


def exchange_rate_input(value):
    if not trim(value):
        return "blankRate", None
    rate = finite_decimal(value)
    if rate is None:
        return "invalidRate", None
    return ("nonPositiveRate" if rate <= 0 else None), rate


def exchange_rate_reason(gbp, skipped, rate):
    if gbp:
        if skipped == "blankRate":
            return "Exchange Rate is blank. Please populate 1 for an account denominated in GBP."
        return None if rate == 1 else "Exchange Rate must be 1 for an account denominated in GBP."
    return {
        "blankRate": "Exchange Rate is blank. Please populate a valid exchange rate.",
        "nonPositiveRate": "Exchange Rate must be greater than zero. Please populate a valid exchange rate.",
        "invalidRate": "Exchange Rate must be a valid number greater than zero.",
    }.get(skipped)


def balance_input(value):
    if not trim(value):
        return "is blank.", None
    amount = finite_decimal(value)
    return ("is not a usable numeric value." if amount is None else None), amount


def account_conversion(get, disputed):
    def candidates(field, interpret):
        return {interpret(get(field)), *(interpret(value) for value in disputed.get(field, ()))}

    unresolved = []
    findings = []
    rate_inputs = candidates(EXCHANGE_RATE, exchange_rate_input)
    gbp = candidates(CURRENCY, lambda value: trim(value).upper() == "GBP")
    reasons = {exchange_rate_reason(is_gbp, skipped, rate) for is_gbp in gbp for skipped, rate in rate_inputs}
    if len(reasons) > 1:
        unresolved.append(((CURRENCY, EXCHANGE_RATE), "Exchange rate requirement"))
    else:
        reason, = reasons
        if reason:
            findings.append(("rate", reason))

    balances = {field: candidates(field, balance_input) for field in (ORIGINAL_BALANCE, STERLING_BALANCE)}
    defects = []
    for field, inputs in balances.items():
        problems = {problem for problem, _ in inputs}
        if len(problems) == 1:
            problem, = problems
            if problem:
                defects.append(f"Reconciliation could not be performed because {field} {problem}")
    if defects:
        findings.append(("balance-inputs", " ".join(defects)))

    originals, submitted = balances.values()
    if any(len(values) != 1 for values in (originals, rate_inputs, submitted)):
        unresolved.append((CONVERSION_INPUTS, "Sterling reconciliation"))
        return findings, unresolved, "", ""
    (rate_problem, rate), = rate_inputs
    (_, original), = originals
    (_, sterling), = submitted
    if rate_problem or defects:
        return findings, unresolved, "", ""
    amounts = sterling_conversion(original, rate, sterling)
    if amounts is None:
        findings.append(("calculation-range", "Reconciliation could not be performed because the amounts exceed the supported calculation range."))
        return findings, unresolved, "", ""
    calculated, difference = amounts
    if difference:
        findings.append(("conversion", "Account Balance in Original Currency multiplied by Exchange Rate does not match Account Balance in Sterling."))
    return findings, unresolved, format(calculated, "f"), format(difference, "f")


def penny_amount(value):
    amount = trim(value)
    return Decimal(amount) if PENNY_AMOUNT.fullmatch(amount) else None


def valid_iban(iban):
    if not COMPLETE_IBAN.fullmatch(iban) or len(iban) != IBAN_LENGTHS.get(iban[:2]):
        return False
    if not 2 <= int(iban[2:4]) <= 98:
        return False
    # ISO IBAN checksum: move country and check digits to the end, then expand letters.
    reordered = iban[4:] + iban[:4]
    digits = "".join(str(ord(char) - 55) if char.isalpha() else char for char in reordered)
    return int(digits) % 97 == 1


def account_identifiers(sort_code, account_number, iban, bic):
    sort_code, account_number = trim(sort_code), trim(account_number)
    malformed = []
    if account_number and SORT_CODE_FORMAT.fullmatch(sort_code):
        return ("sort", re.sub(r"[ -]", "", sort_code), account_number), malformed
    iban = trim(iban).replace(" ", "")
    if iban:
        if iban.isascii() and valid_iban(iban.upper()):
            return ("iban", iban.upper()), malformed
        malformed.append("IBAN")
    bic = trim(bic)
    if bic:
        if not (bic.isascii() and BIC_FORMAT.fullmatch(bic.upper())):
            malformed.append("BIC")
        elif account_number:
            return ("bic", bic.upper(), account_number), malformed
    return None, malformed


def aggregate_findings(records, index, row_indices, *, compare=True):
    entries = []
    seen_accounts = set()
    repeated = False
    for row_index in row_indices:
        record = records[row_index]
        get = lambda field: record[index[field]]
        identity, malformed = account_identifiers(get("Sort Code"), get("Account Number"), get("IBAN"), get("BIC"))
        submitted = get("Aggregate Balance")
        for field in malformed:
            yield (row_index, submitted, "", "", f"{field} is malformed; please review the account identifier.",
                   False, (field,))
        if identity is not None:
            repeated |= identity in seen_accounts
            seen_accounts.add(identity)
        entries.append((row_index, get("Account Balance in Sterling"), submitted))

    amounts = [penny_amount(sterling) for _, sterling, _ in entries]
    balances = ("Aggregate Balance", "Account Balance in Sterling")
    if repeated or any(amount is None for amount in amounts):
        reason = REPEATED_ACCOUNT_REASON if repeated else (
            "Aggregate Balance could not be verified because an Account Balance in Sterling is blank or invalid.")
        fields = ("Aggregate Balance", "Sort Code", "Account Number", "IBAN", "BIC") if repeated else balances
        for row_index, _, submitted in entries:
            yield row_index, submitted, "", "", reason, False, fields
        return

    # Include enough digits for the largest input and any carry from summing the group.
    with localcontext() as context:
        max_input_length = max(len(value) for _, sterling, submitted in entries for value in (sterling, submitted))
        context.prec = max_input_length + len(str(len(entries))) + 4
        expected = sum((amount for amount in amounts if amount > 0), Decimal(0))
        expected_text = f"{expected:.2f}"
        for row_index, _, submitted in entries:
            if not compare:
                yield row_index, submitted, expected_text, "", None, False, balances
                continue
            actual = penny_amount(submitted)
            if actual is None:
                yield (row_index, submitted, expected_text, "",
                       "Aggregate Balance could not be verified because the submitted Aggregate Balance is blank or invalid.",
                       False, balances)
            elif actual != expected:
                yield (row_index, submitted, expected_text, f"{abs(actual - expected):.2f}",
                       "Submitted Aggregate Balance differs from the sum of positive Account Balances in Sterling.",
                       True, balances)


def evaluate(source, selected=None, lookup=None):
    submitted_rows = [] if selected is None or "FFSTP_5" in selected else None
    with_sources = {"DQ_21", "DQ_38", *ACCOUNT_FIELD_CHECKS}
    physical_rows = [] if selected is None or with_sources.intersection(selected) else None
    headers, records = parse_file(source, submitted_rows=submitted_rows, physical_rows=physical_rows)
    return evaluate_records(headers, records, selected, lookup, submitted_rows=submitted_rows,
                            physical_rows=physical_rows)


def evaluate_records(headers, records, selected=None, lookup=None, *, submitted_rows=None, linked=False,
                     physical_rows=None):
    selected = [check[0] for check in CHECKS] if selected is None else selected
    if any(code not in {check[0] for check in CHECKS} for code in selected):
        raise ValidationError("An unavailable validation check was selected.")
    enabled = [check[0] in selected for check in CHECKS]
    account_checks = tuple(code for code in ACCOUNT_FIELD_CHECKS if code in selected)
    conversion_enabled = enabled[CONVERSION_CHECK]
    index = {heading: headers.index(heading) for heading in headers}
    buckets = [{} for _ in CHECKS]
    affected_records = [set() for _ in CHECKS]
    grading_affected_records = [set() for _ in CHECKS]
    display_ids, affected = {}, set()
    grading_affected = set()
    affected_customers = [set() for _ in CHECKS]
    grading_customers = [set() for _ in CHECKS]
    result_sources = {}
    postcode_rows = {}
    aggregate_rows = {}
    unverified = {}
    conversion_accounts = set()

    def identity(record):
        if linked:
            source, column = record.identity()
            return record.customer, source.values[column]
        raw = record[index["SCVID"]]
        return scvid_key(raw), raw.strip(" ")

    def withhold(check, record, scvid, fields, message, comparison):
        sources = tuple(record.cell(index[field]) for field in fields if record.has(index[field]))
        scope = ("customer", record.customer)
        if record.customer is None:
            source, _ = record.identity()
            scope = ("source", source.filename, source.number)
        elif check == AGGREGATE_CHECK and record.parts[2] is None:
            source, _ = record.identity()
            scope = ("source", source.filename, source.number)
        elif check != AGGREGATE_CHECK and sources:
            # Address comparisons belong to the address row, even when it is shared by split accounts.
            source, _ = sources[-1] if check == 5 else sources[0]
            scope = ("source", source.filename, source.number)
        key = (check, scope, fields, message, comparison)
        finding = unverified.setdefault(key, {"code": CHECKS[check][0], "customer": record.customer,
                                             "scvid": scvid, "fields": fields, "message": message,
                                             "outcome": "Could not verify", "scope": scope, "comparison": comparison})
        add_sources(finding, sources or (record.identity(),), include_values=True)

    def add_sources(finding, sources, *, include_values=False):
        seen = result_sources.setdefault(id(finding), set())
        for source_row, column in sources:
            key = (source_row.filename, source_row.number, column)
            if key not in seen:
                seen.add(key)
                reference = source_row.reference(column)
                if include_values:
                    reference["value"] = source_row.values[column]
                finding.setdefault("sources", []).append(reference)

    def flag(check, record_index, scvid, group, cells, fields=(), grading_eligible=True,
             *, source_fields=(), sources=None):
        record = records[record_index]
        customer = record.customer if linked else scvid_key(scvid)
        if customer is not None:
            affected_customers[check].add(customer)
            affected.add(customer)
        eligible = grading_eligible and check in GRADING_CHECKS
        if eligible and customer is not None:
            grading_customers[check].add(customer)
            grading_affected.add(customer)
        key = json.dumps([customer if customer is not None else record_index, group], ensure_ascii=False)
        if key not in buckets[check]:
            buckets[check][key] = {"id": scvid, "displayId": display_ids.get(customer, "[Unresolved SCVID]"),
                                   "cells": [[] for _ in cells]}
        if fields:
            affected_fields = buckets[check][key].setdefault("fields", [])
            submitted_values = buckets[check][key].setdefault("submittedValues", {})
            for field in fields:
                if field not in affected_fields:
                    affected_fields.append(field)
                value = records[record_index][index[field]]
                display_value = value if trim(value) else "[BLANK]"
                values = submitted_values.setdefault(field, [])
                if display_value not in values:
                    values.append(display_value)
        if linked:
            if sources is None:
                sources = tuple(records[record_index].cell(index[field])
                                for field in (source_fields or fields) if record.has(index[field]))
            if not sources:
                sources = (record.identity(),)
            add_sources(buckets[check][key], sources)
            row_ids = ((row.filename, row.number) for row, _ in sources)
        else:
            row_ids = (record_index,)
        for row_id in row_ids:
            affected_records[check].add(row_id)
            if eligible:
                grading_affected_records[check].add(row_id)
        for previous, values in zip(buckets[check][key]["cells"], cells):
            for value in values:
                if value not in previous:
                    previous.append(value)
        return buckets[check][key]

    for record_index, record in enumerate(records):
        if len(record) != len(headers):
            raise ValidationError(f"Record {record_index + 1} has {len(record)} fields. Expected {len(headers)}.")
        get = lambda heading: record[index[heading]]
        sparse = linked and None in record.parts
        has = lambda field: not sparse or record.has(index[field])
        disputed = record.disputed if linked else None

        def resolved(field, interpret):
            if not has(field):
                return None
            value = interpret(get(field))
            if disputed and any(interpret(candidate) != value for candidate in disputed.get(field, ())):
                return None
            return value

        customer, scvid = identity(record)
        if not linked and not customer:
            raise ValidationError(f"Record {record_index + 1} is missing an SCVID.")
        if len(headers) == 51 and any(scvid_key(record[i]) != customer for i in REPEATED):
            raise ValidationError(f"Record {record_index + 1} has inconsistent repeated SCVID values.")
        if customer is not None:
            display_ids.setdefault(customer, scvid.strip(" "))
        status, title = get("Account Status Code"), get("Title")
        if (account_checks or conversion_enabled) and has("Account Number"):
            account_number = get("Account Number")

            def flag_account(check, group, cells, source_fields):
                source_fields = tuple(dict.fromkeys((*source_fields, "Account Number")))
                finding = flag(check, record_index, scvid, (record_index, group), cells,
                               grading_eligible=False, source_fields=source_fields)
                finding["accountNumber"] = account_number
                if not linked and physical_rows is not None:
                    finding["sources"] = [
                        {"row": physical_rows[record_index + 1], "column": index[field] + 1, "field": field}
                        for field in source_fields
                    ]

            for code, field, reason in account_field_findings(get, account_checks):
                flag_account(CHECK_INDEX[code], field, [[scvid], [status], [field], [get(field)], [reason], []],
                             (field,))
            if conversion_enabled:
                findings, unresolved, calculated, difference = account_conversion(get, disputed or {})
                for fields, comparison in unresolved:
                    withhold(CONVERSION_CHECK, record, scvid, fields,
                             f"{comparison} could not be reliably determined because the submitted inputs disagree.",
                             comparison)
                if findings:
                    account, _ = account_identifiers(*(get(field) for field in ACCOUNT_FIELDS))
                    conversion_accounts.add((customer, account) if customer is not None and account else record_index)
                    for group, reason in findings:
                        cells = [[scvid], [status], [account_number], [get(CURRENCY)], [get(ORIGINAL_BALANCE)],
                                 [get(EXCHANGE_RATE)], [get(STERLING_BALANCE)], [calculated], [difference], [reason], []]
                        flag_account(CONVERSION_CHECK, group, cells, CONVERSION_FIELDS)
        if enabled[AGGREGATE_CHECK]:
            if not linked or not record.aggregate_blocked:
                aggregate_rows.setdefault(customer, []).append(record_index)
            elif has("Account Balance in Sterling") or has("Aggregate Balance"):
                withhold(AGGREGATE_CHECK, record, scvid, ("Aggregate Balance", "Account Balance in Sterling"),
                         "Aggregate Balance could not be verified because the complete account set or submitted total is uncertain. "
                         + record.aggregate_context, "Aggregate Balance reconciliation")
                if has("Account Balance in Sterling"):
                    _, malformed = account_identifiers(*(get(field) for field in ("Sort Code", "Account Number", "IBAN", "BIC")))
                    for field in malformed:
                        reason = f"{field} is malformed; please review the account identifier."
                        flag(AGGREGATE_CHECK, record_index, scvid, [record_index, field],
                             [[scvid], [status], [get("Aggregate Balance")], [], [], [reason]],
                             grading_eligible=False, source_fields=(field,))
        if enabled[JOINT_ACCOUNT_CHECK]:
            for field in JOINT_ACCOUNT_FIELDS:
                value = get(field)
                if not (JOINT_ACCOUNT_MARKERS.search(value)
                        or word_matches(JOINT_ACCOUNT_WORDS, value, word_categories="LMN")):
                    continue
                # Depositor fields can be copied across accounts. Keep all source locations
                # on one field finding, and keep each affected account's title distinct.
                group = [record_index, field] if field == "Account Title" else [field, value]
                finding = flag(JOINT_ACCOUNT_CHECK, record_index, scvid, group,
                               [[scvid], [status], [field], [value], [JOINT_ACCOUNT_REASON], []],
                               grading_eligible=False, source_fields=(field,))
                if physical_rows is not None:
                    finding.setdefault("sources", []).append({
                        "row": physical_rows[record_index + 1], "column": index[field] + 1, "field": field
                    })
        first, second, third, surname = [get(field) for field in [
            "Customer First Forename", "Customer Second Forename", "Customer Third Forename", "Customer Surname or Company Name"]]
        company_blank = resolved("Company Number", blank) if enabled[1] or enabled[2] or enabled[5] else None
        if enabled[0]:
            findings = []
            if linked and record.parts[2] is not None and not has("Aggregate Balance"):
                withhold(0, record, scvid, ("Aggregate Balance", "Compensatable Amount"),
                         "Submitted balance values could not be reliably determined.", "Blank, zero or negative balances")
            for label in ("Aggregate Balance", "Compensatable Amount"):
                if not has(label):
                    continue
                value = get(label)
                if blank(value):
                    reason_code = "missing"
                elif not re.fullmatch(r" *[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+) *", value):
                    continue
                else:
                    if not re.search("[1-9]", value):
                        reason_code = "zero"
                    elif value.lstrip(TRIM).startswith("-"):
                        reason_code = "negative"
                    else:
                        continue
                reason = label + " is " + reason_code
                if reason_code == "zero":
                    reason += "—reported for review; may be valid"
                findings.append({"field": label, "reasonCode": reason_code, "reason": reason,
                                 "gradingEligible": reason_code in {"missing", "negative"},
                                 "accountStatusCodes": [status],
                                 "submittedValues": [value if reason_code != "missing" else "[BLANK]"]})
            if findings:
                row = flag(0, record_index, scvid, "", [[scvid], [f["reason"] for f in findings]],
                           grading_eligible=any(f["gradingEligible"] for f in findings),
                           source_fields=tuple(f["field"] for f in findings))
                grouped = row.setdefault("findings", [])
                for finding in findings:
                    existing = next((item for item in grouped if
                                     (item["field"], item["reasonCode"]) ==
                                     (finding["field"], finding["reasonCode"])), None)
                    if existing is None:
                        grouped.append(finding)
                        existing = finding
                    else:
                        for key in ("accountStatusCodes", "submittedValues"):
                            value = finding[key][0]
                            if value not in existing[key]:
                                existing[key].append(value)
                    if linked:
                        cell = record.cell(index[finding["field"]])
                        add_sources(existing, (cell,))
        if enabled[1]:
            reasons, actions, fields = [], [], []
            personal_fields = ("Customer Second Forename", "Customer Third Forename", "Customer Date of Birth",
                               "National Insurance Number")

            def name_failure(reason, affected_fields, action=GENERIC):
                reasons.append(reason)
                actions.append(action)
                fields.extend(affected_fields)

            if not has(SURNAME) and linked and record.parts[2] is not None:
                withhold(1, record, scvid, (FIRST, SURNAME), "First forename and surname could not be reliably determined.",
                         "Minimum forename and surname requirements")
            if has(SURNAME) and blank(surname):
                if has(FIRST) and blank(first):
                    name_failure("First Forename and Surname are blank", [FIRST, SURNAME])
                else:
                    name_failure("Surname is blank", [SURNAME])
            elif has(SURNAME) and has(FIRST) and blank(first):
                personal = [resolved(field, blank) for field in personal_fields]
                if False in personal:
                    name_failure(PERSONAL_REASON, [FIRST])
                elif None in personal or company_blank is None:
                    withhold(1, record, scvid, (*personal_fields, "Company Number"),
                             "Personal or company details are needed to assess the blank first forename.",
                             "First forename requirement")
                elif company_blank:
                    name_failure("Surname is populated, but First Forename and Company Number fields are blank.", [FIRST, "Company Number"], COMPANY)
            name = surname.strip(" ")
            if len(name) == 1 and unicodedata.category(name).startswith("L"):
                name_failure("Surname contains only one letter. Please check this is correct.", [SURNAME])
            has_digit = lambda value: any(unicodedata.category(char) == "Nd" for char in value)
            numeric_fields = [field for field, value in (
                (FIRST, first), ("Customer Second Forename", second), ("Customer Third Forename", third),
            ) if has_digit(value)]
            if has_digit(surname):
                if company_blank is None:
                    withhold(1, record, scvid, ("Company Number", SURNAME), "The company number is needed to assess digits in the surname.",
                             "Digits in surname of a potential individual")
                elif company_blank:
                    numeric_fields.append(SURNAME)
            if numeric_fields:
                name_failure(NUMERIC, numeric_fields)
            if reasons:
                flag(1, record_index, scvid, "", [[scvid], [status], reasons, actions], fields)
        if enabled[2]:
            title_blank = blank(title)
            if (linked and ((not has("Title") and record.parts[2] is not None)
                            or (has("Title") and title_blank and company_blank is None))):
                explanation = ("Company number could not be reliably determined for the submitted blank title."
                               if has("Title") else "Title or company number could not be reliably determined.")
                withhold(2, record, scvid, ("Title", "Company Number"),
                         explanation, "Title requirement")
            invalid = company_blank if title_blank else title_key(title) not in TITLES
            if has("Title") and invalid:
                flag(2, record_index, scvid, "", [[scvid], [status], ["[Blank]" if title_blank else title], [TITLE_ACTION]],
                     source_fields=("Title",))
        if enabled[4]:
            postcode = trim(get("Post Code"))

            def flag_address(reason, field="Post Code"):
                flag(4, record_index, scvid, reason, [[scvid], [status], [postcode or "[Blank]"], [reason]], [field])

            for field in ("Address Line 1", "Address Line 2"):
                if has(field) and not trim(get(field)):
                    flag_address(field + " is missing", field)
            upper = postcode.upper()
            if not has("Post Code"):
                if linked and record.parts[2] is not None:
                    withhold(4, record, scvid, ("Address Line 1", "Address Line 2", "Post Code", "Country"),
                             "Address and postcode could not be reliably determined.", "Mandatory address and postcode requirements")
            elif upper.startswith("BF1"):
                if not re.fullmatch("[A-Za-z0-9 ]+", postcode) or not BFPO_POSTCODE.fullmatch(upper):
                    flag_address("UK postcode has an invalid format")
                elif upper.replace(" ", "") not in BFPO_KEYS:
                    flag_address("BFPO postcode is not in the reference list; manual verification required.")
            else:
                uk_country = resolved("Country", lambda value: not trim(value) or bool(UK.fullmatch(trim(value))))
                if uk_country is None:
                    withhold(4, record, scvid, ("Country", "Post Code"),
                             "The UK postcode requirement depends on the disputed country.", "UK postcode requirement")
                elif uk_country:
                    if not postcode:
                        flag_address("UK postcode is missing")
                    elif not re.fullmatch("[A-Za-z0-9 ]+", postcode) or not POSTCODE.fullmatch(upper):
                        flag_address("UK postcode has an invalid format")
                    else:
                        key = upper.replace(" ", "")
                        postcode_rows.setdefault(key, []).append((record_index, scvid, status, postcode))
        if enabled[5] or enabled[6]:
            name_fields = (FIRST, "Customer Second Forename", "Customer Third Forename", SURNAME, "Company Number")
            # The depositor-name comparison applies only to identifiable personal names.
            names = [resolved(field, lambda value: trim(value).upper()) for field in name_fields[:4]] if enabled[5] else []
            name_linked = not linked or record.name_and_address_linked()
            name_excluded = not enabled[5] or (name_linked and (names[0] == "" or names[3] == "" or company_blank is False))
            name_known = name_linked and company_blank is not None and None not in names
            full_name = " ".join(value for value in names if value) if name_known and not name_excluded else ""
            missing_lines = []
            unresolved_lines = []
            if linked and enabled[5] and not has("Address Line 1") and record.parts[2] is not None:
                withhold(5, record, scvid, ("Address Line 1",), "Address details could not be reliably determined.",
                         "Address formatting without a linked address")
            for i, (heading, value) in enumerate(zip(headers, record)):
                address = heading in ADDRESS_FIELDS
                if sparse and not record.has(i):
                    continue
                if not enabled[6] and not address:
                    continue
                matches = keywords(value, address or heading in NAME_FIELDS) if value else []
                if enabled[6]:
                    if linked and heading == "SCVID" and record.customer is None:
                        for submitted_id, source in record.identifiers():
                            for match in keywords(submitted_id, False):
                                reason = "NFFSTP keyword found: " + match
                                flag(6, record_index, scvid, [i, submitted_id, reason],
                                     [[scvid], [status], [heading], [submitted_id], [reason]], sources=(source,))
                        continue
                    for match in matches:
                        reason = "NFFSTP keyword found: " + match
                        group = [record_index, i, value, reason] if linked and record.is_account(i) else [i, value, reason]
                        flag(6, record_index, scvid, group, [[scvid], [status], [heading], [value], [reason]], source_fields=(heading,))
                if not address or not enabled[5]:
                    continue

                def report_address(reason):
                    flag(5, record_index, scvid, [i, value, reason], [[scvid], [status], [heading], [value], [reason]], source_fields=(heading,))

                if int(heading[-1]) >= 3:
                    if trim(value):
                        if missing_lines:
                            report_address("Address line gap. Missing: " + ", ".join(missing_lines))
                        if unresolved_lines:
                            withhold(5, record, scvid, (*unresolved_lines, heading),
                                     "An address line gap depends on disputed preceding address lines.", f"Address gap before {heading}")
                    line_blank = resolved(heading, lambda submitted: not trim(submitted)) if disputed else not trim(value)
                    if line_blank is None:
                        unresolved_lines.append(heading)
                    elif line_blank:
                        missing_lines.append(heading)
                for match in matches + word_matches(COMMENTS, value):
                    report_address("Address placeholder or comment: " + match)
                if trim(value) and not re.match(r"^(?:C/O|CARE OF)\s", trim(value), re.I):
                    if full_name and trim(value).upper() == full_name:
                        report_address("Address line contains the depositor’s name")
                    elif not name_known and not name_excluded:
                        explanation = "The depositor-name comparison depends on missing or disputed name details."
                        if not name_linked and has(FIRST):
                            profile, _ = record.cell(index[FIRST])
                            ids = {scvid_key(profile.values[column]) for column in profile.id_columns[:2]}
                            cause = "Conflicting SCVIDs prevent" if len(ids - {""}) > 1 else "A missing SCVID prevents"
                            explanation = (f"{cause} confirmation that the name and address belong to the same depositor. "
                                           "The depositor-name comparison could not be verified.")
                        withhold(5, record, scvid, (*name_fields, heading),
                                 explanation, f"Name-to-address comparison for {heading}")
        if enabled[3]:
            occurrences = record.occurrences(value_filter=NON_STANDARD_ASCII.search) if linked else (
                (i, value, None) for i, value in enumerate(record) if NON_STANDARD_ASCII.search(value))
            for i, value, source in occurrences:
                invalid = list(dict.fromkeys(invalid_label(char) for char in value if ord(char) < 32 or ord(char) > 127))
                if invalid:
                    group = [record_index, i] if linked and record.is_account(i) else i
                    row = flag(3, record_index, scvid, group,
                               [[scvid], [status], [headers[i]], invalid, ["Please check if this character is correct"]],
                               sources=(source,) if linked else None)
                    values = row.setdefault("submittedValues", {}).setdefault(headers[i], [])
                    if value not in values:
                        values.append(value)
        if enabled[LENGTH_CHECK]:
            for field, limit in FIELD_MAX_LENGTHS.items():
                if field != "SCVID" and not has(field):
                    continue
                values = record.identifiers() if linked and field == "SCVID" else ((get(field), None),)
                for value, source in values:
                    length = len(value)
                    spacing = "  " in value
                    if length <= limit and not spacing:
                        continue
                    field_group = [field] if linked and not record.is_account(index[field]) else [record_index, field]
                    references = (source,) if source else None
                    if length > limit:
                        reason = f"{field} exceeds the maximum length of {limit} characters ({length} submitted)."
                        flag(LENGTH_CHECK, record_index, scvid, [*field_group, "overlength"],
                             [[scvid], [status], [field], [value], [reason]], source_fields=(field,), sources=references)
                    if spacing:
                        reason = f"{field} contains consecutive spaces; please review."
                        flag(LENGTH_CHECK, record_index, scvid, [*field_group, "spacing"],
                             [[scvid], [status], [field], [value], [reason]], grading_eligible=False,
                             source_fields=(field,), sources=references)
        if enabled[SPEECH_MARKS_CHECK] and linked:
            for i, token, source in record.occurrences(quoted=True):
                group = [record_index, i, token] if record.is_account(i) else [i, token]
                flag(SPEECH_MARKS_CHECK, record_index, scvid, group,
                     [[scvid], [status], [headers[i]], [token], [speech_marks_reason(token)]], sources=(source,))
        elif submitted_rows is not None:
            submitted_record = submitted_rows[record_index + 1]
            for field_index, (field, value) in enumerate(zip(headers, submitted_record)):
                reason = speech_marks_reason(value)
                if reason:
                    flag(SPEECH_MARKS_CHECK, record_index, scvid, [record_index, field_index],
                         [[scvid], [status], [field], [value], [reason]])
        if enabled[DEPOSIT_CHECK]:
            field = "Transferable Eligible Deposit"
            value = get(field)
            amount = trim(value)
            if amount not in {"", "0", "0.00"}:
                reason = field + " must be blank, 0 or 0.00."
                flag(DEPOSIT_CHECK, record_index, scvid, [record_index, value] if linked else value,
                     [[scvid], [status], [field], [value], [reason]], source_fields=(field,))
    for row_indices in aggregate_rows.values():
        compare = not linked or records[row_indices[0]].has(index["Aggregate Balance"])
        for row_index, submitted, expected, difference, reason, grade, source_fields in aggregate_findings(
                records, index, row_indices, compare=compare):
            record = records[row_index]
            _, scvid = identity(record)
            if reason is None:
                withhold(AGGREGATE_CHECK, record, scvid, source_fields,
                         f"Expected Aggregate Balance is {expected}. Submitted Aggregate Balance could not be reliably determined. "
                         + record.aggregate_context, "Aggregate Balance comparison with submitted total")
                continue
            status = record[index["Account Status Code"]]
            flag(AGGREGATE_CHECK, row_index, scvid, [submitted, expected, difference, reason],
                 [[scvid], [status], [submitted], [expected], [difference], [reason]],
                 grading_eligible=grade, source_fields=source_fields)
    release = None
    if postcode_rows:
        if lookup is None:
            raise ValidationError("The postcode reference lookup is required for FFSTP_12.")
        response = lookup(list(postcode_rows))
        release = response["release"]
        for key in response["missing"]:
            for row_index, scvid, status, postcode in postcode_rows[key]:
                reason = "UK postcode was not found in the postcode reference dataset"
                flag(4, row_index, scvid, reason, [[scvid], [status], [postcode], [reason]], ["Post Code"])
    result = {
        "records": len(records), "ids": len(display_ids), "affected": len(affected),
        "checksRun": [check[0] for check, active in zip(CHECKS, enabled) if active],
        "affectedRecords": [len(rows) for rows in affected_records],
        "affectedCustomers": [len(customers) for customers in affected_customers],
        "gradingAffected": len(grading_affected),
        "gradingAffectedRecords": [len(rows) for rows in grading_affected_records],
        "gradingAffectedCustomers": [len(customers) for customers in grading_customers],
        "results": [list(bucket.values()) for bucket in buckets],
    }
    if linked:
        result["unverified"] = list(unverified.values())
    if conversion_enabled:
        result["dq38AffectedAccounts"] = len(conversion_accounts)
    if release:
        result["postcodeRelease"] = release
    return result


def make_test_file(records):
    def field_value(value):
        value = str(value)
        if any(char in value for char in ('"', '|', '\r', '\n')):
            raise ValidationError("Test data cannot contain double quotes, pipe delimiters or line breaks.")
        return value
    return "\r\n".join(["|".join(LAYOUT51)] + ["|".join(field_value(record.get(field, "")) for field in LAYOUT51) for record in records] + [MARKER])
