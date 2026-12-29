import argparse
import json
import sys
from html import escape
from pathlib import Path

from . import __version__, corpus, report
from .run import check_texts, result_data, run, summarise
from .xmltree import XmlError

RANK = {"low": 1, "medium": 2, "high": 3, "never": 9}


def _read(path):
    return sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()


def command_check(args):
    xml, bundle = _read(args.source), json.loads(_read(args.bundle))
    records = result_data(check_texts(xml, bundle))
    summary = summarise({"documents": [{"records": records, "error": None}]})
    if args.html:
        intro = f"<p>{summary['in_place']} of {summary['judged']} facts are in place.</p>"
        document = {"file": Path(args.source).name, "xml": xml.decode("utf-8", "replace"), "bundle": bundle, "records": records}
        Path(args.html).write_text(report.build("What this conversion lost", intro, [document], private=True), encoding="utf-8")
    if args.json:
        print(json.dumps({"summary": {k: summary[k] for k in ("totals", "levels", "judged", "in_place")}, "records": records}, indent=1))
    else:
        if not records:
            print("No medications, allergies, problems or results with coded entries were found in the source.")
        for r in records:
            for f in r["facts"]:
                if f["level"] or f["outcome"] in ("caution", "unclear"):
                    print(f"{(f['level'] or '-').upper():7}{f['outcome']:9}line {f['line']}: {r['label']} · {f['field']}: "
                          f"{f['expected']} -> {f['found'][:90]}")
                    if f["note"]:
                        print(f"{'':16}{f['note']}")
        print(f"{summary['in_place']} of {summary['judged']} facts in place; "
              + ", ".join(f"{n} {level}" for level, n in summary["levels"].items()))
    worst = max((RANK[level] for level, n in summary["levels"].items() if n), default=0)
    return 1 if worst >= RANK[args.fail_on] else 0


def command_run(args):
    converters = json.loads(Path(args.converters).read_text())
    if args.converter not in converters:
        raise ValueError(f"unknown converter {args.converter!r}; {args.converters} has: {', '.join(converters)}")
    data, seconds = run(args.converter, converters, args.corpus, args.out)
    s = summarise(data)
    print(f"{s['documents']} documents in {seconds:.1f}s, {len(s['failed'])} refused by the converter")
    print(f"{s['in_place']} of {s['judged']} facts in place; " + ", ".join(f"{n} {level}" for level, n in s["levels"].items()))
    return 0


def command_report(args):
    out, key = Path(args.out), args.converter
    data = json.loads((out / f"{key}.json").read_text())
    s, c = summarise(data), data["converter"]
    documents = [{"file": d["file"], "records": d["records"], "xml": (Path(args.corpus) / d["file"]).read_text(encoding="utf-8"),
                  "bundle": json.loads((out / key / f"{d['file'][:-4]}.json").read_text())} for d in data["documents"] if not d["error"]]
    wrong = s["judged"] - s["in_place"]
    records = sum(len(d["records"]) for d in documents)
    intro = (f"<p><a href=\"{escape(c['url'])}\">{escape(c['name'])}</a> {escape(c['version'])} converted {len(documents)} of HL7’s public example "
             f"documents. They state {s['judged']} checkable facts across {records} medications, allergies, problems and lab results. "
             f"{s['in_place']} arrived in place and {wrong} did not.</p>")
    refused = "".join(f"<li>{escape(d['file'])}: {escape(d['error'])}</li>" for d in s["failed"])
    extra = (f"<h2>Refused documents</h2><p>The converter stopped with an error on these. A clear refusal is safer than silent loss, so they are not counted above.</p><ul>{refused}</ul>" if refused else "")
    extra += ("<h2>Limits</h2><p>These are teaching examples, not real patient records, so the percentage does not predict how a converter performs in production. "
              "A record that is missing altogether counts as one lost fact. Only coded entries for four record types are read. Narrative text, procedures, immunisations and vital signs are not checked.</p>"
              f"<p class=\"soft\">Records: HL7 C-CDA-Examples, commit {data['corpus']['commit'][:10]}, CC0. ccda-lossbench {data['tool']}.</p>")
    Path(args.html).parent.mkdir(parents=True, exist_ok=True)
    Path(args.html).write_text(report.build(f"{wrong} of {s['judged']} clinical facts went missing or moved", intro, documents, extra=extra), encoding="utf-8")
    print(f"wrote {args.html}")
    return 0


def command_corpus(args):
    data = corpus.build(args.examples, args.corpus, args.commit)
    print(f"{len(data['documents'])} documents, {len(data['skipped'])} skipped")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="lossbench", description=__doc__ or "Find what a C-CDA to FHIR conversion lost.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("check", help="compare one C-CDA document with the FHIR Bundle made from it")
    p.add_argument("source", help="C-CDA XML file, or - for stdin")
    p.add_argument("bundle", help="FHIR R4 Bundle JSON file")
    p.add_argument("--json", action="store_true", help="print every fact as JSON")
    p.add_argument("--html", metavar="FILE", help="also write an HTML report (it will contain record content)")
    p.add_argument("--fail-on", choices=list(RANK), default="high", help="lowest severity that gives exit code 1 (default: high)")
    p.set_defaults(run=command_check)
    for name, function, text in (("run", command_run, "run a converter over the corpus"), ("report", command_report, "write the HTML report for a run")):
        p = commands.add_parser(name, help=text)
        p.add_argument("converter", help="a key in converters.json")
        p.add_argument("--corpus", default="corpus")
        p.add_argument("--out", default="results")
        p.set_defaults(run=function)
        p.add_argument("--converters", default="converters.json") if name == "run" else p.add_argument("--html", default="docs/index.html")
    p = commands.add_parser("corpus", help="rebuild the corpus from a checkout of HL7/C-CDA-Examples")
    p.add_argument("examples")
    p.add_argument("--commit", required=True)
    p.add_argument("--corpus", default="corpus")
    p.set_defaults(run=command_corpus)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, XmlError) as error:
        print(f"lossbench: {error}", file=sys.stderr)
        return 2
