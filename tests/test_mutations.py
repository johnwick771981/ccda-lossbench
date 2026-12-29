"""Plant one error at a time in perfect output and see whether it is noticed."""
import copy
import json
import unittest
from pathlib import Path

from lossbench.compare import check
from lossbench.source import document_date, read
from lossbench.target import Bundle
from lossbench.xmltree import parse

from . import ideal

CORPUS = Path(__file__).parent.parent / "corpus"


def documents():
    for document in json.loads((CORPUS / "manifest.json").read_text())["documents"]:
        root = parse((CORPUS / document["file"]).read_bytes())
        yield document["file"], read(root), document_date(root)


def outcomes(records, bundle, when):
    return {(i, j): f.outcome for i, r in enumerate(check(records, Bundle(bundle), when)) for j, f in enumerate(r.facts)}


def without(record, index):
    clone = copy.copy(record)
    clone.facts = [f for k, f in enumerate(record.facts) if k != index]
    return clone


def altered(record, index):
    """The same record with one fact replaced by a plausible wrong value."""
    clone, fact = copy.copy(record), copy.copy(record.facts[index])
    v = fact.value
    if fact.field in ("start", "end", "onset", "time"):
        fact.value = str(int(v[:4]) - 1) + v[4:]
    elif fact.field == "status" and record.kind in ("allergy", "problem"):
        fact.value = ("active" if v[0] != "active" else "resolved", v[1])
    elif fact.field == "status":
        fact.value = ("suspended" if record.kind == "medication" else ("active" if v[0] == "completed" else "completed"), None)
    elif fact.field in ("dose", "value", "reference range") and v[0] == "quantity":
        fact.value = ("quantity", str(float(v[1]) * 10 + 1), v[2])
    elif fact.field in ("dose", "value", "reference range") and v[0] == "range":
        fact.value = ("range", tuple((str(float(b[0]) * 10 + 1), b[1]) if b else None for b in v[1]), v[2])
    elif fact.field == "value" and v[0] == "code":
        fact.value = ("code", [("99999", "x")], None)
    elif fact.field == "value":
        fact.value = ("text", "something else", None)
    elif fact.field in ("code", "route", "reaction", "interpretation"):
        fact.value = [("99999", "x")]
    elif fact.field == "name":
        fact.value = "something else"
    elif fact.field == "frequency":
        fact.value = ((str(float(v[0][0]) * 3), v[0][1] and str(float(v[0][1]) * 3)), v[1])
    elif fact.field == "severity":
        fact.value = ("mild",) if "mild" not in v else ("severe",)
    elif fact.field == "criticality":
        fact.value = "low" if v != "low" else "high"
    elif fact.field == "timing event":
        fact.value = "ZZ"
    else:
        return None
    clone.facts = [fact if k == index else f for k, f in enumerate(record.facts)]
    if fact.field in ("code", "name"):
        clone.label = "Something else"
    return clone


def measure():
    score = {"facts": 0, "false_alarms": [], "removed": [0, 0], "altered": [0, 0], "missed": [], "collateral": []}
    for name, records, when in documents():
        perfect = ideal.convert(records)
        base = outcomes(records, perfect, when)
        score["facts"] += len(base)
        score["false_alarms"] += [(name, records[i].kind, records[i].facts[j].field, o)
                                  for (i, j), o in base.items() if o not in ("kept", "shortened")]
        for i, record in enumerate(records):
            if record.none_known:
                continue
            for j, fact in enumerate(record.facts):
                for kind, change in (("removed", without), ("altered", altered)):
                    clone = change(record, j)
                    if clone is None:
                        continue
                    bundle = {**perfect, "entry": list(perfect["entry"])}
                    bundle["entry"][i] = {"resource": ideal.resource(clone, i)}
                    got = outcomes(records, bundle, when)
                    score[kind][1] += 1
                    # When the source states the same thing twice, either copy may be flagged.
                    twins = {(i, k) for k, f in enumerate(record.facts) if (f.field, f.value) == (fact.field, fact.value)}
                    if any(got.get(t) in ("lost", "changed", "moved") for t in twins):
                        score[kind][0] += 1
                    else:
                        score["missed"].append((name, kind, record.kind, fact.field, fact.shown, got.get((i, j))))
                    score["collateral"] += [(name, kind, fact.field, records[a].facts[b].field) for (a, b), o in got.items()
                                            if (a, b) not in twins and o not in ("kept", "shortened") and (a, b) in base and base[a, b] in ("kept", "shortened")]
    return score


class Mutations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.score = measure()

    def test_perfect_output_raises_no_alarms(self):
        self.assertEqual(self.score["false_alarms"], [])

    def test_every_removed_fact_is_noticed(self):
        self.assertEqual([m for m in self.score["missed"] if m[1] == "removed"], [])

    def test_every_altered_fact_is_noticed(self):
        # A concern marked "completed" does not say whether the condition itself is
        # over, so an active status there is reported as unclear by design.
        missed = [m for m in self.score["missed"] if m[1] == "altered" and m[4] != "concern completed"]
        self.assertEqual(missed, [])

    def test_an_error_is_not_blamed_on_other_facts(self):
        self.assertEqual(self.score["collateral"], [])


if __name__ == "__main__":
    result = measure()
    print(json.dumps({k: v if not isinstance(v, list) or len(v) == 2 and isinstance(v[0], int) else len(v) for k, v in result.items()}))
