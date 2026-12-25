"""Local DQ syntax rules and 8 December 2026 policy decisions."""

from datetime import date
import re

DOB = "Customer Date of Birth"
FIRST = "Customer First Forename"
COMPANY_NUMBER = "Company Number"
NINO = "National Insurance Number"
PERSONAL_IDENTIFIERS = (NINO, "Passport Number", "Other National Identifier", "Other National Identity Number")
PERSONAL_FIELDS = ("Title", FIRST, "Customer Second Forename", "Customer Third Forename", "Previous Name",
                   DOB, *PERSONAL_IDENTIFIERS)
MIXED_DETAILS_REASON = "Depositor with personal fields and company details populated"
PHONES = ("Daytime Phone Number", "Evening Phone Number", "Mobile Phone Number")
NO_PHONE_REASON = "No phone number provided. Please enter a daytime, evening or mobile phone number."
EMAIL = "Email Address"
IDENTIFIER = "Other National Identifier"
IDENTITY_NUMBER = "Other National Identity Number"
BRRD = "BRRD Marking"
SECOND = "Customer Second Forename"
THIRD = "Customer Third Forename"
SURNAME = "Customer Surname or Company Name"
PREVIOUS = "Previous Name"
NAME_LABELS = {
    FIRST: "First forename", SECOND: "Second forename", THIRD: "Third forename",
    SURNAME: "Surname", PREVIOUS: "Previous name",
}
NAME_PAIRS = ((FIRST, SECOND), (FIRST, THIRD), (SECOND, THIRD),
              (SURNAME, FIRST), (SURNAME, SECOND), (SURNAME, THIRD), (SURNAME, PREVIOUS))
NAME_PUNCTUATION = '!$%*+;<=>?@|~^_"'
NAME_CHARACTER_LIST = "0-9" + NAME_PUNCTUATION
NAME_CHARACTERS = re.compile(r"[0-9" + re.escape(NAME_PUNCTUATION) + "]")
NAME_ACTION = "Please confirm whether the names are correctly reported in the SCV file as per the depositor’s identification documents"

CUSTOMER_RULE_FIELDS = {
    "DQ_5": (DOB,), "DQ_7": PHONES, "DQ_6": (EMAIL,),
    "DQ_42": (IDENTIFIER, IDENTITY_NUMBER),
    "DQ_15": (NINO,), "DQ_22": (COMPANY_NUMBER, *PERSONAL_FIELDS), "DQ_19": tuple(NAME_LABELS),
}
ACCOUNT_ENUMS = {
    "DQ_13": ("Product Type", frozenset(("IAA", "ISA", "NA", "FD1", "FD2", "FD4", "FP4P", "OTHER")),
              "Product Type is missing", "Product Type must be IAA, ISA, NA, FD1, FD2, FD4, FP4P or Other"),
    "DQ_16": ("Account Branch Jurisdiction", frozenset(("GBR", "GIB")),
              "Account Branch Jurisdiction is missing", "Account Branch Jurisdiction must be GBR or GIB"),
    "DQ_18": ("Structured Deposit Accounts", frozenset(("YES", "NO")),
              "Structured Deposit Accounts value is missing", "Structured Deposit Accounts must be Yes or No"),
}
LOCAL_PART = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+")
DOMAIN_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")
QUOTED_MAILBOX = re.compile(r'"(?:[^"\\\r\n]|\\[^\r\n])*"@([^@,;<>\s]+)')
DOMAIN_LITERAL = re.compile(r"\[[A-Za-z0-9:.]+\]")
DOB_DIGITS = re.compile(r"[0-9]{8}")
PHONE_DIGITS = re.compile(r"[0-9]+")
SORT_DIGITS = re.compile(r"[0-9]{6}")
YES_NO = frozenset(("YES", "NO"))
IDENTIFIERS = frozenset(("NID", "DL", "O"))
COMPANY_PLACEHOLDERS = frozenset(("n/a", "null", "tbc", "00000000", "unknown", "not known"))
ADDRESS_GROUP_FIELDS = (*(f"Address Line {i}" for i in range(1, 6)), "Post Code", "Country")

