"""SCV parsing and validation shared by submissions and the Testing Lab."""
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_UP, localcontext
import json
from pathlib import Path
import re
import unicodedata

from . import dq34

from .dq_rules import (
    ACCOUNT_ENUMS, ADDRESS_GROUP_FIELDS, BRRD, COMPANY_NUMBER, COMPANY_PLACEHOLDERS, CUSTOMER_RULE_FIELDS,
    DOB, NAME_ACTION, NINO, NO_PHONE_REASON, PERSONAL_IDENTIFIERS, PHONES, SORT_DIGITS, YES_NO, bic_reason, customer_findings, is_company, nino_reason,
)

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
COMPENSATION_CHECK = CHECK_INDEX["FFSTP_7"]
CONVERSION_CHECK = CHECK_INDEX["DQ_38"]
HOLDER_CHECK = CHECK_INDEX["DQ_37"]
NAME_FORMAT_CHECK = CHECK_INDEX["DQ_19"]
EXCLUSION_KEYWORD_CHECK = CHECK_INDEX["DQ_28"]
INELIGIBILITY_KEYWORD_CHECK = CHECK_INDEX["DQ_41"]
DUPLICATE_PROFILE_CHECK = CHECK_INDEX["DQ_34"]
STATUS_CHECK = CHECK_INDEX["FFSTP_19"]
STATUS_REASON = "This depositor has accounts classified as both FFSTP and NFFSTP."
STATUS_ACTION = "Apply a consistent FFSTP or NFFSTP classification across this depositor’s accounts."
STATUS_FIELDS = ("SCVID", "Account Number", "Account Status Code")


def account_status_settings(context):
    settings = (context or {}).get("accountStatusSettings") or {"mode": "default"}
    if not isinstance(settings, dict) or settings.get("mode") not in ("default", "custom"):
        raise ValidationError("Choose default or custom Account Status Code settings.")
    if settings["mode"] == "default":
        entries = [{"code": code, "classification": code} for code in ("FFSTP", "NFFSTP")]
    else:
        entries = settings.get("mappings", [])
    if not isinstance(entries, list):
        raise ValidationError("Account Status Code mappings must be a list.")
    mapping, saved = {}, []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("code"), str):
            raise ValidationError("Enter a code and its FFSTP/NFFSTP classification.")
        key, classification = trim(entry["code"]).casefold(), entry.get("classification")
        if not key or classification not in ("FFSTP", "NFFSTP"):
            raise ValidationError("Each mapping needs a populated code and an FFSTP/NFFSTP classification.")
        if key in mapping and mapping[key] != classification:
            raise ValidationError("Conflicting Account Status Code mappings after whitespace and case normalisation.")
        if key not in mapping:
            saved.append({"code": entry["code"], "classification": classification})
        mapping[key] = classification
    return mapping, {"mode": settings["mode"], "mappings": saved}


HOLDER_INDICATOR = "Account Holder Indicator"
HOLDER_FIELDS = ("Account Number", HOLDER_INDICATOR)
HOLDER_FORMAT = re.compile(r"[0-9]{3}")
HOLDER_ACTION = "Please ensure the Account Holder Indicator corresponds to the number of account holders."
ACCOUNT_FIELD_CHECKS = ("DQ_2", "DQ_3", "DQ_9", "DQ_12", "DQ_14", "DQ_36", "DQ_43", "DQ_44", *ACCOUNT_ENUMS, "DQ_17")
GRADING_CHECKS = {i for i, (code, _, _) in enumerate(CHECKS) if code.startswith("FFSTP_") or code == "DQ_34"}
MARKER = "9" * 20
IMPORT_REASON = "Invalid or missing end-of-file marker. Every SCV file must end with exactly twenty consecutive 9s on the final line."
GENERIC = "Please update the missing/incorrectly populated name detail(s) based on whether is an individual or non-personal record"
TITLE_ACTION = "Please confirm whether the Title would be suitable to be used in correspondence and in the payee name for a cheque payment."
NUMERIC = "Numerical characters are found in the name fields for potential individuals. Please check if they are individuals or companies and correct the record accordingly."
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
ACCOUNT_KEYWORD_FIELDS = tuple(
    field for field in LAYOUT48
    if field in NAME_FIELDS or field in ADDRESS_FIELDS or field in {"Post Code", "Country", "Account Title", "Product Name"}
)
EXCLUSION_KEYWORDS = (
    "CLIENT", "CTF", "DISPUTE", "FRIENDS", "FUND", "GROUP", "GUARDIAN", "HMT", "LAWYER", "LEAGUE",
    "PENSION", "RETIREMENT", "SCHEME", "SIPP", "SOLICITOR", "STOP", "TRST", "TRUST", "TRUSTEE", "TRUSTEES",
)
# Match longer keywords before their prefixes so TRUSTEE and TRUSTEES are recognised.
EXCLUSION_WORDS = re.compile("|".join(sorted(EXCLUSION_KEYWORDS, key=len, reverse=True)), re.I | re.ASCII)
EXCLUSION_ACTION = ("Please confirm whether this record is an exclusion (i.e. beneficiary account, legally dormant "
                    "account, legally disputed account or sanctioned depositor)")
INELIGIBILITY_KEYWORDS = (
    "AUTHORITY", "BANK", "BROKER", "CLOSED", "COLLECTIVE", "COUNCIL", "GOVERN", "GOVERNMENT",
    "INSURANCE", "INVESTMENT", "MUNICIPAL", "PUBLIC", "TEST", "TRADER",
)
INELIGIBILITY_WORDS = re.compile("|".join(sorted(INELIGIBILITY_KEYWORDS, key=len, reverse=True)), re.I | re.ASCII)
PHRASE_SEPARATOR = "[" + re.escape(TRIM + "-\u2010\u2011") + "]+"
INELIGIBILITY_PHRASES = tuple(
    (phrase, re.compile(PHRASE_SEPARATOR.join(phrase.split()), re.I | re.ASCII))
    for phrase in ("BANK OF", "CREDIT UNION")
)
INELIGIBILITY_ACTION = "Please confirm whether this record is eligible under PRA Depositor Protection Rules"
ACCOUNT_KEYWORD_RULES = (
    (EXCLUSION_KEYWORD_CHECK, EXCLUSION_WORDS, (), "exclusion", EXCLUSION_ACTION),
    (INELIGIBILITY_KEYWORD_CHECK, INELIGIBILITY_WORDS, INELIGIBILITY_PHRASES, "ineligibility", INELIGIBILITY_ACTION),
)
TEXT_LINE_ENDING = re.compile(r"\r\n|\n|\r")


class PostcodeReferenceUnavailable(RuntimeError):
    """The postcode reference could not answer the validation request."""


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
    # CSV quoting uses U+0022 only. Curly marks are content in both parser paths.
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


