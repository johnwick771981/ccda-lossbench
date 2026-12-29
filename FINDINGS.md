# Findings: NurraHealth ccda-to-fhir 0.3

Six distinct issues behind 13 facts. Each was compared with the source by hand. None has been reported to the maintainers yet.

To reproduce any of them: `python3 -m lossbench check corpus/FILE.xml results/nurra/FILE.json`

## 1. A discharge prescription disappears (high)

`discharge-summary`: ibuprofen 600 mg has no MedicationRequest or MedicationStatement. Its name survives only in narrative text.

The drug sits inside a Discharge Medication act (template `2.16.840.1.113883.10.20.22.4.35`). With the same drug moved directly under the entry, the converter produces a MedicationRequest, so the wrapper is what it does not follow.

## 2. A diagnosis is replaced by a Python object dump (high)

`problem-targetsitecode-qualifier-c-cdar2-1`, `problems-in-empty-c-cda-2-1-c-cdar2-1`: when a problem's main code is null and the real code is in a translation, `Condition.code.text` becomes `code=None code_system=None ...` and the ICD-9 code V49.75 is not in `coding`.

## 3. An uncoded drug loses its name (high)

`drug-mixture-c-cdar2-1`: a mixture has no RxNorm code, so the source gives its name. The output says "Medication information not provided".

## 4. A one-time dose loses its date (medium)

`med-relative-dose-iv-drug-c-cda2-1`: bevacizumab is planned for 2018-02-15. The guide maps a single `effectiveTime/@value` to `timing.event`; the output has no date.

## 5. In-between severities are dropped (medium)

`discharge-summary`, `history-and-physical`: "mild to moderate" and "moderate to severe" reactions come out with no severity at all.

## 6. A resolved problem's end date is stored as part of its onset (low)

Five documents: the end date is in `onsetPeriod.end`. The guide maps it to `abatementDateTime`.

## Not errors, but worth knowing

- **"Not allergic to peanuts" looks like an active, confirmed food allergy** unless the reader understands the `substanceExposureRisk` extension. HL7's guide prescribes this extension, so the converter is following the rules.
- When a problem has both an onset date and an age at onset, FHIR can hold only one. The converter keeps the age.
- One example is refused because its allergy concern has no start date. That is a clear error, not silent loss.
