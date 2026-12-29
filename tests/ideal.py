"""A stand-in converter that puts every source fact in its proper FHIR place.

The mutation tests start from this output, so any complaint about it is a false
alarm, and any planted error that goes unnoticed is a miss.
"""
from lossbench.dates import parse_hl7

STATUS = {"active": "active", "completed": "completed", "aborted": "stopped", "suspended": "on-hold", "held": "on-hold",
          "cancelled": "cancelled", "nullified": "entered-in-error", "new": "draft"}


def date(text):
    digits, offset = parse_hl7(text)
    out = "-".join(p for p in (digits[:4], digits[4:6], digits[6:8]) if p)
    if len(digits) >= 12 and offset:
        out += f"T{digits[8:10]}:{digits[10:12]}:{digits[12:14] or '00'}{offset[:3]}:{offset[3:]}"
    return out


def concept(codes, text=None):
    out = {"coding": [{"system": f"urn:oid:{s}", "code": c} for c, s in codes]}
    if text:
        out["text"] = text
    return out


def _measure(value, unit):
    return {"value": float(value), **({"unit": unit} if unit else {})}


def _put_quantity(owner, fact, plain, ranged):
    kind, value, unit = fact.value
    if kind == "quantity":
        owner[plain] = _measure(value, unit)
        return
    low, high = value
    if ranged != "range" and (low is None or high is None):
        number, inclusive = low or high
        sign = (">" if low else "<") + ("=" if inclusive else "")
        owner[plain] = {**_measure(number, unit), "comparator": sign}
        return
    owner[ranged] = {k: _measure(v[0], unit) for k, v in (("low", low), ("high", high)) if v}


def resource(record, number):
    kinds = {"medication": "MedicationRequest", "allergy": "AllergyIntolerance", "problem": "Condition", "result": "Observation"}
    out = {"resourceType": kinds[record.kind], "id": f"r{number}",
           "identifier": [{"system": f"urn:oid:{r}", "value": e or r} for r, e in record.ids]}
    main = "medicationCodeableConcept" if record.kind == "medication" else "code"
    dose = {}
    for f in record.facts:
        if f.field == "code":
            out[main] = concept(f.value, record.label)
        elif f.field == "name":
            out[main] = {"text": f.value}
        elif f.field == "negated":
            if record.kind == "medication":
                out["doNotPerform"] = True
            else:
                out["verificationStatus"] = concept([("refuted", "x")])
        elif f.field == "status" and record.kind in ("allergy", "problem"):
            out["clinicalStatus"] = concept([(f.value[0], "x")])
        elif f.field == "status":
            out["status"] = STATUS[f.value[0]] if record.kind == "medication" else {"completed": "final", "active": "preliminary"}[f.value[0]]
        elif f.field in ("start", "end") and record.kind == "medication":
            dose.setdefault("timing", {}).setdefault("repeat", {}).setdefault("boundsPeriod", {})[f.field] = date(f.value)
        elif f.field == "onset":
            out["onsetDateTime"] = date(f.value)
        elif f.field == "end":
            out["abatementDateTime" if record.kind == "problem" else "lastOccurrence"] = date(f.value)
        elif f.field == "time":
            out["effectiveDateTime"] = date(f.value)
        elif f.field == "dose":
            rate = {}
            _put_quantity(rate, f, "doseQuantity", "doseRange")
            dose["doseAndRate"] = [rate]
        elif f.field == "route":
            dose["route"] = concept(f.value)
        elif f.field == "frequency":
            (low, high), unit = f.value
            repeat = dose.setdefault("timing", {}).setdefault("repeat", {})
            repeat.update(frequency=1, period=float(low), periodUnit=unit, **({"periodMax": float(high)} if high else {}))
        elif f.field == "timing event":
            dose.setdefault("timing", {}).setdefault("repeat", {})["when"] = [f.value]
        elif f.field == "as needed":
            dose["asNeededBoolean"] = True
        elif f.field == "reaction":
            out.setdefault("reaction", []).append({"manifestation": [concept(f.value)]})
        elif f.field == "severity":
            out.setdefault("reaction", [{}])
            target = next((r for r in out["reaction"] if "severity" not in r), None)
            if target is None:
                out["reaction"].append(target := {})
            target["severity"] = f.value[0]
        elif f.field == "criticality":
            out["criticality"] = f.value
        elif f.field == "value" and f.value[0] == "code":
            out["valueCodeableConcept"] = concept(f.value[1])
        elif f.field == "value" and f.value[0] == "text":
            out["valueString"] = f.value[1]
        elif f.field == "value":
            _put_quantity(out, f, "valueQuantity", "valueRange")
        elif f.field == "interpretation":
            out.setdefault("interpretation", []).append(concept(f.value))
        elif f.field == "reference range":
            holder = {}
            _put_quantity(holder, f, "low", "range")
            out.setdefault("referenceRange", []).append(holder.get("range", holder))
    if dose:
        out["dosageInstruction"] = [dose]
    return out


def convert(records):
    return {"resourceType": "Bundle", "type": "document",
            "entry": [{"resource": resource(r, i)} for i, r in enumerate(records)]}
