"""Match each source record to a FHIR resource and judge every fact.

Outcomes
  kept       in the field FHIR defines for it
  shortened  a date that is right but less precise
  moved      still in the resource, but not where a FHIR client would look
  changed    the field holds something different
  lost       not in the resource
  caution    stored the way HL7's C-CDA on FHIR guide says, but easy to misread
  unclear    the source itself is ambiguous; left out of the score
"""
import re
from dataclasses import dataclass, field

from . import dates
from .target import concept_codes, concept_words, dig, leaves, show_concept

OUTCOMES = ("kept", "shortened", "caution", "moved", "changed", "lost", "unclear")
PROBLEMS = ("lost", "changed", "moved")
NONE_KNOWN_CODES = {"716186003", "409137002", "429625007", "428607008", "160244002", "1003774007",
                    "160245001", "787481004", "1287211007"}
MED_STATUS = {
    "active": {"active"}, "completed": {"completed", "stopped"}, "aborted": {"stopped", "cancelled"},
    "suspended": {"on-hold"}, "held": {"on-hold"}, "cancelled": {"cancelled", "stopped"},
    "nullified": {"entered-in-error"}, "new": {"draft", "active", "intended"}}
RESULT_STATUS = {
    "completed": {"final", "corrected", "amended"}, "active": {"registered", "preliminary"},
    "aborted": {"cancelled"}, "cancelled": {"cancelled"}, "suspended": {"registered", "preliminary"}, "held": {"registered"}}
UNIT_HOURS = {"s": 1 / 3600, "min": 1 / 60, "h": 1, "d": 24, "wk": 168, "mo": 730.5, "a": 8766}
COMPARATORS = {">": (0, False), ">=": (0, True), "<": (1, False), "<=": (1, True)}


@dataclass
class Judgement:
    field: str
    outcome: str
    expected: str
    found: str
    line: int
    level: str = ""
    note: str = ""


@dataclass
class Result:
    record: object
    resource: dict = None
    facts: list = field(default_factory=list)


def check(records, bundle, document_date=None):
    results = []
    for kind in ("medication", "allergy", "problem", "result"):
        group = [r for r in records if r.kind == kind]
        for record, resource in _match(kind, group, bundle):
            results.append(_judge(record, resource, bundle, document_date))
    order = {id(r): i for i, r in enumerate(records)}
    return sorted(results, key=lambda r: order[id(r.record)])


# ---------------------------------------------------------------- matching

def _match(kind, records, bundle):
    resources = bundle.of_kind(kind)
    pairs = []
    for i, record in enumerate(records):
        for j, resource in enumerate(resources):
            score = _score(record, resource, bundle)
            if score >= 3:
                pairs.append((-score, i, j))
    taken_i, taken_j, chosen = set(), set(), {}
    for _, i, j in sorted(pairs):
        if i not in taken_i and j not in taken_j:
            taken_i.add(i)
            taken_j.add(j)
            chosen[i] = resources[j]
    return [(r, chosen.get(i)) for i, r in enumerate(records)]


def _score(record, resource, bundle):
    parts = bundle.linked(record.kind, resource)
    concept = bundle.main_code(record.kind, resource)
    score = 0
    identifiers = " ".join(str(x).lower() for x in leaves(resource.get("identifier")))
    if any((ext or root).lower() in identifiers and (not ext or root.lower() in identifiers)
           for root, ext in record.ids):
        score += 6
    wanted = {c for c, _ in record.codes}
    if wanted & set(concept_codes(concept)):
        score += 5
    elif wanted & {str(x) for x in leaves(parts)}:
        score += 3
    if any(_same_words(record.label, w) for w in concept_words(concept)):
        score += 3
    if score:
        texts = [str(x) for x in leaves(parts)]
        for fact in record.facts:
            if fact.field in ("start", "onset", "time") and any(dates.compare(fact.value, t) for t in texts):
                score += 1
            elif fact.field == "value" and fact.value[0] == "quantity" and any(_same_number(fact.value[1], t) for t in texts):
                score += 1
    return score


def _same_words(a, b):
    return " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())