def whole_word_matches(pattern, value, *, word_categories="LN"):
    def word_character(char):
        return unicodedata.category(char)[0] in word_categories
    return (match for match in pattern.finditer(value)
            if (match.start() == 0 or not word_character(value[match.start() - 1]))
            and (match.end() == len(value) or not word_character(value[match.end()])))


def word_matches(pattern, value, *, word_categories="LN"):
    return [match[0].upper() for match in whole_word_matches(pattern, value, word_categories=word_categories)]


def account_keyword_matches(words, phrases, value):
    matches = {match.start(): match[0].upper() for match in whole_word_matches(words, value, word_categories="LMN")}
    # A complete phrase takes precedence over a word that starts in the same place.
    for phrase, pattern in phrases:
        for match in whole_word_matches(pattern, value, word_categories="LMN"):
            matches[match.start()] = phrase
    return tuple(dict.fromkeys(matches[position] for position in sorted(matches)))


def keywords(value, contextual):
    matches = word_matches(TIER_ONE, value)
    if contextual:
        clean = trim(value)
        if TIER_TWO.fullmatch(clean):
            matches.append(clean.upper())
    return matches


FIRST = "Customer First Forename"
SURNAME = "Customer Surname or Company Name"
DUPLICATE_PASSPORT = "Passport Number"
DUPLICATE_INDIVIDUAL_FIELDS = (FIRST, SURNAME, DOB, "Post Code", NINO, DUPLICATE_PASSPORT)
DUPLICATE_ADDRESS_FIELDS = (*ADDRESS_GROUP_FIELDS[:5], "Address Line 6", *ADDRESS_GROUP_FIELDS[5:])
DUPLICATE_PROFILE_FIELDS = tuple(dict.fromkeys(
    (*DUPLICATE_INDIVIDUAL_FIELDS, COMPANY_NUMBER, *DUPLICATE_ADDRESS_FIELDS)))


def duplicate_profile_signature(values, disputes):
    """Normalise determinate profile fields and retain the reason other fields score zero."""
    def field(name, normalise):
        raw = values.get(name, ())
        if name in disputes:
            return ("disputed", None)
        if not raw:
            return ("unavailable", None)
        normalised = set()
        for value in raw:
            key = normalise(value) if value else None
            state = "valid" if key is not None else "invalid" if value else "blank"
            normalised.add((state, key))
        return next(iter(normalised)) if len(normalised) == 1 else ("disputed", None)

    def postcode(value):
        compact = value.upper().replace(" ", "")
        return compact if (re.fullmatch("[A-Za-z0-9 ]+", value) and
                           (POSTCODE.fullmatch(compact) or BFPO_POSTCODE.fullmatch(compact))) else None

    def passport(value):
        usable = (value.casefold() not in COMPANY_PLACEHOLDERS and not keywords(value, True) and
                  len(value) <= FIELD_MAX_LENGTHS[DUPLICATE_PASSPORT] and
                  not NON_STANDARD_ASCII.search(value) and not speech_marks_reason(value))
        return value.casefold() if usable else None

    classifications = {is_company(value) for value in values.get(COMPANY_NUMBER, ())}
    if len(classifications) != 1:
        return None
    if True in classifications:
        address = [field(name, str.casefold) for name in DUPLICATE_ADDRESS_FIELDS]
        known = [value for _, value in address]
        if any(state == "disputed" for state, _ in address):
            address_result = ("disputed", None)
        elif (all(known[i] for i in (0, 1, 6, 7)) and
              all(known[:max(i for i, value in enumerate(known[:5]) if value) + 1])):
            address_result = ("valid", tuple(known[:6]) + tuple(known[6:]))
        else:
            address_result = ("incomplete", None)
        return True, (field(COMPANY_NUMBER, lambda value: value if value.casefold() not in COMPANY_PLACEHOLDERS else None),
                      field(SURNAME, dq34.normalise_name), address_result)
    return False, (field(FIRST, dq34.normalise_name), field(SURNAME, dq34.normalise_name),
                   field(DOB, dq34.calendar_dob), field("Post Code", postcode),
                   field(NINO, lambda value: value.upper() if nino_reason(value) is None else None),
                   field(DUPLICATE_PASSPORT, passport))


def invalid_label(char):
    code = ord(char)
    if code < 32 or 128 <= code <= 159 or unicodedata.category(char) in {"Cc", "Cf", "Zs", "Zl", "Zp"}:
        return f"[{CONTROLS.get(code, 'Invisible character')} — code {code}]"
    return char


PENNY_AMOUNT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]{1,2})?|\.[0-9]{1,2})")
STRICT_MONEY = re.compile(r"-?[0-9]+(?:\.[0-9]{1,2})?")
COMPENSATION_FIELDS = ("Aggregate Balance", "Compensatable Amount")
CURRENT_COMPENSATION_LIMIT = Decimal(
    json.loads(Path(__file__).with_name("compensation_limits.json").read_text(encoding="utf-8"))["currentStandardLimit"]
)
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
    "DQ_36": ("Account Number", CHECKS[CHECK_INDEX["DQ_36"]][1]),
    "DQ_43": ("Product Name", CHECKS[CHECK_INDEX["DQ_43"]][1]),
    "DQ_44": ("Exclusion Type", "Exclusion Type must be blank in an SCV submission."),
}


def account_field_findings(get, selected, credit_union):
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
            value = trim(get(field))
            # OWNER POLICY (2026-12-08): Sort Code is mandatory even when an IBAN or BIC is present.
            if not value:
                yield code, field, "Sort Code is missing"
            elif not SORT_DIGITS.fullmatch(value):
                yield code, field, "Invalid Sort Code"
        elif code == "DQ_9":
            if reason := bic_reason(trim(get("BIC"))):
                yield code, "BIC", reason
        elif code in ACCOUNT_ENUMS:
            field, allowed, missing, invalid = ACCOUNT_ENUMS[code]
            value = trim(get(field)).upper()
            if value not in allowed:
                yield code, field, invalid if value else missing
        elif code == "DQ_17":
            value = trim(get(BRRD)).upper()
            # OWNER POLICY (2026-12-08): only a known credit union is exempt from presence.
            if value and value not in YES_NO:
                yield code, BRRD, "Bank Recovery and Resolution Marking must be Yes or No"
            elif not value and credit_union is False:
                yield code, BRRD, "Bank Recovery and Resolution Marking is missing"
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


def strict_money(value):
    value = trim(value)
    return Decimal(value) if STRICT_MONEY.fullmatch(value) else None


