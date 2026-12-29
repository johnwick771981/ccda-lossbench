"""Hand-written cases, independent of the stand-in converter used for mutations."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from lossbench import dates
from lossbench.cli import main
from lossbench.run import check_texts, convert
from lossbench.xmltree import XmlError, parse

T = "2.16.840.1.113883.10.20.22.4."


def problem(negated="", high="", concern="active", status=""):
    return f"""<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:xsi="x"><effectiveTime value="20240101"/>
<entry><act><templateId root="{T}3"/><statusCode code="{concern}"/><entryRelationship><observation {negated}><templateId root="{T}4"/>
<id root="1.2" extension="p"/><effectiveTime><low value="20200102"/>{high}</effectiveTime>
<value xsi:type="CD" code="44054006" codeSystem="2.16.840.1.113883.6.96" displayName="Diabetes"/>{status}</observation></entryRelationship></act></entry></ClinicalDocument>"""


def condition(**fields):
    base = {"resourceType": "Condition", "id": "c", "code": {"coding": [{"code": "44054006"}]}, "onsetDateTime": "2020-01-02",
            "clinicalStatus": {"coding": [{"code": "active"}]}}
    base.update(fields)
    return {"resourceType": "Bundle", "entry": [{"resource": {k: v for k, v in base.items() if v is not None}}]}


def outcome(xml, bundle):
    return {f.field: f.outcome for r in check_texts(xml, bundle) for f in r.facts}


def status(code):
    return {"coding": [{"code": code}]}


class Dates(unittest.TestCase):
    def test_comparison(self):
        for source, found, expected in [
            ("20140510", "2014-05-10", "kept"), ("20140510", "2014-05", "shortened"), ("2014", "2014-05-10", "kept"),
            ("201210020908-0500", "2012-10-02T14:08:00Z", "kept"), ("201210020908-0500", "2012-10-02T09:08:00Z", None),
            ("201210020908", "2012-10-02", "shortened"), ("20140510", "2014-05-11", None), ("junk", "2014", None),
            ("20140510", "not a date", None)]:
            self.assertEqual(dates.compare(source, found), expected, (source, found))


class Problems(unittest.TestCase):
    def test_correct_output(self):
        self.assertEqual(set(outcome(problem(), condition()).values()), {"kept"})

    def test_lost_negation_is_found(self):
        self.assertEqual(outcome(problem('negationInd="true"'), condition())["negated"], "lost")

    def test_refuted_keeps_negation(self):
        self.assertEqual(outcome(problem('negationInd="true"'), condition(verificationStatus=status("refuted")))["negated"], "kept")

    def test_ended_problem_shown_as_active(self):
        self.assertEqual(outcome(problem(high='<high value="20210101"/>'), condition(abatementDateTime="2021-01-01"))["status"], "changed")

    def test_unknown_end_date_still_means_ended(self):
        got = outcome(problem(high='<high nullFlavor="UNK"/>'), condition())
        self.assertEqual(got["status"], "changed")
        self.assertNotIn("end", got)

    def test_end_date_inside_onset_is_misplaced(self):
        bundle = condition(onsetDateTime=None, onsetPeriod={"start": "2020-01-02", "end": "2021-01-01"}, clinicalStatus=status("resolved"))
        self.assertEqual(outcome(problem(high='<high value="20210101"/>'), bundle)["end"], "moved")

    def test_closed_concern_is_not_called_an_error(self):
        self.assertEqual(outcome(problem(concern="completed"), condition())["status"], "unclear")

    def test_missing_record(self):
        self.assertEqual(outcome(problem(), {"resourceType": "Bundle", "entry": []}), {"record": "lost"})

    def test_one_resource_cannot_stand_in_for_two_records(self):
        one = problem()
        entry = one[one.index("<entry>"):one.index("</entry>") + 8]
        results = check_texts(one.replace(entry, entry + entry.replace('extension="p"', 'extension="q"')), condition())
        self.assertEqual(sorted(r.resource is None for r in results), [False, True])


class Safety(unittest.TestCase):
    def test_doctype_is_refused(self):
        with self.assertRaises(XmlError):
            parse('<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>')

    def test_broken_converters_give_an_error_not_a_crash(self):
        for command in (["/no/such/program"], ["false"], ["echo", "hello"]):
            bundle, error = convert(command, b"<a/>", ".")
            self.assertIsNone(bundle)
            self.assertTrue(error)

    def test_slow_converter_is_stopped(self):
        self.assertIn("no answer", convert(["sleep", "5"], b"", ".", timeout=0.2)[1])


class CommandLine(unittest.TestCase):
    def call(self, bundle, *options):
        with tempfile.TemporaryDirectory() as folder:
            source, output, page = (Path(folder) / n for n in ("a.xml", "b.json", "c.html"))
            source.write_text(problem().replace("Diabetes", "&lt;script&gt;alert(1)&lt;/script&gt;"))
            output.write_text(json.dumps(bundle))
            with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(io.StringIO()):
                code = main(["check", str(source), str(output), "--html", str(page), *options])
            return code, printed.getvalue(), page.read_text() if page.exists() else ""

    def test_exit_codes(self):
        self.assertEqual(self.call(condition())[0], 0)
        self.assertEqual(self.call(condition(code=None, identifier=[{"system": "urn:oid:1.2", "value": "p"}]))[0], 1)
        self.assertEqual(self.call(condition(onsetDateTime=None))[0], 0)
        self.assertEqual(self.call(condition(onsetDateTime=None), "--fail-on", "medium")[0], 1)
        self.assertEqual(self.call({"resourceType": "Patient"})[0], 2)

    def test_json(self):
        self.assertEqual(json.loads(self.call(condition(), "--json")[1])["summary"]["in_place"], 3)

    def test_report_escapes_record_text_and_loads_nothing(self):
        page = self.call(condition(onsetDateTime=None))[2]
        self.assertNotIn("<script", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("src=", page)


if __name__ == "__main__":
    unittest.main()