def _same_number(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- judging

def _judge(record, resource, bundle, document_date):
    result = Result(record, resource)
    if record.none_known:
        result.facts.append(_judge_none_known(record, resource, bundle))
        return result
    if resource is None:
        result.facts = [Judgement("record", "lost", record.label, "no matching resource",
                                  (record.fact("code") or record).line, "high", _missing_note(record, bundle))]
        return result
    parts = bundle.linked(record.kind, resource)
    for fact in record.facts:
        outcome, found, note = _FIELDS[fact.field](fact, record, resource, bundle, parts, document_date)
        level = _level(fact, outcome)
        result.facts.append(Judgement(fact.field, outcome, fact.shown, found, fact.line, level, note))
    return result


def _missing_note(record, bundle):
    words = [str(x).lower() for r in bundle.resources for x in leaves(r) if isinstance(x, str) and "<div" in x]
    name = record.label.lower().split()[0] if record.label else ""
    if len(name) > 4 and any(name in w for w in words):
        return "No structured record exists. The name still appears in narrative text, which software does not normally read."
    return "The whole record is missing from the output."


def _level(fact, outcome):
    if outcome not in PROBLEMS:
        return ""
    if fact.field == "negated":
        return "high"
    if outcome == "moved":
        return "low"
    return "high" if fact.field in ("status", "code", "name", "value", "dose") else "medium"


def _judge_none_known(record, resource, bundle):
    place = Judgement("none known", "lost", record.label, "no statement found", record.line, "medium")
    if resource is None:
        candidates = [r for r in bundle.of_kind(record.kind)
                      if set(concept_codes(bundle.main_code(record.kind, r))) & NONE_KNOWN_CODES]
        resource = candidates[0] if candidates else None
    if resource is not None:
        codes = set(concept_codes(bundle.main_code(record.kind, resource)))
        if codes & NONE_KNOWN_CODES or _negation_field(record.kind, resource):
            place.outcome, place.level, place.found = "kept", "", "stated in the resource"
        elif "no-known-reaction-risk" in leaves(resource):
            place.outcome, place.level, place.found = "caution", "", _status_words(resource) + "; negative only in an extension"
            place.note = EXTENSION_NOTE
        else:
            place.outcome, place.level = "changed", "high"
            place.found = show_concept(bundle.main_code(record.kind, resource))
            place.note = "The output has a record here, but nothing says it is a negative."
        return place
    reasons = {c for r in bundle.resources if r.get("resourceType") == "Composition"
               for c in dig(r, "section", "emptyReason", "coding", "code")}
    if "nilknown" in reasons:
        place.outcome, place.level, place.found = "kept", "", "empty section marked nilknown"
    return place


def _negation_field(kind, resource):
    if kind == "medication":
        return resource.get("doNotPerform") is True or resource.get("status") in ("not-taken", "not-done")
    return "refuted" in dig(resource, "verificationStatus", "coding", "code")


def _elsewhere(test, parts):
    """The first scalar anywhere in the resource that passes the test."""
    return next((str(x) for x in leaves(parts) if test(x)), None)


def _absent(test, parts, note=""):
    other = _elsewhere(test, parts)
    return ("moved", other, note) if other is not None else ("lost", "absent", note)


EXTENSION_NOTE = ("HL7's guide allows this, but a client that does not read the "
                  "extension sees an ordinary, current allergy.")


def _status_words(resource):
    status = dig(resource, "clinicalStatus", "coding", "code") + dig(resource, "verificationStatus", "coding", "code")
    return ", ".join(status) or str(resource.get("status", "no status"))


def _negated(fact, record, resource, bundle, parts, _):
    if _negation_field(record.kind, resource):
        return "kept", "marked as negative", ""
    if "no-known-reaction-risk" in leaves(parts):
        return "caution", _status_words(resource) + "; negative only in an extension", EXTENSION_NOTE
    return "lost", _status_words(resource), "The output reads as if the patient has or takes this."


def _code(fact, record, resource, bundle, parts, _):
    concept = bundle.main_code(record.kind, resource)
    wanted = {c for c, _ in fact.value}
    if wanted & set(concept_codes(concept)):
        return "kept", show_concept(concept), ""
    other = _elsewhere(lambda x: str(x) in wanted, parts)
    if other and record.negated and "no-known-reaction-risk" in leaves(parts):
        return "kept", f"{other}, in the exposure-risk extension", ""
    if other:
        return "moved", f"{other}, outside the main code", ""
    if concept_codes(concept):
        return "changed", show_concept(concept), ""
    if concept_words(concept):
        return "lost", f"text only: {show_concept(concept)}", "The name survives but the code does not."
    return "lost", "absent", ""


def _name(fact, record, resource, bundle, parts, _):
    words = concept_words(bundle.main_code(record.kind, resource))
    if any(_same_words(fact.value, w) for w in words):
        return "kept", words[0], ""
    if words:
        return "changed", words[0], ""
    return _absent(lambda x: _same_words(fact.value, x), parts)


def _status(fact, record, resource, bundle, parts, document_date):
    value, basis = fact.value
    if record.kind in ("allergy", "problem"):
        found = dig(resource, "clinicalStatus", "coding", "code")
        if not found:
            return "lost", "absent", "Clients often treat a record with no status as current."
        groups = {"active": "active", "recurrence": "active", "relapse": "active",
                  "inactive": "ended", "resolved": "ended", "remission": "ended"}
        if groups.get(found[0]) == groups[value]:
            return "kept", found[0], ""
        if basis == "concern" and value == "active":
            return "changed", found[0], "Nothing in the source says this has ended."
        if basis == "concern":
            return "unclear", found[0], "Only the concern's tracking status is given, not the condition's own."
        return "changed", found[0], ""
    found = resource.get("status")
    if not found:
        return "lost", "absent", ""
    allowed = (MED_STATUS if record.kind == "medication" else RESULT_STATUS).get(value)
    if allowed is None:
        return "unclear", found, "Unrecognised source status."
    if found in allowed:
        return "kept", found, ""
    if record.kind == "medication" and {value, found} == {"active", "completed"}:
        # "completed" can mean the order is written rather than the course is over.
        past = basis and document_date and basis[:8] < document_date[:8]
        if value == "active" and past:
            return "unclear", found, "The source says active but its end date has passed."
        if value == "completed" and not past:
            return "unclear", found, "The source says completed but gives no past end date."
    return "changed", found, ""


def _date_at(getter):
    def judge(fact, record, resource, bundle, parts, _):
        found = getter(resource)
        for text in found:
            outcome = dates.compare(fact.value, text)
            if outcome:
                return outcome, text, ""
        other = _elsewhere(lambda x: dates.compare(fact.value, x), parts)
        if other:
            return "moved", f"{other}, in another field", ""
        if fact.field == "onset" and not found and resource.get("onsetAge"):
            return "caution", f"onset age {resource['onsetAge'].get('value')}", "FHIR stores one kind of onset. The age was kept and the date dropped."
        return ("changed", str(found[0]), "") if found else ("lost", "absent", "")
    return judge


def _dosage(resource):
    dosage = resource.get("dosageInstruction") or resource.get("dosage") or []
    return dosage if isinstance(dosage, list) else [dosage]


def _starts(resource):
    d = _dosage(resource)
    return (dig(resource, "effectivePeriod", "start") + dig(resource, "effectiveDateTime")
            + dig(d, "timing", "repeat", "boundsPeriod", "start") + dig(d, "timing", "event")
            + dig(resource, "onsetDateTime") + dig(resource, "onsetPeriod", "start") + dig(resource, "effectiveInstant"))


def _ends(resource):
    return (dig(resource, "effectivePeriod", "end") + dig(_dosage(resource), "timing", "repeat", "boundsPeriod", "end")
            + dig(resource, "abatementDateTime") + dig(resource, "abatementPeriod", "start") + dig(resource, "abatementPeriod", "end"))


def _end(fact, record, resource, bundle, parts, _):
    if record.kind == "allergy":
        # The end date lives in an extension, so any end-like field is accepted.
        rest = [{k: v for k, v in p.items() if k not in ("onsetDateTime", "onsetPeriod", "recordedDate")} for p in parts]
        other = _elsewhere(lambda x: dates.compare(fact.value, x), rest)
        return ("kept", other, "") if other else ("lost", "absent", "HL7's guide puts this in the allergyintolerance-abatement extension.")
    return _date_at(_ends)(fact, record, resource, bundle, parts, _)


def _units(quantity):
    return {str(quantity.get(k)) for k in ("unit", "code") if quantity.get(k)}


def _same_quantity(value, unit, quantity):
    return _same_number(value, quantity.get("value")) and (unit in (None, "1") or unit in _units(quantity))


def _show_quantity(q):
    return " ".join(str(x) for x in (q.get("comparator"), q.get("value"), q.get("unit") or q.get("code")) if x is not None)


def _quantity_in(fact, quantities, ranges, texts, parts):
    kind, value, unit = fact.value
    if kind == "quantity":
        if any(_same_quantity(value, unit, q) and not q.get("comparator") for q in quantities):
            return "kept", fact.shown, ""
        if unit in (None, "1") and any(_same_number(value, t) for t in texts):
            return "kept", fact.shown, ""
    else:
        for q in quantities:
            side = COMPARATORS.get(q.get("comparator"))
            if side and value[1 - side[0]] is None and value[side[0]] \
                    and value[side[0]][1] == side[1] and _same_quantity(value[side[0]][0], unit, q):
                return "kept", _show_quantity(q), ""
        for r in ranges:
            if all((b is None and not r.get(k)) or (b and _same_quantity(b[0], unit, r.get(k) or {}))
                   for b, k in zip(value, ("low", "high"))):
                return "kept", fact.shown, ""
    if quantities or ranges:
        shown = [_show_quantity(q) for q in quantities] + [
            " to ".join(_show_quantity(r[k]) for k in ("low", "high") if r.get(k)) for r in ranges]
        note = ""
        if kind == "range" and any(_same_number(b[0], q.get("value")) for b in value if b for q in quantities):
            note = "The number survives but its limit (more than, at least) does not match."
        return "changed", "; ".join(shown), note
    if texts:
        numbers = [value] if kind == "quantity" else [b[0] for b in value if b]
        inside = any(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d.]*\d)", str(t)) for n in numbers for t in texts)
        return ("moved" if inside else "changed"), str(texts[0]), "Kept as text, not as a number." if inside else ""
    return "lost", "absent", ""


