"""DQ_34 v1 candidate search, scoring and review groups."""
from collections import defaultdict
from datetime import date
from functools import lru_cache
from itertools import combinations, product
import re

VERSION = "DQ_34 v2.1"
ACTION = "Compare this depositor record with the others shown with the same Group ID and confirm if this is a duplicate."
CANDIDATE_LIMIT = 100_000
REPORT_ROW_LIMIT = 20_000
EVIDENCE_LIMIT = 200_000
INDIVIDUAL_FIELDS = ("First Forename", "Surname", "DOB", "Postcode", "NINO", "Passport Number")
COMPANY_FIELDS = ("Company Number", "Company Name", "Complete address")


def normalise_name(value):
    return " ".join(value.split()).casefold()


def calendar_dob(value):
    if len(value) != 8 or not value.isascii() or not value.isdecimal():
        return None
    try:
        return date(int(value[4:]), int(value[2:4]), int(value[:2]))
    except ValueError:
        return None


def fuzzy(left, right):
    if not left or not right or left == right or abs(len(left) - len(right)) > 1:
        return False
    if min(sum(char.isalpha() for char in left), sum(char.isalpha() for char in right)) < 4:
        return False
    if len(left) > len(right):
        left, right = right, left
    start = next((i for i, ch in enumerate(left) if ch != right[i]), len(left))
    if len(left) < len(right):
        return left[start:] == right[start + 1:]
    if left[start + 1:] == right[start + 1:]:
        return True
    return (left[start:start + 2].isalpha() and left[start:start + 2] == right[start:start + 2][::-1]
            and left[start + 2:] == right[start + 2:])


def name_match(left, right, *, initial=False):
    if left and left == right:
        return "exact"
    if fuzzy(left, right):
        return "fuzzy"
    if initial and left and right:
        short, long = sorted((left, right), key=len)
        if len(short) == 1 and short.isalpha() and len(long) > 1 and long.startswith(short):
            return "initial"
    return ""


def band(score):
    return "High" if score >= 80 else "Medium" if score >= 60 else "Low"


@lru_cache(maxsize=4096)
def evidence_statements(detail):
    """Format immutable scoring text once; member-specific status text stays outside the cache."""
    statements = []
    for item in detail.split("; "):
        if item.startswith("Different usable Company Numbers"):
            continue
        if item.startswith("Different valid NINOs"):
            statements.append(item)
            continue
        item = item.replace(" (+0)", "")
        item = re.sub(r" \(before cap: \d+\)", "", item)
        item = re.sub(r" cap the score at \d+", " limit the Match Score", item)
        item = item.replace(" (identifier points already awarded for NINO)", "")
        item = item.replace(" matches exactly", " Exact").replace(" matches exact", " Exact")
        item = item.replace(" matches fuzzy", " Fuzzy").replace(" matches initial", " Initial Matches")
        item = item.replace(" matches with a day/month swap", " Day and Month Swapped")
        item = item.replace(" disputed", " Has Conflicting Submitted Values")
        item = item.replace(" unavailable", " Blank")
        for word in ("blank", "differs", "disputed", "invalid", "unavailable", "incomplete"):
            item = re.sub(r"\b" + word + r"\b", word.capitalize(), item)
        statements.append(item)
    return tuple(statements)


def qualifying_evidence(detail, members=(), profiles=None, display_ids=None):
    # Keep submitted identifiers out of the process-level formatting cache.
    prefix, detail = detail.split(": ", 1) if detail.startswith("Comparison SCVID ") else ("", detail)
    statements = list(evidence_statements(detail))
    if profiles and members:
        company = profiles[members[0]][0]
        fields = COMPANY_FIELDS if company else INDIVIDUAL_FIELDS
        for i, field in enumerate(fields):
            states = defaultdict(list)
            for member in members:
                state, value = profiles[member][1][i]
                if value is None:
                    states[state].append((display_ids or {}).get(member, member))
            if not states:
                continue
            statements = [item for item in statements if not item.startswith(field + " ") or "(+" in item]
            for state, affected in states.items():
                label = {"blank": "Blank", "unavailable": "Blank", "invalid": "Invalid",
                         "disputed": "Has Conflicting Submitted Values", "incomplete": "Incomplete"}[state]
                suffix = " for SCVID " + ", ".join(affected) if len(affected) < len(members) else ""
                statements.append(field + " " + label + suffix)
    return (prefix + ": " if prefix else "") + "; ".join(statements).rstrip(".") + "."


