"""Read the clinical facts a C-CDA document states.

Only facts that are actually present are returned. A null flavour is not a
fact, so a converter is never blamed for losing something that was never there.
"""
from dataclasses import dataclass, field

from .dates import parse_hl7

T = "2.16.840.1.113883.10.20.22.4."
MEDICATION, ALLERGY, PROBLEM, RESULT = T + "16", T + "7", T + "4", T + "2"
ALLERGY_CONCERN, PROBLEM_CONCERN, RESULT_PANEL = T + "30", T + "3", T + "1"
ADMISSION_MED, DISCHARGE_MED = T + "36", T + "35"
REACTION, SEVERITY, CRITICALITY = T + "9", T + "8", T + "145"
PROBLEM_STATUS, ALLERGY_STATUS, PRECONDITION = T + "6", T + "28", T + "25"

CLINICAL_STATUS = {"55561003": "active", "73425007": "inactive", "413322009": "resolved",
                   "246455001": "recurrence", "263855007": "relapse", "277022003": "remission"}
SEVERITIES = {"255604002": ("mild",), "371923003": ("mild", "moderate"), "6736007": ("moderate",),
              "371924009": ("moderate", "severe"), "24484000": ("severe",), "399166001": ("severe",)}
CRITICALITIES = {"CRITL": "low", "CRITH": "high", "CRITU": "unable-to-assess"}


@dataclass
class Fact:
    field: str
    value: object
    shown: str
    line: int


@dataclass
class Record:
    kind: str
    label: str
    line: int
    end: int
    codes: list
    ids: list
    negated: bool = False
    # True for "no known allergies" and similar, where nothing specific is named.
    none_known: bool = False
    facts: list = field(default_factory=list)

    def add(self, name, value, shown, node):
        self.facts.append(Fact(name, value, str(shown), node.line))

    def fact(self, name):
        return next((f for f in self.facts if f.field == name), None)


def _real(node):
    return node is not None and not node.get("nullFlavor")


def codes_of(node):
    """The code and its translations, as (code, codeSystem)."""
    if node is None:
        return []
    found = [(n.get("code"), n.get("codeSystem")) for n in [node, *node.all("translation")]]
    return [c for c in found if c[0]]


def _label(node, *fallbacks):
    if node is not None:
        for n in [node, *node.all("translation")]:
            if n.get("displayName"):
                return n.get("displayName")
        original = node.first("originalText")
        if original is not None and original.text:
            return original.text
    for item in fallbacks:
        if item is not None and item.text:
            return item.text
    found = codes_of(node)
    return found[0][0] if found else "(unnamed)"


def _ids(*nodes):
    return [(i.get("root"), i.get("extension")) for n in nodes if n is not None
            for i in n.all("id") if _real(i) and i.get("root")]


def _record(kind, node, main, label, extra_id=None):
    return Record(kind, label, node.line, node.end, codes_of(main), _ids(node, extra_id),
                  negated=node.get("negationInd") == "true")


def _child_observations(node, template):
    return [o for o in node.all("entryRelationship", "observation") if o.has_template(template)]


def _date(record, name, node):
    if _real(node) and parse_hl7(node.get("value")):
        record.add(name, node.get("value"), node.get("value"), node)


def _concern(node, template):
    parent = node.parent.parent if node.parent is not None else None
    return parent if parent is not None and parent.tag == "act" and parent.has_template(template) else None


def _clinical_status(record, node, concern, status_template):
    """Prefer an explicit status, then an end date, then the concern's status."""
    for observation in _child_observations(node, status_template):
        value = observation.first("value")
        status = CLINICAL_STATUS.get(value.get("code")) if value is not None else None
        if status:
            record.add("status", (status, "stated"), status, value)
            return
    high = node.first("effectiveTime", "high")
    if high is not None and (_real(high) or high.get("nullFlavor") == "UNK"):
        # C-CDA: a high of UNK means "resolved, date unknown".
        record.add("status", ("resolved", "ended"), "ended", high)
        return
    code = concern.first("statusCode") if concern is not None else None
    if _real(code) and code.get("code") in ("active", "completed"):
        status = "active" if code.get("code") == "active" else "inactive"
        record.add("status", (status, "concern"), f"concern {code.get('code')}", code)


