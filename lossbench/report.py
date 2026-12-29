"""A single-file HTML report. It loads nothing from the network."""
import json
from html import escape as e

KEYS = {
    "negated": ("clinicalStatus", "verificationStatus", "status", "doNotPerform", "code", "extension"),
    "none known": ("clinicalStatus", "verificationStatus", "status", "code", "extension"),
    "status": ("clinicalStatus", "status"), "code": ("code", "medicationCodeableConcept", "medicationReference"),
    "name": ("code", "medicationCodeableConcept", "medicationReference"),
    "onset": ("onsetDateTime", "onsetPeriod", "onsetAge"), "end": ("onsetDateTime", "onsetPeriod", "abatementDateTime", "abatementPeriod", "clinicalStatus"),
    "severity": ("reaction",), "reaction": ("reaction",), "criticality": ("criticality",),
    "value": ("valueQuantity", "valueCodeableConcept", "valueString", "valueRange"), "reference range": ("referenceRange",),
    "interpretation": ("interpretation",), "time": ("effectiveDateTime", "effectivePeriod")}
DOSE = ("status", "effectivePeriod", "effectiveDateTime", "dosageInstruction", "dosage")
WORDS = {"lost": "Lost", "changed": "Changed", "moved": "Misplaced", "caution": "Caution", "unclear": "Unclear"}
ORDER = {"high": 0, "medium": 1, "low": 2, "": 3}

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#14110f);--ink:light-dark(#1c1613,#f6efe9);--soft:light-dark(#5f544d,#bfb2a8);--line:light-dark(#e2d9d2,#3a322d);--ok:light-dark(#d9cfc7,#4a4039);--bad:light-dark(#d1123f,#ff5478);--warn:light-dark(#f2b705,#f2b705);--code:light-dark(#f8f3ef,#1f1a17)}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;overflow-x:clip}
main{max-width:1180px;margin:auto;padding:clamp(28px,5vw,64px) max(4vw,16px)}
h1{font-size:clamp(32px,5vw,50px);line-height:1.06;letter-spacing:-.025em;margin:0;max-width:20ch;text-wrap:balance}h2{font-size:28px;line-height:1.15;letter-spacing:-.015em;margin:64px 0 8px}h3{font-size:19px;line-height:1.3;margin:0}
p{margin:12px 0;max-width:68ch}a{color:inherit;text-underline-offset:3px}.soft,small{color:var(--soft);font-size:14px}
.warnbox{border:2px solid var(--bad);padding:10px 14px;max-width:none}
.map{display:flex;flex-wrap:wrap;gap:5px 9px;margin:30px 0 12px}.map span{display:flex;gap:2px}.map i{width:12px;height:22px;background:var(--ok);border-radius:2px}.map a{display:block;width:12px;height:22px;border-radius:2px;background:var(--bad)}.map a:hover,.map a:focus-visible{outline:3px solid var(--ink)}.map .caution{background:var(--warn)}.map .unclear{background:none;border:2px solid var(--soft)}
.key{display:flex;flex-wrap:wrap;gap:6px 22px;font-size:14px}.key b{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:7px;background:var(--ok)}
article{border-top:2px solid var(--line);padding:26px 0;scroll-margin-top:12px}.tag{display:inline-block;font-size:14px;font-weight:700;padding:1px 9px;border-radius:4px;background:var(--bad);color:light-dark(#fff,#14110f);margin-bottom:8px}.tag.caution{background:var(--warn);color:#1c1613}.tag.unclear{background:none;border:1px solid var(--soft);color:var(--ink);font-weight:500}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;margin-top:14px}.pair h4{margin:0 0 6px;font-size:14px}pre{margin:0;background:var(--code);padding:13px;overflow:auto;max-height:340px;font:13px/1.5 ui-monospace,Menlo,monospace;border-radius:6px}mark{background:var(--warn);color:#1c1613}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;margin-top:14px}th,td{text-align:left;padding:7px 14px 7px 0;border-bottom:1px solid var(--line)}td+td,th+th{text-align:right;font-variant-numeric:tabular-nums}.hit{color:var(--bad);font-weight:700}
@media(max-width:760px){.pair{grid-template-columns:minmax(0,1fr)}td,th{padding-right:8px;font-size:14px}}
"""


def _source(lines, line):
    first, last = max(line - 2, 0), min(line + 4, len(lines))
    chunk = [x.expandtabs(2) for x in lines[first:last]]
    pad = min((len(x) - len(x.lstrip()) for x in chunk if x.strip()), default=0)
    rows = [e(x[pad:]) for x in chunk]
    rows[line - 1 - first] = f"<mark>{rows[line - 1 - first]}</mark>"
    return "\n".join(rows)


def _output(bundle, reference, field):
    if not reference:
        return "Nothing in the Bundle matches this record."
    for entry in bundle.get("entry", []):
        r = entry.get("resource") or {}
        if f"{r.get('resourceType')}/{r.get('id', '')}" == reference:
            shown = {k: r[k] for k in KEYS.get(field, DOSE) if k in r}
            text = json.dumps(shown, indent=2, ensure_ascii=False) if shown else "(no such field in the resource)"
            return f"{r['resourceType']}\n{text[:2600]}" + ("\n…" if len(text) > 2600 else "")
    return ""


def build(title, intro, documents, private=False, extra=""):
    """documents: dicts with file, xml (text), bundle, records (from result_data)."""
    groups, cells, table = {}, [], {}
    for d in documents:
        for record in d["records"]:
            row = []
            for fact in record["facts"]:
                outcome = fact["outcome"]
                counts = table.setdefault((record["kind"], fact["field"]), {})
                counts[outcome] = counts.get(outcome, 0) + 1
                if outcome in ("kept", "shortened"):
                    row.append("<i></i>")
                    continue
                key = (record["kind"], fact["field"], outcome, fact["expected"], fact["note"], fact["found"][:40])
                group = groups.setdefault(key, {"n": len(groups), "fact": fact, "record": record, "doc": d, "files": []})
                group["files"].append(f"{d['file']}:{fact['line']}")
                name = f"{record['label']}: {fact['field']} {WORDS[outcome].lower()}"
                row.append(f'<a class="{outcome}" href="#f{group["n"]}" title="{e(name)}" aria-label="{e(name)}"></a>')
            cells.append(f"<span>{''.join(row)}</span>")

    def article(g):
        f, r, d = g["fact"], g["record"], g["doc"]
        what = "whole record" if f["field"] == "record" else f["field"]
        where = ", ".join(g["files"])
        level = f" · {f['level']} severity" if f["level"] else ""
        note = f"<p>{e(f['note'])}</p>" if f["note"] else ""
        return (f'<article id="f{g["n"]}"><span class="tag {f["outcome"]}">{WORDS[f["outcome"]]}{level}</span>'
                f"<h3>{e(r['label'])}: {e(what)}</h3>"
                f"<p>The source says <strong>{e(f['expected'])}</strong>. The output has <strong>{e(f['found'][:160])}</strong>.</p>{note}"
                f'<div class="pair"><div><h4>Source C-CDA</h4><pre>{_source(d["xml"].splitlines(), f["line"])}</pre></div>'
                f"<div><h4>FHIR output</h4><pre>{e(_output(d['bundle'], r['resource'], f['field']))}</pre></div></div>"
                f"<small>{e(where)}</small></article>")

    ranked = sorted(groups.values(), key=lambda g: (ORDER[g["fact"]["level"]], g["fact"]["field"] != "record", g["fact"]["outcome"], g["n"]))
    problems = [g for g in ranked if g["fact"]["level"]]
    others = [g for g in ranked if not g["fact"]["level"]]
    rows = []
    for (kind, field), c in sorted(table.items()):
        total = sum(c.values())
        good = c.get("kept", 0) + c.get("shortened", 0) + c.get("caution", 0)
        wrong = c.get("lost", 0) + c.get("changed", 0) + c.get("moved", 0)
        rows.append(f"<tr><td>{kind} {field}</td><td>{total}</td><td>{good}</td><td{' class=hit' if wrong else ''}>{wrong}</td></tr>")
    warning = '<p class="warnbox"><strong>This file contains content from the record you checked.</strong> Treat it like the record itself.</p>' if private else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{e(title)}</title><style>{CSS}</style></head><body><main><h1>{e(title)}</h1>{intro}{warning}"
            f'<div class="map">{"".join(cells)}</div><div class="key"><span><b></b>In place</span><span><b style="background:var(--bad)"></b>Lost, changed or misplaced</span>'
            f'<span><b style="background:var(--warn)"></b>Follows the guide but easy to misread</span></div><p class="soft">Each bar is one fact the source states. Bars that touch belong to the same record. Select a coloured one to see it.</p>'
            f"<h2>What went wrong</h2>{''.join(map(article, problems)) or '<p>No losses found in the record types this tool reads.</p>'}"
            + (f"<h2>Worth knowing</h2><p>These are not counted as errors.</p>{''.join(map(article, others))}" if others else "")
            + f'<h2>Every field checked</h2><div class="scroll"><table><thead><tr><th>Field</th><th>Facts</th><th>In place</th><th>Problems</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>{extra}</main></body></html>\n')