def compare(company, left, right):
    a, b = ([value for _, value in fields] for fields in (left, right))
    routes, points, notes = [], [], []
    names = COMPANY_FIELDS if company else INDIVIDUAL_FIELDS

    def explain(i, result, weight, *, description=None):
        field = names[i]
        points.append(weight)
        if result:
            notes.append(f"{description or (field + ' matches ' + result)} (+{weight})")
        elif a[i] is not None and b[i] is not None:
            notes.append(f"{field} differs (+0)")
        else:
            states = " and ".join(dict.fromkeys(state for state, value in (left[i], right[i]) if value is None))
            notes.append(f"{field} {states} (+0)")

    exact = [x is not None and x == y for x, y in zip(a, b)]
    if company:
        name = name_match(a[1], b[1])
        if exact[0]:
            routes.append("Exact usable Company Number")
        if name == "exact":
            routes.append("Exact Company Name")
        if name == "fuzzy" and exact[2]:
            routes.append("Fuzzy Company Name and exact complete address")
        if not routes:
            return None
        explain(0, "exactly" if exact[0] else "", 65 if exact[0] else 0)
        explain(1, name, {"exact": 25, "fuzzy": 15}.get(name, 0))
        explain(2, "exactly" if exact[2] else "", 10 if exact[2] else 0)
        cap = 59 if a[0] and b[0] and not exact[0] else None
        cap_field = "usable Company Numbers"
    else:
        first = name_match(a[0], b[0], initial=True)
        surname = name_match(a[1], b[1])
        if first == surname == "exact":
            routes.append("Exact First Forename and Surname")
        if exact[4]:
            routes.append("Exact valid NINO")
        if exact[5]:
            routes.append("Exact usable Passport Number")
        if exact[2] and exact[3]:
            routes.append("Exact valid DOB and postcode")
        if {first, surname} == {"exact", "fuzzy"} and exact[3]:
            routes.append("One exact name, one fuzzy name and exact postcode")
        if surname == "exact" and exact[3] and first == "initial":
            routes.append("Exact Surname and postcode with matching first initial")
        if exact[2] and first in ("exact", "fuzzy") and surname in ("exact", "fuzzy") and "fuzzy" in (first, surname):
            routes.append("Exact valid DOB and both names match, including a fuzzy match")
        if not routes:
            return None
        swap = (not exact[2] and a[2] and b[2] and a[2].year == b[2].year
                and (a[2].day, a[2].month) == (b[2].month, b[2].day))
        explain(0, first, {"exact": 15, "fuzzy": 10, "initial": 5}.get(first, 0))
        explain(1, surname, {"exact": 20, "fuzzy": 12}.get(surname, 0))
        explain(2, "exactly" if exact[2] else "with a day/month swap" if swap else "", 25 if exact[2] else 10 if swap else 0)
        explain(3, "exactly" if exact[3] else "", 15 if exact[3] else 0)
        explain(4, "exactly" if exact[4] else "", 25 if exact[4] else 0)
        explain(5, "exactly" if exact[5] else "", 25 if exact[5] and not exact[4] else 0,
                description="Passport Number matches exactly (identifier points already awarded for NINO)" if exact[5] and exact[4] else None)
        cap = 79 if a[4] and b[4] and not exact[4] else None
        cap_field = "valid NINOs"
    score = sum(points)
    if (not company and first == surname == "exact" and exact[2]
            and all(sum(ch.isalpha() for ch in value) > 1 for value in a[:2]) and score < 80):
        score = 80
        notes.append("Score raised to 80 because First Forename, Surname and valid DOB all match exactly.")
    if cap is not None:
        notes.append(f"National Insurance Numbers Differ; Final score limited to {cap}." if not company and score > cap else f"Different {cap_field}")
        score = min(score, cap)
    return tuple(routes), max(0, min(100, score)), "; ".join(notes)


@lru_cache(maxsize=8192)
def name_keys(value):
    if not value:
        return ()
    # A deletion signature also covers an adjacent swap. Pair scoring verifies the actual edit.
    return tuple(dict.fromkeys((value, *(value[:i] + value[i + 1:] for i in range(len(value)) if len(value) > 1))))