def _dose(fact, record, resource, bundle, parts, _):
    rate = dig(_dosage(resource), "doseAndRate")
    return _quantity_in(fact, dig(rate, "doseQuantity"), dig(rate, "doseRange"), dig(_dosage(resource), "text"), parts)


def _value(fact, record, resource, bundle, parts, _):
    kind, value, _unit = fact.value
    if kind == "code":
        concepts = dig(resource, "valueCodeableConcept")
        wanted = {c for c, _ in value}
        if any(wanted & set(concept_codes(c)) for c in concepts):
            return "kept", show_concept(concepts[0]), ""
        words = [show_concept(c) for c in concepts] + dig(resource, "valueString")
        if words:
            return ("moved", words[0], "The words survive but the code does not.") if any(
                _same_words(fact.shown, w) for w in words) else ("changed", words[0], "")
        return _absent(lambda x: str(x) in wanted, parts)
    if kind == "text":
        words = dig(resource, "valueString") + [w for c in dig(resource, "valueCodeableConcept") for w in concept_words(c)]
        if any(_same_words(value, w) for w in words):
            return "kept", value, ""
        if words:
            return "changed", words[0], ""
        return _absent(lambda x: _same_words(value, x), parts)
    texts = dig(resource, "valueInteger") + dig(resource, "valueString")
    return _quantity_in(fact, dig(resource, "valueQuantity"), dig(resource, "valueRange"), texts, parts)