# ISO 3166-1 assigned alpha-2 codes, retrieved 2026-12-09 from https://www.iban.com/country-codes.
ISO_ALPHA2 = frozenset("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE
BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD
CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM
DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF
GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU
ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN
KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME
MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA
NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM
PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI
SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK
TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI
VN VU WF WS YE YT ZA ZM ZW
""".split())
BIC_STUDIO_FORMAT = re.compile(r"[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", re.ASCII | re.IGNORECASE)
NINO_FORMAT = re.compile(r"[A-Z]{2}[0-9]{6}[A-D]", re.ASCII | re.IGNORECASE)
NINO_PREFIX_LETTERS = frozenset("DFIQUV")
NINO_PREFIXES = frozenset(("BG", "GB", "KN", "NK", "NT", "TN", "ZZ"))


def is_company(trimmed_company_number):
    """Apply the local classification policy, including populated placeholder values."""
    return bool(trimmed_company_number)


def bic_reason(value):
    if not value:
        return "BIC field is blank"
    if not BIC_STUDIO_FORMAT.fullmatch(value):
        return "BIC must contain 8 or 11 characters in the approved format"
    if value[4:6].upper() not in ISO_ALPHA2:
        return "BIC country code must be an assigned ISO 3166-1 alpha-2 code"
    return None


def nino_reason(value):
    if not value:
        return "NINO field is blank"
    if not NINO_FORMAT.fullmatch(value):
        return "NINO must contain two letters, six digits and a final letter A, B, C or D"
    prefix = value[:2].upper()
    if NINO_PREFIX_LETTERS.intersection(prefix) or prefix[1] == "O" or prefix in NINO_PREFIXES:
        return "NINO has a prohibited prefix"
    return None


def email_result(value):
    """Return (reason, review_only) for the owner-approved ASCII dot-atom/DNS profile."""
    if not value:
        return "Email Address is missing", False  # OWNER POLICY (2026-12-08)
    quoted = QUOTED_MAILBOX.fullmatch(value)
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or (
        not quoted and any(c.isspace() for c in value)
    ):
        return "Email Address contains whitespace or control characters", False
    if quoted:
        local, domain = "", quoted[1]
    else:
        local, separator, domain = value.partition("@")
        if not separator or not local or not domain or "@" in domain or any(c in value for c in ",;<>"):
            return "Email Address must contain exactly one mailbox address", False
    if DOMAIN_LITERAL.fullmatch(domain):
        return "Email Address uses a domain literal outside the supported syntax; review required", True
    labels = domain.split(".")
    if local.startswith(".") or local.endswith(".") or ".." in local or len(labels) < 2 or any(
        not label or label.startswith("-") or label.endswith("-") for label in labels
    ):
        return "Email Address has invalid local-part or domain separators", False
    if any(not all(c.isalnum() or c == "-" for c in label) for label in labels):
        return "Email Address has invalid mailbox or domain syntax", False
    if quoted:
        return "Email Address uses a quoted local part outside the supported syntax; review required", True
    if not value.isascii():
        return "Email Address uses non-ASCII mailbox syntax outside the supported profile; review required", True
    if not LOCAL_PART.fullmatch(local) or any(not DOMAIN_LABEL.fullmatch(label) for label in labels):
        return "Email Address has invalid mailbox or domain syntax", False
    return None, False


def individual_name_findings(values):
    names = {field: value.casefold() for field, value in values.items() if value}
    for first, second in NAME_PAIRS:
        if first in names and names[first] == names.get(second):
            yield (first, second), f"{NAME_LABELS[first]} matches {NAME_LABELS[second].lower()}.", False
    if len(values.get(SURNAME, "")) == 1:
        yield (SURNAME,), "Surname contains only 1 character.", False
    for field, value in values.items():
        if NAME_CHARACTERS.search(value):
            yield (field,), f"{NAME_LABELS[field]} contains characters in the list {NAME_CHARACTER_LIST}", False
    first = names.get(FIRST)
    if first and names.get(SURNAME, "").startswith(first + " "):
        yield (SURNAME,), "Full name potentially in the surname field", False


def customer_findings(code, values, company):
    """Yield affected fields, reason, and whether the conclusion is unverified."""
    if code == "DQ_5":
        value = values[DOB]
        if company:
            if value:
                yield (DOB,), "Date of Birth must be blank for a non-individual", False
            elif any(values.get(field) for field in (FIRST, *PERSONAL_IDENTIFIERS)):
                yield (DOB,), "Date of Birth is missing despite personal details being populated", False
            return
        elif not value:
            yield (DOB,), "Date of Birth is missing for an individual", False
        if value:
            if not DOB_DIGITS.fullmatch(value):
                yield (DOB,), "Date of Birth must contain exactly eight ASCII digits in DDMMYYYY format", False
            else:
                try:
                    date(int(value[4:]), int(value[2:4]), int(value[:2]))
                except ValueError:
                    yield (DOB,), "Date of Birth is not a valid calendar date", False
    elif code == "DQ_19":
        if not company:
            yield from individual_name_findings(values)
    elif code == "DQ_7":
        for field, value in values.items():
            if value and not PHONE_DIGITS.fullmatch(value):
                yield (field,), field + " must contain numbers only", False
    elif code == "DQ_6":
        reason, review = email_result(values[EMAIL])
        if reason:
            yield (EMAIL,), reason, review
    elif code == "DQ_15":
        if nino_reason(values[NINO]):
            yield (NINO,), "Missing or invalid National Insurance Number", False
    elif code == "DQ_22":
        populated = tuple(field for field in PERSONAL_FIELDS if values.get(field))
        if company and populated:
            yield (COMPANY_NUMBER, *populated), MIXED_DETAILS_REASON, False
    elif code == "DQ_42":
        identifier, number = values[IDENTIFIER], values[IDENTITY_NUMBER]
        if not identifier and not number:
            return
        if not identifier or not number:
            missing = IDENTITY_NUMBER if identifier else IDENTIFIER
            yield (missing,), missing + " is missing", False
        if identifier and identifier.upper() not in IDENTIFIERS:
            yield (IDENTIFIER,), "Other National Identifier must be NID, DL or O", False
        if number and not number.isalnum():
            yield (IDENTITY_NUMBER,), "Other National Identity Number must be alphanumeric", False