def _medication(node):
    material = node.first("consumable", "manufacturedProduct", "manufacturedMaterial")
    code = material.first("code") if material is not None else None
    name = material.first("name") if material is not None else None
    record = _record("medication", node, code, _label(code, name))
    # A negated record naming only "drug or medication" means "no known medications".
    named = [c for c in record.codes if c[0] not in ("410942007", "105590001")]
    record.none_known = record.negated and not named
    if record.negated:
        record.add("negated", True, "not taken / none known", node)
    if record.none_known:
        return record
    if named:
        record.add("code", named, f"{record.label} ({named[0][0]})", code)
    elif name is not None and name.text:
        record.add("name", name.text, name.text, name)
    status = node.first("statusCode")
    ended = None
    # On a refused drug this time is when it was refused, not a start date.
    for time in [] if record.negated else node.all("effectiveTime"):
        kind = time.get("type")
        if kind == "PIVL_TS":
            _period(record, time)
        elif kind == "EIVL_TS":
            event = time.first("event")
            if _real(event) and event.get("code"):
                record.add("timing event", event.get("code"), event.get("code"), event)
        elif kind == "TS" or time.get("value"):
            _date(record, "start", time)
        else:
            _date(record, "start", time.first("low"))
            ended = time.first("high") or ended
            _date(record, "end", time.first("high"))
    if _real(status) and status.get("code") and not record.negated:
        record.add("status", (status.get("code"), ended.get("value") if _real(ended) else None), status.get("code"), status)
    dose = node.first("doseQuantity")
    if _real(dose):
        _quantity(record, "dose", dose)
    route = node.first("routeCode")
    if _real(route) and codes_of(route):
        record.add("route", codes_of(route), _label(route), route)
    for condition in node.all("precondition"):
        record.add("as needed", True, "only when needed", condition)
        break
    return record


def _period(record, time):
    period = time.first("period")
    if not _real(period):
        return
    if period.get("value"):
        record.add("frequency", ((period.get("value"), None), period.get("unit")),
                   f"every {period.get('value')} {period.get('unit')}", period)
        return
    low, high = period.first("low"), period.first("high")
    if _real(low) and _real(high):
        record.add("frequency", ((low.get("value"), high.get("value")), low.get("unit")),
                   f"every {low.get('value')} to {high.get('value')} {low.get('unit')}", period)


def _quantity(record, name, node):
    if node.get("value"):
        unit = node.get("unit")
        record.add(name, ("quantity", node.get("value"), unit), " ".join(x for x in (node.get("value"), unit) if x), node)
        return
    low, high = node.first("low"), node.first("high")
    low, high = (low if _real(low) else None), (high if _real(high) else None)
    if low is None and high is None:
        return
    unit = next((n.get("unit") for n in (low, high) if n is not None and n.get("unit")), None)
    bounds = tuple((n.get("value"), n.get("inclusive") != "false") if n is not None else None for n in (low, high))
    words = [f"{'at least' if inc else 'more than'} {v}" for v, inc in [bounds[0]] if v] if bounds[0] else []
    words += [f"{'at most' if inc else 'less than'} {v}" for v, inc in [bounds[1]] if v] if bounds[1] else []
    record.add(name, ("range", bounds, unit), " and ".join(words) + (f" {unit}" if unit else ""), node)


def _allergy(node, concern):
    entity = node.first("participant", "participantRole", "playingEntity")
    code = entity.first("code") if entity is not None else None
    name = entity.first("name") if entity is not None else None
    record = _record("allergy", node, code, _label(code, name))
    named = [c for c in record.codes if c[0] not in ("410942007", "105590001")]
    record.none_known = record.negated and not named
    if record.none_known:
        value = node.first("value")
        record.label = "No known: " + _label(value)
    if record.negated:
        record.add("negated", True, "patient does NOT have this", node)
    if record.none_known:
        return record
    if named:
        record.add("code", named, f"{record.label} ({named[0][0]})", code)
    elif name is not None and name.text:
        record.add("name", name.text, name.text, name)
    if not record.negated:
        _clinical_status(record, node, concern, ALLERGY_STATUS)
    time = node.first("effectiveTime")
    if time is not None:
        _date(record, "onset", time.first("low") or time)
        _date(record, "end", time.first("high"))
    severities = []
    for reaction in _child_observations(node, REACTION):
        value = reaction.first("value")
        if _real(value) and codes_of(value):
            record.add("reaction", codes_of(value), _label(value), value)
        severities += _child_observations(reaction, SEVERITY)
    # FHIR only has severity on a reaction. A severity on the allergy itself is
    # checked only when no reaction states one, since both cannot be stored.
    for severity in severities or _child_observations(node, SEVERITY):
        value = severity.first("value")
        if value is not None and value.get("code") in SEVERITIES:
            record.add("severity", SEVERITIES[value.get("code")], _label(value), value)
    for criticality in _child_observations(node, CRITICALITY):
        value = criticality.first("value")
        if value is not None and value.get("code") in CRITICALITIES:
            word = CRITICALITIES[value.get("code")]
            record.add("criticality", word, word, value)
    return record