def compensation_findings(aggregate, compensation, limit, unavailable):
    submitted = strict_money(compensation)
    total = strict_money(aggregate)
    if not trim(compensation):
        yield "Compensatable Amount is blank.", "", "", False
    elif submitted is None:
        yield "Compensatable Amount contains an invalid numeric value.", "", "", False
        if trim(aggregate) and total is None:
            yield "Aggregate Balance also contains an invalid numeric value.", "", "", False
    elif submitted < 0:
        yield "Compensatable Amount contains a negative value, which is not permitted.", "", "", False
    elif total is None or total < 0:
        if not trim(aggregate):
            problem = "is blank"
        elif total is None:
            problem = "contains an invalid numeric value"
        else:
            problem = f"is negative (-£{abs(total):,.2f})"
        yield f"Compensatable Amount of £{submitted:,.2f} has been provided, but Aggregate Balance {problem}.", "", "", False
    elif unavailable:
        yield unavailable, "", "", True
    else:
        expected = min(total, limit)
        if submitted != expected:
            with localcontext() as ctx:
                ctx.prec = max(28, len(trim(compensation)) + 2, len(trim(aggregate)) + 2)
                difference = (submitted - expected).copy_abs()
            yield "Compensatable Amount does not equal the expected amount.", f"{expected:.2f}", f"{difference:.2f}", False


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

    amounts = [strict_money(sterling) for _, sterling, _ in entries]
    balances = ("Aggregate Balance", "Account Balance in Sterling")
    if repeated or any(amount is None for amount in amounts):
        reason = REPEATED_ACCOUNT_REASON if repeated else (
            "Aggregate Balance could not be verified because the Account Balance in Sterling is blank or invalid.")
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
            actual = strict_money(submitted)
            if actual is None:
                yield (row_index, submitted, expected_text, "",
                       "Aggregate Balance could not be verified because the submitted Aggregate Balance is blank or invalid.",
                       False, balances)
            elif actual != expected:
                yield (row_index, submitted, expected_text, f"{abs(actual - expected):.2f}",
                       "Submitted Aggregate Balance differs from the sum of positive Account Balances in Sterling.",
                       True, balances)


def evaluate(source, selected=None, lookup=None, *, context=None):
    if selected is None or any(code.startswith("TQ") for code in selected):
        from types import SimpleNamespace
        from submission_import import validate_submission
        return validate_submission([SimpleNamespace(name="123456-20261219000000SCVFull.csv",
                                                     source=source, assignment=None)],
                                   selected, lookup, context=context)
    submitted_rows = [] if selected is None or "FFSTP_5" in selected else None
    with_sources = {"DQ_21", "DQ_23", "DQ_28", "DQ_31", "DQ_34", "DQ_37", "DQ_38", "DQ_41", "FFSTP_2D", "FFSTP_5", "FFSTP_7", "FFSTP_9", "FFSTP_12",
                    *ACCOUNT_FIELD_CHECKS, *CUSTOMER_RULE_FIELDS}
    physical_rows = [] if selected is None or with_sources.intersection(selected) else None
    headers, records = parse_file(source, submitted_rows=submitted_rows, physical_rows=physical_rows)
    return evaluate_records(headers, records, selected, lookup, submitted_rows=submitted_rows,
                            physical_rows=physical_rows, context=context)


