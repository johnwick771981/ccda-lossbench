"""Build complete C-CDA documents from HL7's CC0 example fragments."""
import hashlib
import json
import re
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from .source import read
from .xmltree import XmlError, parse

HEAD = """<?xml version="1.0" encoding="UTF-8"?>
<!-- Wrapper written by ccda-lossbench. The clinical content below is HL7's example, unchanged:
     {origin} -->
<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:sdtc="urn:hl7-org:sdtc" xmlns:voc="urn:hl7-org:v3/voc">
<realmCode code="US"/><typeId root="2.16.840.1.113883.1.3" extension="POCD_HD000040"/>
<templateId root="2.16.840.1.113883.10.20.22.1.1" extension="2015-08-01"/><templateId root="2.16.840.1.113883.10.20.22.1.2" extension="2015-08-01"/>
<id root="2.16.840.1.113883.19.5" extension="{name}"/><code code="34133-9" codeSystem="2.16.840.1.113883.6.1" displayName="Summarization of Episode Note"/>
<title>Example</title><effectiveTime value="20240101120000+0000"/><confidentialityCode code="N" codeSystem="2.16.840.1.113883.5.25"/><languageCode code="en-US"/>
<recordTarget><patientRole><id root="2.16.840.1.113883.19.5" extension="patient-1"/><addr nullFlavor="UNK"/><telecom nullFlavor="UNK"/>
<patient><name><given>Example</given><family>Patient</family></name><administrativeGenderCode code="F" codeSystem="2.16.840.1.113883.5.1"/><birthTime value="19700101"/></patient></patientRole></recordTarget>
<author><time value="20240101120000+0000"/><assignedAuthor><id root="2.16.840.1.113883.19.5" extension="author-1"/><addr nullFlavor="UNK"/><telecom nullFlavor="UNK"/>
<assignedPerson><name><given>Example</given><family>Author</family></name></assignedPerson></assignedAuthor></author>
<custodian><assignedCustodian><representedCustodianOrganization><id root="2.16.840.1.113883.19.5"/><name>Example Clinic</name><telecom nullFlavor="UNK"/><addr nullFlavor="UNK"/></representedCustodianOrganization></assignedCustodian></custodian>
<component><structuredBody>
"""
TAIL = "\n</structuredBody></component></ClinicalDocument>\n"


def build(examples, out, commit):
    """Write every example that states an in-scope record. Returns the manifest."""
    examples, out = Path(examples), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest, skipped, seen = [], [], set()
    for path in sorted(examples.rglob("*.xml")):
        origin = path.relative_to(examples).as_posix()
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        name = re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")[:70]
        while name in seen:
            name += "-b"
        body = re.sub(r"<\?xml.*?\?>", "", text, flags=re.S)
        try:
            tag = parse(body.strip()).tag
            if tag == "section":
                body = f"<component>\n{body}\n</component>"
            elif tag not in ("component", "ClinicalDocument"):
                continue
            document = text if tag == "ClinicalDocument" else HEAD.format(origin=origin.replace("--", "- -"), name=name) + body + TAIL
            records = read(parse(document))
            if not records:
                continue
            ElementTree.fromstring(document.encode("utf-8"))  # strict, namespace-aware
        except (XmlError, ElementTree.ParseError) as error:
            skipped.append({"origin": origin, "reason": str(error)})
            continue
        seen.add(name)
        (out / f"{name}.xml").write_text(document, encoding="utf-8")
        manifest.append({"file": f"{name}.xml", "origin": origin, "wrapped": tag != "ClinicalDocument",
                         "records": len(records), "sha256": hashlib.sha256(document.encode()).hexdigest()})
    data = {"source": "https://github.com/HL7/C-CDA-Examples", "commit": commit, "license": "CC0-1.0",
            "documents": manifest, "skipped": skipped}
    (out / "manifest.json").write_text(json.dumps(data, indent=1) + "\n")
    return data
