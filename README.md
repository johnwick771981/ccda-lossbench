# ccda-lossbench

Find the clinical facts that go missing when a C-CDA document is converted to FHIR.

Hospitals exchange patient summaries as C-CDA (XML). Newer software reads FHIR (JSON). A converter sits in between, and when it drops something it usually says nothing: the output is still valid FHIR, just missing a drug or an end date. FHIR validators cannot catch this, because they never see the original.

This tool reads both sides, lists every fact the source states, and says what happened to each one.

```
$ python3 -m lossbench check corpus/discharge-summary.xml results/nurra/discharge-summary.json
MEDIUM lost     line 571: penicillin G · severity: Moderate to severe -> absent
HIGH   lost     line 848: ibuprofen 600 MG Oral Tablet · record: ibuprofen 600 MG Oral Tablet -> no matching resource
20 of 22 facts in place; 1 high, 1 medium, 0 low
```

It works with any converter, needs only Python 3.10 or newer, has no dependencies and sends nothing over the network.

## Use it on your own converter

```bash
python3 -m lossbench check source.xml bundle.json --html report.html
```

The exit code is 1 when anything of high severity is found, so it can gate a CI build. `--fail-on medium` is stricter, `--json` prints every fact. Exit code 2 means the input could not be read.

The HTML report contains content from the record. Treat it like the record.

## What it reports

| Outcome | Meaning |
|---|---|
| kept | In the field FHIR defines for it |
| shortened | A date that is right but less precise. FHIR does not allow a time without a time zone, so this is often unavoidable |
| caution | Stored the way HL7's guide says, but easy to misread |
| moved | In the resource, but not where a FHIR client would look |
| changed | The field holds something different |
| lost | Not there |
| unclear | The source is ambiguous. Left out of the score |

It reads medications, allergies, problems and lab results: codes, status, negation, dates, dose, route, frequency, as-needed, reactions, severity, criticality, values, interpretations and reference ranges. Rules follow the [C-CDA on FHIR guide 2.0.0](https://hl7.org/fhir/us/ccda/STU2/). A null value in the source is never counted as a loss.

## How far to trust it

`tests/test_mutations.py` starts from perfect output for the whole corpus and plants one error at a time.

| Test | Result |
|---|---|
| False alarms on perfect output | 0 of 638 facts |
| Removed facts noticed | 625 of 625 |
| Altered facts noticed | 615 of 617 |

The 2 it does not flag are reported as unclear on purpose: the source closes its tracking entry without saying whether the condition is over.

The perfect output is built from the facts this tool reads, so the test measures the comparison and not whether the tool reads C-CDA correctly. That is covered by hand-written cases in `tests/test_units.py`, and every finding below was compared with the source by hand.

## First result

[NurraHealth ccda-to-fhir](https://github.com/NurraHealth/ccda-to-fhir) 0.3 on 57 of HL7's public examples: **612 of 625 facts in place**, 13 not, and one document refused with a clear error. See [FINDINGS.md](FINDINGS.md) or open `docs/index.html`.

The examples are teaching material, not real records. The percentage does not predict how a converter behaves in production, and one converter's score says nothing about others. No other converter has been run yet.

## Reproduce it

```bash
python3 -m venv .tools/nurra
.tools/nurra/bin/pip install ccda-to-fhir==0.3
python3 -m lossbench run nurra
python3 -m lossbench report nurra
python3 -m unittest discover -s tests -t .
```

## Add a converter

An adapter is any command that reads C-CDA on stdin and writes a FHIR R4 Bundle to stdout. Add it to `converters.json`; `adapters/nurra.py` is a working example.

## Limits

- Narrative text, procedures, immunisations, vital signs and encounters are not checked.
- A record that is missing altogether counts as one lost fact, however many facts it held.
- Records are paired by identifier, code and name. A converter that drops all three makes a record look missing.
- Codes are compared without their code system.
- This is a testing tool. It is not a medical device and does not make a conversion safe.

## Licence

Code: MIT. Files in `corpus/` come from [HL7/C-CDA-Examples](https://github.com/HL7/C-CDA-Examples) (CC0). Fragments are wrapped in a minimal document; `corpus/manifest.json` lists where each came from.