def evaluate_records(headers, records, selected=None, lookup=None, *, submitted_rows=None, linked=False,
                     physical_rows=None, context=None, allow_unresolved_scvid=False):
    selected = [check[0] for check in CHECKS] if selected is None else selected
    if any(code not in {check[0] for check in CHECKS} for code in selected):
        raise ValidationError("An unavailable validation check was selected.")
    enabled = [check[0] in selected for check in CHECKS]
    account_checks = tuple(code for code in ACCOUNT_FIELD_CHECKS if code in selected)
    customer_checks = tuple(code for code in CUSTOMER_RULE_FIELDS if code in selected)
    keyword_checks = tuple(rule for rule in ACCOUNT_KEYWORD_RULES if enabled[rule[0]])
    context = context or {}
    status_mapping, status_snapshot = account_status_settings(context) if enabled[STATUS_CHECK] else ({}, None)
    status_rows = {}
    credit_union = context.get("creditUnion")
    firm = context.get("firm") or ""
    compensation_candidates = {}
    excluded_customers = set()
    classify = enabled[1] or "DQ_5" in customer_checks or "DQ_22" in customer_checks
    company_by_value = {}
    missing_phone_rows = {}
    address_check = CHECK_INDEX["DQ_31"]
    address_members = {}
    address_groups = []
    nino_check = CHECK_INDEX["DQ_23"]
    nino_members = {}
    nino_groups = []
    seen_nino_sources = set()
    failed_by_customer = {}
    unlinked_failures = {}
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
    submitted_account_numbers = set()
    submitted_totals = {}
    seen_total_rows = set()
    unresolved_total_records = 0
    disputed_total_customers = set()
    holder_groups = {}
    holder_rows = []
    duplicate_profile_rows = {}

    def identity(record):
        if linked:
            source, column = record.identity()
            return record.customer, source.values[column]
        raw = record[index["SCVID"]]
        return scvid_key(raw) or None, raw.strip(" ")

    def withhold(check, record, scvid, fields, message, comparison, *, record_index=None, customer_scope=False,
                 outcome="Could not verify", source_cells=None, reporting="check"):
        fields = tuple(fields)
        if not linked:
            customer = scvid_key(scvid) or None
            scope = ("customer", customer) if customer_scope and customer else ("record", record_index)
            key = (check, scope, fields, message, comparison, reporting)
            finding = unverified.setdefault(key, {"code": CHECKS[check][0], "customer": customer,
                                                 "scvid": scvid, "fields": fields, "message": message,
                                                 "outcome": outcome, "scope": scope, "reporting": reporting,
                                                 "comparison": comparison, "sources": []})
            if physical_rows is not None:
                finding["sources"].extend({"row": physical_rows[record_index + 1], "column": index[field] + 1,
                                           "field": field, "value": record[index[field]]} for field in fields)
            return finding
        sources = (source_cells if source_cells is not None else
                   tuple(record.cell(index[field]) for field in fields if record.has(index[field])))
        scope = ("customer", record.customer)
        if record.customer is None:
            source, _ = record.identity()
            scope = ("source", source.filename, source.number)
        elif check == AGGREGATE_CHECK and record.parts[2] is None:
            source, _ = record.identity()
            scope = ("source", source.filename, source.number)
        elif check != AGGREGATE_CHECK and sources and not customer_scope:
            # Address comparisons belong to the address row, even when it is shared by split accounts.
            source, _ = sources[-1] if check == 5 else sources[0]
            scope = ("source", source.filename, source.number)
        key = (check, scope, fields, message, comparison, reporting)
        finding = unverified.setdefault(key, {"code": CHECKS[check][0], "customer": record.customer,
                                             "scvid": scvid, "fields": fields, "message": message,
                                             "outcome": outcome, "scope": scope, "comparison": comparison,
                                             "reporting": reporting})
        add_sources(finding, sources or (record.identity(),), include_values=True)
        return finding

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
             *, source_fields=(), sources=None, review=None, informational=False):
        record = records[record_index]
        customer = record.customer if linked else scvid_key(scvid) or None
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
            add_sources(buckets[check][key], sources,
                        include_values=check in (COMPENSATION_CHECK, NAME_FORMAT_CHECK, DUPLICATE_PROFILE_CHECK, EXCLUSION_KEYWORD_CHECK,
                                                 INELIGIBILITY_KEYWORD_CHECK) or bool(review))
            row_ids = ((row.filename, row.number) for row, _ in sources)
        else:
            row_ids = (record_index,)
        if review:
            buckets[check][key].setdefault("classification", "Review required")
            if linked or check == CHECK_INDEX["FFSTP_12"]:
                withhold(check, record, scvid, source_fields or fields, review, "Review", record_index=record_index,
                         outcome="Review required", source_cells=sources, reporting="detail")
        elif not review and not informational:
            code = CHECKS[check][0]
            if customer is not None:
                failed_by_customer.setdefault(customer, set()).add(code)
            elif linked:
                for row, _column in sources:
                    unlinked_failures.setdefault((row.filename, row.number), set()).add(code)
        for row_id in row_ids:
            affected_records[check].add(row_id)
            if eligible:
                grading_affected_records[check].add(row_id)
        for previous, values in zip(buckets[check][key]["cells"], cells):
            for value in values:
                if value not in previous:
                    previous.append(value)
        return buckets[check][key]

    def flag_customer(check, record_index, fields, reason, evidence):
        record = records[record_index]
        _, scvid = identity(record)
        status = record[index["Account Status Code"]]
        cells = [[scvid], [status], list(fields), [record[index[field]] for field in fields], [reason]]
        if check == NAME_FORMAT_CHECK:
            cells.append([NAME_ACTION])
        cells.append([])
        finding = flag(check, record_index, scvid, (fields, reason), cells,
                       grading_eligible=False, source_fields=evidence)
        if not linked and physical_rows is not None:
            sources = finding.setdefault("sources", [])
            for field in evidence:
                source = {"row": physical_rows[record_index + 1], "column": index[field] + 1, "field": field}
                if check == NAME_FORMAT_CHECK:
                    source["value"] = record[index[field]]
                sources.append(source)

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
        if enabled[STATUS_CHECK]:
            if customer is None:
                warning = withhold(STATUS_CHECK, record, scvid, STATUS_FIELDS,
                         "Account Status Code classifications could not be compared because the SCVID is unresolved.",
                         "Account Status Code classification", record_index=record_index)
                warning["accounts"] = [{"accountNumber": get("Account Number"), "submittedCode": get("Account Status Code"),
                                         "classification": status_mapping.get(trim(get("Account Status Code")).casefold(), "Unclassified"),
                                         "sources": list(warning.get("sources", []))}]
            else:
                status_rows.setdefault(customer, []).append(record_index)
        if not linked and not customer and not allow_unresolved_scvid:
            raise ValidationError(f"Record {record_index + 1} is missing an SCVID.")
        if len(headers) == 51 and any(scvid_key(record[i]) != customer for i in REPEATED):
            raise ValidationError(f"Record {record_index + 1} has inconsistent repeated SCVID values.")
        if customer is not None:
            display_ids.setdefault(customer, scvid.strip(" "))
            if enabled[DUPLICATE_PROFILE_CHECK]:
                duplicate_profile_rows.setdefault(customer, []).append(record_index)
        if enabled[HOLDER_CHECK] and has("Account Number"):
            submitted_account = get("Account Number")
            account = trim(submitted_account)
            holder_rows.append((record_index, scvid, submitted_account, account, get(HOLDER_INDICATOR)))
            if account:
                holder_groups.setdefault(account, set()).add(customer)
        if enabled[nino_check] and customer and has(NINO):
            if linked:
                source, _ = record.cell(index[NINO])
                fresh = id(source) not in seen_nino_sources
                seen_nino_sources.add(id(source))
            else:
                fresh = True
            if fresh:
                nino = trim(get(NINO))
                if nino_reason(nino) is None:
                    nino_members.setdefault(nino.upper(), {}).setdefault(customer, []).append(record_index)
        status, title = get("Account Status Code"), get("Title")
        if enabled[COMPENSATION_CHECK]:
            if customer and has("Exclusion Type") and trim(get("Exclusion Type")):
                excluded_customers.add(customer)
            if has("Compensatable Amount"):
                key = (id(record.parts[3]), customer) if linked else record_index
                compensation_candidates[key] = record_index
            elif linked and record.parts[2] is not None:
                withhold(COMPENSATION_CHECK, record, scvid, COMPENSATION_FIELDS,
                         "The submitted compensation fields could not be reliably linked.", "Compensation calculation",
                         reporting="submission")
        if has("Account Number"):
            account_number_key = trim(get("Account Number"))
            if account_number_key:
                submitted_account_numbers.add(account_number_key)

        total_row = record.parts[3] if linked else record
        total_row_key = id(total_row) if linked else record_index
        if total_row is not None and total_row_key not in seen_total_rows:
            seen_total_rows.add(total_row_key)
            if customer is None:
                unresolved_total_records += 1
                if linked:
                    disputed_total_customers.update(
                        key for column in total_row.id_columns if (key := scvid_key(total_row.values[column])))
            else:
                amount = penny_amount(get("Aggregate Balance"))
                previous = submitted_totals.setdefault(customer, amount)
                if amount is None or amount != previous:
                    disputed_total_customers.add(customer)

        company = None
        if classify and has(COMPANY_NUMBER):
            submitted_company = get(COMPANY_NUMBER)
            if submitted_company not in company_by_value:
                company_by_value[submitted_company] = is_company(trim(submitted_company))
            company = company_by_value[submitted_company]
        if enabled[address_check] and customer is not None:
            address = tuple(resolved(field, lambda value: trim(value).casefold()) for field in ADDRESS_GROUP_FIELDS)
            if None not in address and all(address[i] for i in (0, 1, 5, 6)):
                last_line = max(i for i, line in enumerate(address[:5]) if line)
                if all(address[:last_line + 1]):
                    address_members.setdefault(address, {}).setdefault(customer, []).append(record_index)
        for code in customer_checks:
            fields = CUSTOMER_RULE_FIELDS[code]
            values = {field: trim(get(field)) for field in fields if has(field)}
            if not values or (code == "DQ_42" and len(values) != len(fields)):
                continue
            check = CHECK_INDEX[code]
            applies_to_company = company
            if code == "DQ_19":
                if not any(values.values()):
                    continue
                applies_to_company = resolved(COMPANY_NUMBER, lambda value: is_company(trim(value)))
                if applies_to_company is None:
                    withhold(check, record, scvid, (COMPANY_NUMBER,),
                             "Name formatting could not be verified because depositor classification is unresolved.",
                             "Depositor classification", record_index=record_index, customer_scope=True)
                    continue
            if code == "DQ_7" and customer is not None:
                # A populated phone, including a malformed one, settles presence for this SCVID.
                if any(values.values()):
                    missing_phone_rows[customer] = None
                elif len(values) == len(PHONES):
                    blank_rows = missing_phone_rows.setdefault(customer, [])
                    if blank_rows is not None:
                        blank_rows.append(record_index)
            if code == "DQ_5":
                if DOB not in values:
                    continue
                if company:
                    values.update((field, trim(get(field))) for field in (FIRST, *PERSONAL_IDENTIFIERS))
            for affected_fields, reason, review in customer_findings(code, values, applies_to_company):
                if review:
                    withhold(check, record, scvid, affected_fields, reason, code + " requirement",
                             record_index=record_index, customer_scope=True)
                    continue
                evidence = fields if code == "DQ_42" else affected_fields
                flag_customer(check, record_index, affected_fields, reason, evidence)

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

            if "DQ_17" in account_checks and credit_union is None and not trim(get(BRRD)):
                withhold(CHECK_INDEX["DQ_17"], record, scvid, (BRRD, "Account Number"),
                         "Could not verify DQ_17 missing-value requirement: credit union setting not configured",
                         "Credit union setting in Settings", record_index=record_index, reporting="submission")
            for code, field, reason in account_field_findings(get, account_checks, credit_union):
                flag_account(CHECK_INDEX[code], field, [[scvid], [status], [field], [get(field)], [reason], []],
                             (field,))
            if conversion_enabled:
                findings, unresolved, calculated, difference = account_conversion(get, disputed or {})
                for fields, comparison in unresolved:
                    withhold(CONVERSION_CHECK, record, scvid, fields,
                             f"{comparison} could not be reliably determined because the submitted inputs disagree.",
                             comparison, reporting="submission")
                if findings:
                    account_identity, _ = account_identifiers(*(get(field) for field in ACCOUNT_FIELDS))
                    conversion_accounts.add((customer, account_identity)
                                            if customer is not None and account_identity else record_index)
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
                         + record.aggregate_context, "Aggregate Balance reconciliation", reporting="submission")
                if has("Account Balance in Sterling"):
                    _, malformed = account_identifiers(*(get(field) for field in ("Sort Code", "Account Number", "IBAN", "BIC")))
                    for field in malformed:
                        reason = f"{field} is malformed; please review the account identifier."
                        flag(AGGREGATE_CHECK, record_index, scvid, [record_index, field],
                             [[scvid], [status], [get("Aggregate Balance")], [], [], [reason]],
                             grading_eligible=False, source_fields=(field,), review=reason)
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
        for check, words, phrases, keyword_type, action in keyword_checks:
            for field in ACCOUNT_KEYWORD_FIELDS:
                if not has(field):
                    continue
                value = get(field)
                matches = account_keyword_matches(words, phrases, value)
                if not matches:
                    continue
                # Shared split components can be linked into several account records.
                source_row = id(record.cell(index[field])[0]) if linked else record_index
                reason = f"Potential {keyword_type} keyword found in {field}: {', '.join(matches)}"
                finding = flag(check, record_index, scvid, (source_row, field),
                               [[scvid], [status], [field], [value], [reason], [action], []],
                               grading_eligible=False, source_fields=(field,))
                if field in {"Account Title", "Product Name"}:
                    finding["accountNumber"] = get("Account Number")
                if not linked and physical_rows is not None:
                    finding["sources"] = [{"row": physical_rows[record_index + 1], "column": index[field] + 1,
                                           "field": field, "value": value}]
        first, second, third, surname = [get(field) for field in [
            "Customer First Forename", "Customer Second Forename", "Customer Third Forename", "Customer Surname or Company Name"]]
        company_blank = resolved("Company Number", blank) if enabled[2] or enabled[5] else None
        if enabled[0]:
            field = "Aggregate Balance"
            if linked and record.parts[2] is not None and not has(field):
                withhold(0, record, scvid, (field,),
                         "Submitted balance values could not be reliably determined.", "Blank, zero or negative balances",
                         reporting="submission")
            if has(field):
                value = get(field)
                amount = strict_money(value)
                if not trim(value):
                    reason_code, reason = "missing", "Aggregate Balance is missing"
                elif amount is None:
                    reason_code, reason = "malformed", "Aggregate Balance contains an invalid numeric value"
                elif amount < 0:
                    reason_code, reason = "negative", "Aggregate Balance is negative"
                elif amount == 0:
                    reason_code, reason = "zero", "Aggregate Balance is zero (informational)"
                else:
                    reason_code = None
                if reason_code:
                    graded = reason_code != "zero"
                    row = flag(0, record_index, scvid, "", [[scvid], [reason]], grading_eligible=graded,
                               source_fields=(field,), informational=not graded)
                    findings = row.setdefault("findings", [])
                    finding = next((item for item in findings if item["reasonCode"] == reason_code), None)
                    if finding is None:
                        finding = {"field": field, "reasonCode": reason_code, "reason": reason, "gradingEligible": graded,
                                   "accountStatusCodes": [], "submittedValues": []}
                        findings.append(finding)
                    for key, submitted in (("accountStatusCodes", status), ("submittedValues", value)):
                        if submitted not in finding[key]:
                            finding[key].append(submitted)
                    if linked:
                        add_sources(finding, (record.cell(index[field]),), include_values=True)
                    elif physical_rows is not None:
                        finding.setdefault("sources", []).append(
                            {"row": physical_rows[record_index + 1], "column": index[field] + 1, "field": field, "value": value})
        if enabled[1]:
            reasons, fields = [], []
            confirmed_company = company
            if disputed and COMPANY_NUMBER in disputed:
                confirmed_company = resolved(COMPANY_NUMBER, lambda value: is_company(trim(value)))
            if not has(SURNAME) and linked and record.parts[2] is not None:
                withhold(1, record, scvid, (FIRST, SURNAME), "First forename and surname could not be reliably determined.",
                         "Minimum forename and surname requirements", reporting="submission")
            if has(SURNAME) and not trim(surname):
                reasons.append("Surname/Company Name is missing")
                fields.append(SURNAME)
            if has(FIRST) and not trim(first):
                if confirmed_company is None:
                    withhold(1, record, scvid, (FIRST, COMPANY_NUMBER),
                             "The Company Number is disputed, so the first forename requirement could not be verified.",
                             "First forename requirement", reporting="submission")
                elif not confirmed_company:
                    reasons.append("First Forename is missing")
                    fields.append(FIRST)
            if confirmed_company is False:
                name = trim(surname)
                if len(name) == 1 and name.isalpha():
                    reasons.append("Surname contains only one letter. Please check this is correct.")
                    fields.append(SURNAME)
                numeric_fields = [field for field in (FIRST, "Customer Second Forename", "Customer Third Forename", SURNAME)
                                  if any(char.isdecimal() for char in get(field))]
                if numeric_fields:
                    reasons.append(NUMERIC)
                    fields.extend(numeric_fields)
            if reasons:
                finding = flag(1, record_index, scvid, "", [[scvid], [status], reasons, [GENERIC]], fields)
                if physical_rows is not None:
                    finding.setdefault("sources", []).extend(
                        {"row": physical_rows[record_index + 1], "column": index[field] + 1, "field": field}
                        for field in dict.fromkeys(fields))
        if enabled[2]:
            title_blank = blank(title)
            if (linked and ((not has("Title") and record.parts[2] is not None)
                            or (has("Title") and title_blank and company_blank is None))):
                explanation = ("Company number could not be reliably determined for the submitted blank title."
                               if has("Title") else "Title or company number could not be reliably determined.")
                withhold(2, record, scvid, ("Title", "Company Number"),
                         explanation, "Title requirement", reporting="submission")
            invalid = company_blank if title_blank else title_key(title) not in TITLES
            if has("Title") and invalid:
                flag(2, record_index, scvid, "", [[scvid], [status], ["[Blank]" if title_blank else title], [TITLE_ACTION]],
                     source_fields=("Title",))
        if enabled[4]:
            postcode = trim(get("Post Code"))

            def flag_address(reason, field="Post Code", *, review=None):
                finding = flag(4, record_index, scvid, reason, [[scvid], [status], [postcode or "[Blank]"], [reason]], (field,),
                               grading_eligible=not review, review=review)
                if review:
                    finding["classification"] = "Manual verification"
                    if not linked and physical_rows is not None:
                        finding["sources"] = [{"row": physical_rows[record_index + 1],
                                               "column": index[field] + 1, "field": field, "value": get(field)}]

            for field in ("Address Line 1", "Address Line 2"):
                if has(field) and not trim(get(field)):
                    flag_address(field + " is missing", field)
            upper = postcode.upper()
            if not has("Post Code"):
                if linked and record.parts[2] is not None:
                    withhold(4, record, scvid, ("Address Line 1", "Address Line 2", "Post Code", "Country"),
                             "Address and postcode could not be reliably determined.", "Mandatory address and postcode requirements",
                             reporting="submission")
            elif upper.startswith("BF1"):
                if not re.fullmatch("[A-Za-z0-9 ]+", postcode) or not BFPO_POSTCODE.fullmatch(upper):
                    flag_address("UK postcode has an invalid format")
                elif upper.replace(" ", "") not in BFPO_KEYS:
                    reason = "BFPO postcode is not in the reference list; manual verification required."
                    flag_address(reason, review=reason)
            else:
                uk_country = resolved("Country", lambda value: not trim(value) or bool(UK.fullmatch(trim(value))))
                if uk_country is None:
                    withhold(4, record, scvid, ("Country", "Post Code"),
                             "The UK postcode requirement depends on the disputed country.", "UK postcode requirement", reporting="submission")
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
                         "Address formatting without a linked address", reporting="submission")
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
                    finding = flag(5, record_index, scvid, [i, value, reason],
                                   [[scvid], [status], [heading], [value], [CHECKS[5][1]]], source_fields=(heading,))
                    finding["reasonDetail"] = reason

                if int(heading[-1]) >= 3:
                    if trim(value):
                        if missing_lines:
                            report_address("Address line gap. Missing: " + ", ".join(missing_lines))
                        if unresolved_lines:
                            withhold(5, record, scvid, (*unresolved_lines, heading),
                                     "An address line gap depends on disputed preceding address lines.", f"Address gap before {heading}",
                                     reporting="submission")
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
                                 explanation, f"Name-to-address comparison for {heading}", reporting="submission")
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
                             source_fields=(field,), sources=references, review=reason)
        if enabled[SPEECH_MARKS_CHECK] and linked:
            for i, token, source in record.occurrences(quoted=True):
                group = [record_index, i, token] if record.is_account(i) else [i, token]
                flag(SPEECH_MARKS_CHECK, record_index, scvid, group,
                     [[scvid], [status], [headers[i]], [token], [speech_marks_reason(token)]], sources=(source,))
        elif enabled[SPEECH_MARKS_CHECK] and submitted_rows is not None:
            submitted_record = submitted_rows[record_index + 1]
            for field_index, (field, value) in enumerate(zip(headers, submitted_record)):
                reason = speech_marks_reason(value)
                if reason:
                    finding = flag(SPEECH_MARKS_CHECK, record_index, scvid, [record_index, field_index],
                                   [[scvid], [status], [field], [value], [reason]])
                    if physical_rows is not None:
                        finding["sources"] = [{"row": physical_rows[record_index + 1],
                                               "column": field_index + 1, "field": field}]
        if enabled[CHECK_INDEX["DQ_27"]] and has(COMPANY_NUMBER):
            value = get(COMPANY_NUMBER)
            if trim(value).casefold() in COMPANY_PLACEHOLDERS and not keywords(value, False):
                reason = "Company Number contains an invalid placeholder"
                flag(CHECK_INDEX["DQ_27"], record_index, scvid, (COMPANY_NUMBER, value, reason),
                     [[scvid], [status], [COMPANY_NUMBER], [value], [reason]], source_fields=(COMPANY_NUMBER,))
        if enabled[DEPOSIT_CHECK]:
            field = "Transferable Eligible Deposit"
            value = get(field)
            amount = trim(value)
            if amount not in {"", "0", "0.00"}:
                reason = field + " must be blank, 0 or 0.00."
                flag(DEPOSIT_CHECK, record_index, scvid, [record_index, value] if linked else value,
                     [[scvid], [status], [field], [value], [reason]], source_fields=(field,))
    for row_index, scvid, submitted_account, account, submitted_indicator in holder_rows:
        holders = holder_groups.get(account)
        observed = len(holders) if holders and None not in holders else None
        indicator = trim(submitted_indicator)
        if not HOLDER_FORMAT.fullmatch(indicator):
            reason = "Account Holder Indicator must contain exactly three digits."
        elif observed is None:
            cause = ("the Account Number is blank" if not account
                     else "an account row has a blank or conflicting SCVID")
            withhold(HOLDER_CHECK, records[row_index], scvid, HOLDER_FIELDS,
                     f"Account holder count could not be verified because {cause}.",
                     "Account holder count", record_index=row_index)
            continue
        elif int(indicator) > observed:
            reason = "Account Holder Indicator value is more than the number of account found."
        elif int(indicator) < observed:
            reason = "Account Holder Indicator value is less than the number of account holders found."
        else:
            continue
        cells = [[scvid], [submitted_account], [submitted_indicator], ["" if observed is None else str(observed)],
                 [reason], [HOLDER_ACTION], []]
        finding = flag(HOLDER_CHECK, row_index, scvid, row_index, cells,
                       grading_eligible=False, source_fields=HOLDER_FIELDS)
        finding["accountNumber"] = submitted_account
        if not linked and physical_rows is not None:
            finding["sources"] = [{"row": physical_rows[row_index + 1], "column": index[field] + 1, "field": field}
                                  for field in HOLDER_FIELDS]

    for blank_rows in missing_phone_rows.values():
        for row_index in blank_rows or ():
            flag_customer(CHECK_INDEX["DQ_7"], row_index, PHONES, NO_PHONE_REASON, PHONES)

    for row_index in compensation_candidates.values():
        record = records[row_index]
        customer, scvid = identity(record)
        aggregate, submitted = (record[index[field]] for field in COMPENSATION_FIELDS)
        if customer in excluded_customers or trim(record[index["Exclusion Type"]]):
            unavailable = "Compensation calculation was not verified for a record with an explicit Exclusion Type."
        elif linked and (record.aggregate_blocked or record.parts[2] is None):
            unavailable = "Compensation calculation could not be verified without a reliable account link."
            if record.aggregate_context:
                unavailable += " " + record.aggregate_context
        else:
            unavailable = None
        for reason, expected, difference, diagnostic in compensation_findings(
            aggregate, submitted, CURRENT_COMPENSATION_LIMIT, unavailable
        ):
            if diagnostic:
                withhold(COMPENSATION_CHECK, record, scvid, COMPENSATION_FIELDS, reason, "Compensation calculation",
                         record_index=row_index, customer_scope=True)
            else:
                finding = flag(COMPENSATION_CHECK, row_index, scvid, [aggregate, submitted, reason],
                               [[scvid], [record[index["Account Status Code"]]], [aggregate], [submitted],
                                [expected], [difference], [reason], []], source_fields=COMPENSATION_FIELDS)
                if not linked and physical_rows is not None:
                    finding.setdefault("sources", []).extend(
                        {"row": physical_rows[row_index + 1], "column": index[field] + 1, "field": field,
                         "value": record[index[field]]} for field in COMPENSATION_FIELDS)
    if enabled[STATUS_CHECK]:
        for customer, row_indices in status_rows.items():
            accounts, uncertain, seen = [], [], set()
            for row_index in row_indices:
                record = records[row_index]
                if linked and record.parts[2] is None:
                    uncertain.append(row_index)
                    continue
                if linked:
                    source, _ = record.cell(index["Account Status Code"])
                    source_key = (source.filename, source.number)
                else:
                    source_key = row_index
                if source_key in seen:
                    continue
                seen.add(source_key)
                raw = record[index["Account Status Code"]]
                classification = status_mapping.get(trim(raw).casefold(), "Unclassified")
                references = []
                if linked:
                    for field in STATUS_FIELDS:
                        row, column = record.cell(index[field])
                        references.append({**row.reference(column), "value": row.values[column]})
                else:
                    references = [{"row": physical_rows[row_index + 1] if physical_rows else row_index + 2,
                                   "column": index[field] + 1, "field": field, "value": record[index[field]]}
                                  for field in STATUS_FIELDS]
                accounts.append({"accountNumber": record[index["Account Number"]], "submittedCode": raw,
                                 "classification": classification, "sources": references, "recordIndex": row_index})
                if classification == "Unclassified" or (linked and record.aggregate_blocked):
                    uncertain.append(row_index)
            known = {account["classification"] for account in accounts}
            if {"FFSTP", "NFFSTP"} <= known:
                first = next(a["recordIndex"] for a in accounts if a["classification"] in ("FFSTP", "NFFSTP"))
                cells = [[display_ids[customer]], [a["accountNumber"] for a in accounts],
                         [a["submittedCode"] for a in accounts], [a["classification"] for a in accounts],
                         [STATUS_REASON], [STATUS_ACTION], []]
                finding = flag(STATUS_CHECK, first, display_ids[customer], "status-conflict", cells,
                               source_fields=("Account Number", "Account Status Code"))
                finding["accounts"] = [{key: value for key, value in account.items() if key != "recordIndex"} for account in accounts]
                finding["sources"] = [reference for account in accounts for reference in account["sources"]]
                for account in accounts:
                    row_index = account["recordIndex"]
                    if linked:
                        source, _ = records[row_index].cell(index["Account Status Code"])
                        row_id = (source.filename, source.number)
                    else:
                        row_id = row_index
                    affected_records[STATUS_CHECK].add(row_id)
                    if account["classification"] != "Unclassified":
                        grading_affected_records[STATUS_CHECK].add(row_id)
            for row_index in uncertain:
                record = records[row_index]
                message = ("Account Status Code classification could not be verified: the submitted code is blank or has no active mapping."
                           if (not linked or record.parts[2] is not None) and
                           trim(record[index["Account Status Code"]]).casefold() not in status_mapping else
                           "Account Status Code classifications could not be fully compared because account linkage is unresolved.")
                warning = withhold(STATUS_CHECK, record, display_ids[customer], STATUS_FIELDS, message,
                                   "Account Status Code classification", record_index=row_index, customer_scope=True)
                for account in accounts:
                    if account["recordIndex"] == row_index:
                        warning.setdefault("accounts", []).append({key:value for key,value in account.items() if key!="recordIndex"})

    duplicate_review = None
    if enabled[DUPLICATE_PROFILE_CHECK]:
        profiles, profile_sources = {}, {}
        for customer, row_indices in duplicate_profile_rows.items():
            values, disputes, sources = {}, set(), {}
            for row_index in row_indices:
                record = records[row_index]
                if linked:
                    disputes.update(record.disputed or ())
                for field in DUPLICATE_PROFILE_FIELDS:
                    column = index[field]
                    if linked and not record.has(column):
                        continue
                    source = record.cell(column) if linked else (row_index, column)
                    key = (id(source[0]), source[1]) if linked else source
                    if key not in sources:
                        sources[key] = source
                        values.setdefault(field, set()).add(trim(record[column]))
            signature = duplicate_profile_signature(values, disputes)
            if signature is None:
                row_index = row_indices[0]
                withhold(DUPLICATE_PROFILE_CHECK, records[row_index], display_ids[customer], (COMPANY_NUMBER,),
                         "Duplicate profile comparison could not be verified because depositor classification is unresolved.",
                         "Depositor classification", record_index=row_index, customer_scope=True, reporting="submission")
                continue
            profiles[customer] = signature
            profile_sources[customer] = tuple(sources.values())
        groups, omissions = dq34.review_groups(profiles, display_ids=display_ids)
        reported_groups, evidence_count = [], 0
        for group in groups:
            group_evidence = sum(len(profile_sources[customer]) for customer in group["members"])
            if evidence_count + group_evidence > dq34.EVIDENCE_LIMIT:
                omissions.append(f"Evidence limit reached. {len(groups) - len(reported_groups):,} complete groups were omitted.")
                break
            evidence_count += group_evidence
            reported_groups.append(group)
            for customer in group["members"]:
                row_index = duplicate_profile_rows[customer][0]
                scvid = display_ids[customer]
                cells = [[scvid], [group["id"]], [str(group["score"])], [group["band"]],
                         [group["memberEvidence"][customer]], []]
                references = profile_sources[customer]
                finding = flag(DUPLICATE_PROFILE_CHECK, row_index, scvid, group["id"], cells,
                               grading_eligible=False, informational=True, sources=references if linked else None)
                finding["groupId"] = group["id"]
                finding["profileKey"] = customer
                if not linked:
                    affected_records[DUPLICATE_PROFILE_CHECK].update(i for i, _ in references)
                    if physical_rows is not None:
                        finding["sources"] = [
                            {"row": physical_rows[i + 1], "column": column + 1, "field": headers[column],
                             "value": records[i][column]} for i, column in references]
        duplicate_review = {"version": dq34.VERSION, "groups": reported_groups, "omissions": omissions,
                            "incomplete": bool(omissions), "unresolvedProfiles": len(duplicate_profile_rows) - len(profiles)}

    for nino in sorted(value for value, members in nino_members.items() if len(members) >= 2):
        members = nino_members[nino]
        group_id = f"Group {len(nino_groups) + 1}"
        reason = f"{len(members)} depositors share the same NINO"
        nino_groups.append({"id": group_id, "affectedCustomers": len(members), "reason": reason})
        for customer, row_indices in members.items():
            first = row_indices[0]
            _, scvid = identity(records[first])
            sources = tuple(records[i].cell(index[NINO]) for i in row_indices) if linked else None
            finding = flag(nino_check, first, scvid, group_id,
                           [[display_ids[customer]], [group_id], [], [reason], []], grading_eligible=False, sources=sources)
            finding["cells"][2] = list(dict.fromkeys(records[i][index[NINO]] for i in row_indices))
            if sources:
                for reference, (source, col) in zip(finding["sources"], sources):
                    reference["value"] = source.values[col]
            else:
                affected_records[nino_check].update(row_indices)
                if physical_rows is not None:
                    finding["sources"] = [
                        {"row": physical_rows[i + 1], "column": index[NINO] + 1, "field": NINO,
                         "value": records[i][index[NINO]]}
                        for i in row_indices]
    for address in sorted(key for key, members in address_members.items() if len(members) >= 4):
        members = address_members[address]
        group_id = f"Group {len(address_groups) + 1}"
        reason = CHECKS[address_check][1]
        address_groups.append({"id": group_id, "affectedCustomers": len(members), "reason": reason})
        for row_indices in members.values():
            for row_index in row_indices:
                record = records[row_index]
                _, scvid = identity(record)
                finding = flag(address_check, row_index, scvid, group_id, [[scvid], [group_id], [reason], []],
                               source_fields=("Address Line 1",))
                if physical_rows is not None:
                    finding.setdefault("sources", []).append(
                        {"row": physical_rows[row_index + 1], "column": 1, "field": "SCVID"})
    for row_indices in aggregate_rows.values():
        compare = not linked or records[row_indices[0]].has(index["Aggregate Balance"])
        for row_index, submitted, expected, difference, reason, grade, source_fields in aggregate_findings(
                records, index, row_indices, compare=compare):
            record = records[row_index]
            _, scvid = identity(record)
            if reason is None:
                withhold(AGGREGATE_CHECK, record, scvid, source_fields,
                         f"Expected Aggregate Balance is {expected}. Submitted Aggregate Balance could not be reliably determined. "
                         + record.aggregate_context, "Aggregate Balance comparison with submitted total", reporting="submission")
                continue
            status = record[index["Account Status Code"]]
            finding = flag(AGGREGATE_CHECK, row_index, scvid, [submitted, expected, difference, reason],
                           [[scvid], [status], [submitted], [expected], [difference], [reason]],
                           grading_eligible=grade, source_fields=source_fields, review=None if grade else reason)
            if not grade:
                finding["classification"] = "Could not verify"
    release = None
    postcode_reference_unavailable = False
    if postcode_rows:
        try:
            if lookup is None:
                raise PostcodeReferenceUnavailable()
            response = lookup(list(postcode_rows))
        except PostcodeReferenceUnavailable:
            postcode_reference_unavailable = True
            for rows in postcode_rows.values():
                for row_index, scvid, _, _ in rows:
                    withhold(4, records[row_index], scvid, ("Post Code",),
                             "UK postcode could not be verified because the postcode reference is unavailable.",
                             "UK postcode reference lookup", record_index=row_index)
        else:
            release = response["release"]
            for key in response["missing"]:
                for row_index, scvid, status, postcode in postcode_rows[key]:
                    reason = "UK postcode was not found in the postcode reference dataset"
                    flag(4, row_index, scvid, reason, [[scvid], [status], [postcode], [reason]], ["Post Code"])
    valid_totals = [amount for customer, amount in submitted_totals.items()
                    if amount is not None and customer not in disputed_total_customers]
    aggregate_amount = None
    if valid_totals:
        # Leave room for penny alignment and a carry when summing large amounts.
        with localcontext() as context:
            context.prec = max(28, max(amount.adjusted() for amount in valid_totals) + len(str(len(valid_totals))) + 4)
            aggregate_amount = f"{sum(valid_totals, Decimal(0)):.2f}"
    result = {
        "submissionOverview": {
            "uniqueAccounts": len(submitted_account_numbers),
            "totalAggregateBalance": {
                "amount": aggregate_amount,
                "excludedCustomers": len(display_ids) - len(valid_totals),
                "unresolvedRecords": unresolved_total_records,
            },
        },
        "records": len(records), "ids": len(display_ids), "affected": len(affected),
        "checksRun": [check[0] for check, active in zip(CHECKS, enabled) if active],
        "affectedRecords": [len(rows) for rows in affected_records],
        "affectedCustomers": [len(customers) for customers in affected_customers],
        "gradingAffected": len(grading_affected),
        "gradingAffectedRecords": [len(rows) for rows in grading_affected_records],
        "gradingAffectedCustomers": [len(customers) for customers in grading_customers],
        "results": [list(bucket.values()) for bucket in buckets],
    }
    if linked or unverified:
        result["unverified"] = list(unverified.values())
    if postcode_reference_unavailable:
        result.update(postcodeReferenceUnavailable=True, complete=False, partial=True)
    result["resultsByScvid"] = {
        "rows": [[display, sorted(failed_by_customer.get(key, ()))] for key, display in display_ids.items()],
        "total": sum(map(len, failed_by_customer.values())),
        "unlinked": [[filename, row, sorted(codes)] for (filename, row), codes in unlinked_failures.items()],
    }
    if enabled[COMPENSATION_CHECK]:
        result["compensationContext"] = {"standardLimit": f"{CURRENT_COMPENSATION_LIMIT:.2f}"}
    if status_snapshot is not None:
        result["accountStatusContext"] = status_snapshot
    if enabled[address_check]:
        result["addressGroups"] = address_groups
    if enabled[nino_check]:
        result["ninoGroups"] = nino_groups
    if duplicate_review is not None:
        result["dq34"] = duplicate_review
    if "DQ_17" in account_checks:
        result["firmContext"] = {"firm": firm, "creditUnion": credit_union,
                                 "source": "Local Settings selection" if credit_union is not None else "Unconfigured"}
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