def search_keys(company, signature):
    values = tuple(value for _, value in signature)
    if company:
        number, name, address = values
        if number:
            yield ("company-number", number)
        if name:
            yield ("company-name", name)
        if address:
            yield from (("address-name", address, key) for key in name_keys(name))
    else:
        first, surname, dob, postcode, nino, passport = values
        for key in (("names", first, surname), ("nino", nino), ("passport", passport),
                    ("dob-postcode", dob, postcode), ("first-postcode", first, postcode),
                    ("surname-postcode", surname, postcode)):
            if all(key[1:]):
                yield key
        if dob:
            yield from (("dob-name", dob, key) for key in name_keys(first))


def cover(edges):
    """Cover a route's edges with cliques so a chain cannot become a group."""
    neighbours = defaultdict(set)
    for left, right in edges:
        if left != right:
            neighbours[left].add(right)
            neighbours[right].add(left)
    remaining = set(edges)
    if neighbours and len(remaining) - sum(a == b for a, b in remaining) == len(neighbours) * (len(neighbours) - 1) // 2:
        yield tuple(sorted(neighbours))
        remaining.difference_update(edges_between(neighbours))
        remaining.difference_update((member, member) for member in neighbours)
    for left, right in sorted(edges):
        if (left, right) not in remaining:
            continue
        members = {left, right}
        candidates = neighbours[left] & neighbours[right]
        while candidates:
            member = min(candidates)
            members.add(member)
            candidates.intersection_update(neighbours[member])
        yield tuple(sorted(members))
        remaining.difference_update(edges_between(members))
        remaining.difference_update((member, member) for member in members)


def edges_between(members):
    return combinations(sorted(members), 2)


def review_groups(profiles, *, candidate_limit=CANDIDATE_LIMIT, row_limit=REPORT_ROW_LIMIT, display_ids=None):
    """Index distinct scoring signatures. Identical profiles are expanded only for reporting."""
    types = defaultdict(list)
    for customer, signature in sorted(profiles.items()):
        types[signature].append(customer)
    signatures = list(types)
    customers = list(types.values())
    signature_ids = {customer: i for i, members in enumerate(customers) for customer in members}
    by_key = defaultdict(list)
    for i, (company, signature) in enumerate(signatures):
        for key in search_keys(company, signature):
            by_key[key].append(i)
    assessed, scores, route_edges = set(), {}, defaultdict(set)

    def consider(pair):
        if pair in assessed:
            return True
        if len(assessed) >= candidate_limit:
            return False
        assessed.add(pair)
        left, right = pair
        company, signature = signatures[left]
        result = compare(company, signature, signatures[right][1])
        if result:
            routes, score, narrative = result
            scores[pair] = (score, narrative)
            for route in routes:
                route_edges[route].add(pair)
        return True

    incomplete = []
    # Self-comparisons cover all distinct SCVIDs sharing one scoring signature in linear output space.
    for i, members in enumerate(customers):
        if len(members) > 1 and not consider((i, i)):
            incomplete.append(f"Candidate comparison limit ({candidate_limit:,}) reached. Remaining profile comparisons were omitted.")
            break
    if not incomplete:
        for ids in by_key.values():
            if not all(consider(pair) for pair in edges_between(ids)):
                incomplete.append(f"Candidate comparison limit ({candidate_limit:,}) reached. Remaining indexed profile comparisons were omitted.")
                break

    grouped = {}
    stopped = False
    for route, edges in route_edges.items():
        for members in cover(edges):
            choices = [([customers[i]] if (i, i) in edges else [(customer,) for customer in customers[i]])
                       for i in members]
            pairs = (*edges_between(members), *((i, i) for i in members if (i, i) in edges and len(customers[i]) > 1))
            lowest_pair = min(pairs, key=lambda pair: scores[pair])
            score, detail = scores[lowest_pair]
            for choice in product(*choices):
                matching = tuple(sorted(customer for group in choice for customer in group))
                if matching not in grouped and len(grouped) >= row_limit:
                    incomplete.append("Group construction limit reached. Remaining overlapping groups were omitted.")
                    stopped = True
                    break
                pair_members = [next(member for member in customers[i] if member in matching) for i in lowest_pair]
                if lowest_pair[0] == lowest_pair[1]:
                    pair_members = [member for member in customers[lowest_pair[0]] if member in matching][:2]
                label = "Comparison SCVID " + " and ".join((display_ids or {}).get(member, member) for member in pair_members) + ": "
                entry = grouped.setdefault(matching, (score, label + detail, set()))
                entry[2].add(route)
            if stopped:
                break
        if stopped:
            break
    ranked, larger_groups = [], defaultdict(list)
    for matching in sorted(grouped, key=lambda members: (-len(members), members)):
        # A larger shared-evidence group already shows all the pairs in a strict subset.
        smallest_index = min(matching, key=lambda member: len(larger_groups[member]))
        member_set = frozenset(matching)
        if any(member_set < bigger for bigger in larger_groups[smallest_index]):
            continue
        for member in matching:
            larger_groups[member].append(member_set)
        score, detail, routes = grouped[matching]
        ranked.append((score, matching, qualifying_evidence(detail, matching, profiles, display_ids)))
    ranked.sort(key=lambda group: (-group[0], group[1]))
    groups, rows = [], 0
    for score, members, narrative in ranked:
        if rows + len(members) > row_limit:
            incomplete.append(f"Detail limit ({row_limit:,} rows) reached. {len(ranked) - len(groups):,} groups were omitted.")
            break
        rows += len(members)
        group_id = f"{len(groups) + 1:03d}"
        groups.append({"id": group_id, "members": members, "score": score, "band": band(score),
                       "narrative": narrative,
                       "memberEvidence": member_evidence(members, score, group_id, profiles,
                                                         display_ids or {}, signature_ids, scores)})
    return groups, incomplete