def _range(fact, record, resource, bundle, parts, _):
    ranges = [{k: r[k] for k in ("low", "high") if r.get(k)} for r in dig(resource, "referenceRange")]
    others = [f for f in record.facts if f.field == "reference range" and f is not fact]
    if fact.value[0] == "range" and others:
        # Do not call a range "changed" because a different range was kept.
        claimed = [r for r in ranges if any(
            o.value[0] == "range" and _quantity_in(o, [], [r], [], [])[0] == "kept" for o in others)]
        if ranges and _quantity_in(fact, [], ranges, [], [])[0] != "kept" and len(claimed) == len(ranges):
            return "lost", "absent", "The result has several ranges and only another one was kept."
    texts = [t for t in dig(resource, "referenceRange", "text")]
    if fact.value[0] == "quantity":
        return _quantity_in(fact, dig(resource, "referenceRange", "low") + dig(resource, "referenceRange", "high"), [], texts, parts)
    return _quantity_in(fact, [], [r for r in ranges if r], texts, parts)


def _earlier_twins(fact, record):
    """How many identical facts come before this one, so repeats are counted."""
    same = [f for f in record.facts if f.field == fact.field and f.value == fact.value]
    return next(i for i, f in enumerate(same) if f is fact)


def _concept_at(*paths):
    def judge(fact, record, resource, bundle, parts, _):
        concepts = [c for path in paths for c in dig(resource, *path)]
        wanted = {c for c, _ in fact.value}
        matching = [c for c in concepts if wanted & set(concept_codes(c))]
        if len(matching) > _earlier_twins(fact, record):
            return "kept", show_concept(matching[0]), ""
        if matching:
            return "lost", "absent", "The source states this more than once and the output has fewer."
        other = _elsewhere(lambda x: str(x) in wanted, parts)
        if other:
            return "moved", other, ""
        if concepts:
            same = any(_same_words(fact.shown, w) for c in concepts for w in concept_words(c))
            return ("moved" if same else "changed"), show_concept(concepts[0]), \
                "The words survive but the code does not." if same else ""
        return "lost", "absent", ""
    return judge


