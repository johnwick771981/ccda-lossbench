"""Run a converter over the corpus and collect judgements."""
import hashlib
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__
from .compare import check, tally
from .source import document_date, read
from .target import Bundle
from .xmltree import parse


def check_texts(xml, bundle):
    root = parse(xml)
    return check(read(root), Bundle(bundle), document_date(root))


def convert(command, xml, cwd, timeout=60):
    """Return (bundle, error). Exactly one is None."""
    try:
        done = subprocess.run(command, input=xml, capture_output=True, cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"no answer within {timeout} seconds"
    except OSError as error:
        return None, f"could not start: {error}"
    if done.returncode:
        lines = done.stderr.decode(errors="replace").strip().splitlines()
        lines = [x.strip() for x in lines if "For further information" not in x]
        return None, lines[-1][:400] if lines else f"exit code {done.returncode}"
    try:
        bundle = json.loads(done.stdout)
        Bundle(bundle)
        return bundle, None
    except ValueError as error:
        return None, f"output is not a FHIR Bundle: {error}"


def result_data(results):
    return [{"kind": r.record.kind, "label": r.record.label, "line": r.record.line, "end": r.record.end,
             "resource": f"{r.resource['resourceType']}/{r.resource.get('id', '')}" if r.resource else None,
             "facts": [vars(f) for f in r.facts]} for r in results]


def run(key, converters, corpus, out, workers=4):
    corpus, out = Path(corpus), Path(out)
    spec = converters[key]
    manifest = json.loads((corpus / "manifest.json").read_text())
    folder = out / key
    folder.mkdir(parents=True, exist_ok=True)

    def one(document):
        xml = (corpus / document["file"]).read_bytes()
        if hashlib.sha256(xml).hexdigest() != document["sha256"]:
            raise SystemExit(f"{document['file']} does not match the manifest; rebuild the corpus")
        bundle, error = convert(spec["command"], xml, ".")
        row = {"file": document["file"], "origin": document["origin"], "records_in": document["records"], "error": error}
        if bundle is not None:
            (folder / f"{document['file'][:-4]}.json").write_text(json.dumps(bundle, indent=1) + "\n")
            results = check_texts(xml, bundle)
            row["counts"], row["records"] = tally(results), result_data(results)
        return row

    started = time.monotonic()
    with ThreadPoolExecutor(workers) as pool:
        documents = list(pool.map(one, manifest["documents"]))
    data = {"tool": __version__, "converter": {"key": key, **{k: spec[k] for k in ("name", "version", "url")}},
            "corpus": {k: manifest[k] for k in ("source", "commit", "license")}, "documents": documents}
    (out / f"{key}.json").write_text(json.dumps(data, indent=1) + "\n")
    return data, time.monotonic() - started


def summarise(data):
    """Totals by kind and field. Unclear facts are left out of the score."""
    table, levels = {}, {"high": 0, "medium": 0, "low": 0}
    for document in data["documents"]:
        for record in document.get("records", []):
            for fact in record["facts"]:
                row = table.setdefault(record["kind"], {}).setdefault(fact["field"], {})
                row[fact["outcome"]] = row.get(fact["outcome"], 0) + 1
                if fact["level"]:
                    levels[fact["level"]] += 1
    totals = {}
    for fields in table.values():
        for row in fields.values():
            for name, count in row.items():
                totals[name] = totals.get(name, 0) + count
    judged = sum(v for k, v in totals.items() if k != "unclear")
    in_place = totals.get("kept", 0) + totals.get("shortened", 0) + totals.get("caution", 0)
    return {"table": table, "totals": totals, "levels": levels, "judged": judged, "in_place": in_place,
            "failed": [d for d in data["documents"] if d["error"]], "documents": len(data["documents"])}
