"""Read the matching facts out of a FHIR R4 Bundle."""
import json

TYPES = {"medication": ("MedicationRequest", "MedicationStatement", "MedicationAdministration"),
         "allergy": ("AllergyIntolerance",), "problem": ("Condition",), "result": ("Observation",)}


class Bundle:
    def __init__(self, data):
        if not isinstance(data, dict) or data.get("resourceType") != "Bundle":
            raise ValueError("expected a FHIR Bundle (JSON object with resourceType \"Bundle\")")
        self.index, self.resources = {}, []
        for entry in data.get("entry") or []:
            resource = entry.get("resource")
            if not isinstance(resource, dict):
                continue
            self.resources.append(resource)
            if entry.get("fullUrl"):
                self.index[entry["fullUrl"]] = resource
            if resource.get("id"):
                self.index[f"{resource.get('resourceType')}/{resource['id']}"] = resource
                self.index[f"urn:uuid:{resource['id']}"] = resource

    def of_kind(self, kind):
        return [r for r in self.resources if r.get("resourceType") in TYPES[kind]]

    def resolve(self, owner, reference):
        target = (reference or {}).get("reference", "")
        if target.startswith("#"):
            return next((c for c in owner.get("contained", []) if c.get("id") == target[1:]), None)
        return self.index.get(target) or self.index.get("/".join(target.split("/")[-2:]))

    def main_code(self, kind, resource):
        """The CodeableConcept that says what this record is about."""
        if kind != "medication":
            return resource.get("code")
        if "medicationCodeableConcept" in resource:
            return resource["medicationCodeableConcept"]
        drug = self.resolve(resource, resource.get("medicationReference"))
        return drug.get("code") if drug else None

    def linked(self, kind, resource):
        """The resource plus a referenced Medication, without its narrative."""
        parts = [resource]
        if kind == "medication":
            drug = self.resolve(resource, resource.get("medicationReference"))
            parts += [drug] if drug else []
        return [{k: v for k, v in p.items() if k not in ("text", "meta")} for p in parts]


def concept_codes(concept):
    return [c.get("code") for c in (concept or {}).get("coding", []) if c.get("code")]


def concept_words(concept):
    concept = concept or {}
    return [w for w in [concept.get("text"), *[c.get("display") for c in concept.get("coding", [])]] if w]


def show_concept(concept):
    words = concept_words(concept) + concept_codes(concept)
    return words[0] if words else "(empty)"


def leaves(value):
    """Every scalar in a JSON value."""
    if isinstance(value, dict):
        for item in value.values():
            yield from leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item)
    elif value is not None:
        yield value


def dig(value, *path):
    """All values at a path, walking through lists."""
    found = [value]
    for name in path:
        step = []
        for item in found:
            for one in item if isinstance(item, list) else [item]:
                if isinstance(one, dict) and one.get(name) is not None:
                    step.append(one[name])
        found = step
    return [x for item in found for x in (item if isinstance(item, list) else [item])]


def load(text):
    return Bundle(json.loads(text))