def _severity(fact, record, resource, bundle, parts, _):
    found = dig(resource, "reaction", "severity")
    if sum(f in fact.value for f in found) > _earlier_twins(fact, record):
        return "kept", ", ".join(found), ""
    if found:
        return "changed", ", ".join(found), ""
    return _absent(lambda x: str(x).lower() in fact.value or _same_words(x, fact.shown), parts)


def _criticality(fact, record, resource, bundle, parts, _):
    found = resource.get("criticality")
    if found == fact.value:
        return "kept", found, ""
    return ("changed", found, "") if found else ("lost", "absent", "")


def _frequency(fact, record, resource, bundle, parts, _):
    (low, high), unit = fact.value
    repeats = dig(_dosage(resource), "timing", "repeat")
    if unit not in UNIT_HOURS:
        return "unclear", "not compared", f"Unknown time unit {unit}."
    want = [float(low) * UNIT_HOURS[unit], float(high) * UNIT_HOURS[unit] if high else None]
    shown = None
    for r in repeats:
        if r.get("period") and r.get("periodUnit") in UNIT_HOURS:
            hours = UNIT_HOURS[r["periodUnit"]]
            times = float(r.get("frequency") or 1)
            got = [float(r["period"]) * hours / times, float(r["periodMax"]) * hours / times if r.get("periodMax") else None]
            shown = f"{r.get('frequency', 1)} per {r['period']}" + (f" to {r['periodMax']}" if r.get("periodMax") else "") + f" {r['periodUnit']}"
            if all((a is None and b is None) or (a is not None and b is not None and abs(a - b) <= 0.02 * a) for a, b in zip(want, got)):
                return "kept", shown, ""
    if shown:
        return "changed", shown, ""
    texts = dig(_dosage(resource), "text") + dig(_dosage(resource), "timing", "code", "text")
    if texts:
        return "unclear", str(texts[0]), "Only free text is left; it is not interpreted."
    return "lost", "absent", ""


def _event(fact, record, resource, bundle, parts, _):
    when = dig(_dosage(resource), "timing", "repeat", "when")
    if fact.value in when:
        return "kept", fact.value, ""
    return ("changed", when[0], "") if when else _absent(lambda x: str(x) == fact.value, parts)


def _as_needed(fact, record, resource, bundle, parts, _):
    dosage = _dosage(resource)
    if True in dig(dosage, "asNeededBoolean") or dig(dosage, "asNeededCodeableConcept"):
        return "kept", "as needed", ""
    return _absent(lambda x: isinstance(x, str) and re.search(r"\b(as needed|prn)\b", x, re.I), parts,
                   "Without this the dose reads as regular, not only when needed.")


_FIELDS = {
    "negated": _negated, "code": _code, "name": _name, "status": _status, "start": _date_at(_starts),
    "onset": _date_at(_starts), "time": _date_at(_starts), "end": _end, "dose": _dose, "value": _value,
    "reference range": _range, "frequency": _frequency, "timing event": _event, "as needed": _as_needed,
    "route": _concept_at(("dosageInstruction", "route"), ("dosage", "route")),
    "reaction": _concept_at(("reaction", "manifestation")), "interpretation": _concept_at(("interpretation",)),
    "severity": _severity, "criticality": _criticality}


def tally(results):
    counts = dict.fromkeys(OUTCOMES, 0)
    for result in results:
        for fact in result.facts:
            counts[fact.outcome] += 1
    return counts