def member_evidence(members, group_score, group_id, profiles, display_ids, signature_ids, scores):
    """Present cached comparisons only; do not rescore or change group membership.

    Identical scoring signatures share a cached pair. Work by signature cohorts
    so a large identical-profile group needs no quadratic pair expansion.
    """
    cohorts = defaultdict(list)
    for member in members:
        cohorts[signature_ids[member]].append(member)
    states = {signature: tuple((state, value is None) for state, value in profiles[cohort[0]][1])
              for signature, cohort in cohorts.items()}
    constant_evidence = {}
    if len(cohorts) == 1 and len(members) > 13:
        signature = signature_ids[members[0]]
        comparison_score, detail = scores[signature, signature]
        explanation = qualifying_evidence(detail, members[:2], profiles, display_ids)
        difference = (f" Comparison score {comparison_score}; displayed group score {group_score}."
                      if comparison_score != group_score else "")
        text = f"Matches all other {len(members) - 1:,} members of Group {group_id}.{difference} {explanation}"
        return dict.fromkeys(members, text)
    evidence = {}
    for member in members:
        combined = defaultdict(list)
        for other_signature, cohort in cohorts.items():
            others = [other for other in cohort if other != member]
            if not others:
                continue
            pair = tuple(sorted((signature_ids[member], other_signature)))
            comparison_score, detail = scores[pair]
            if states[signature_ids[member]] == states[other_signature]:
                # Different usable values may share identical comparison text.
                # Equal missing-value states never require member-specific ID suffixes.
                cache_key = (detail, states[other_signature])
                if cache_key not in constant_evidence:
                    constant_evidence[cache_key] = qualifying_evidence(detail, (member, others[0]), profiles, display_ids)
                explanation = constant_evidence[cache_key]
            else:
                explanation = qualifying_evidence(detail, (member, *others), profiles, display_ids)
            combined[comparison_score, explanation].extend(others)
        paragraphs = []
        for (comparison_score, explanation), others in combined.items():
            if len(combined) == 1 and len(others) > 12:
                target = f"all other {len(others):,} members of Group {group_id}"
            else:
                labels = [display_ids.get(other, other) for other in sorted(others)]
                target = " and ".join(labels) if len(labels) < 3 else ", ".join(labels[:-1]) + " and " + labels[-1]
            difference = (f" Comparison score {comparison_score}; displayed group score {group_score}."
                          if comparison_score != group_score else "")
            paragraphs.append(f"Matches {target}.{difference} {explanation}")
        evidence[member] = "\n\n".join(paragraphs)
    return evidence