def _problem(node, concern):
    value = node.first("value")
    record = _record("problem", node, value, _label(value))
    named = [c for c in record.codes if c[0] not in ("55607006", "64572001")]
    record.none_known = record.negated and not named
    if record.none_known:
        record.label = "No known problems"
    if record.negated:
        record.add("negated", True, "patient does NOT have this", node)
    if record.none_known:
        return record
    if named:
        record.add("code", named, f"{record.label} ({named[0][0]})", value)
    if not record.negated:
        _clinical_status(record, node, concern, PROBLEM_STATUS)
    time = node.first("effectiveTime")
    if time is not None:
        _date(record, "onset", time.first("low") or time)
        _date(record, "end", time.first("high"))
    return record


def _result(node):
    code = node.first("code")
    record = _record("result", node, code, _label(code))
    if record.codes:
        record.add("code", record.codes, f"{record.label} ({record.codes[0][0]})", code)
    status = node.first("statusCode")
    if _real(status) and status.get("code"):
        record.add("status", (status.get("code"), None), status.get("code"), status)
    time = node.first("effectiveTime")
    if time is not None:
        _date(record, "time", time if time.get("value") else time.first("low"))
    for value in node.all("value"):
        kind = value.get("type")
        if not _real(value):
            continue
        if kind in ("PQ", "INT", "REAL", "IVL_PQ"):
            _quantity(record, "value", value)
        elif kind in ("CD", "CO", "CE") and codes_of(value):
            record.add("value", ("code", codes_of(value), None), _label(value), value)
        elif kind == "ST" and value.text:
            record.add("value", ("text", value.text, None), value.text, value)
    for item in node.all("interpretationCode"):
        if _real(item) and item.get("code"):
            record.add("interpretation", codes_of(item), item.get("displayName") or item.get("code"), item)
    # HL7's guide: when there are several ranges, only the normal one is mapped.
    ranges = node.all("referenceRange", "observationRange")
    normal = [r for r in ranges if any(i.get("code") == "N" for i in r.all("interpretationCode"))]
    for item in [v for r in (normal or ranges) for v in r.all("value")]:
        if _real(item):
            _quantity(record, "reference range", item)
    return record


def _in_scope_medication(node):
    """Medication lists, not drugs mentioned inside a procedure or another drug."""
    if node.parent is None or node.parent.tag == "entry":
        return True
    owner = node.parent.parent
    return owner is not None and (owner.has_template(ADMISSION_MED) or owner.has_template(DISCHARGE_MED))


def read(root):
    records = []
    for node in root.walk():
        if node.tag == "substanceAdministration" and node.has_template(MEDICATION) and _in_scope_medication(node):
            records.append(_medication(node))
        elif node.tag == "observation":
            if node.has_template(ALLERGY) and (concern := _concern(node, ALLERGY_CONCERN)):
                records.append(_allergy(node, concern))
            elif node.has_template(PROBLEM) and (concern := _concern(node, PROBLEM_CONCERN)):
                records.append(_problem(node, concern))
            elif node.has_template(RESULT) and any(a.has_template(RESULT_PANEL) for a in node.ancestors()):
                records.append(_result(node))
    # Templates with placeholders ("...") state nothing, so there is nothing to lose.
    return [r for r in records if r.facts]


def document_date(root):
    node = root.first("effectiveTime")
    return node.get("value") if node is not None else None
