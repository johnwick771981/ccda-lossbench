"""Compare HL7 timestamps (20140510235959-0500) with FHIR dates (2014-05-10T23:59:59-05:00)."""
import re
from datetime import datetime, timedelta

_HL7 = re.compile(r"^(\d{4,14})(?:\.\d+)?([+-]\d{4})?$")
_FHIR = re.compile(r"^(\d{4})(?:-(\d\d))?(?:-(\d\d))?(?:T(\d\d):(\d\d)(?::(\d\d))?(?:\.\d+)?(Z|[+-]\d\d:\d\d)?)?$")


def parse_hl7(text):
    m = _HL7.match((text or "").strip())
    return (m[1], m[2]) if m and len(m[1]) % 2 == 0 else None


def parse_fhir(text):
    m = _FHIR.match(text) if isinstance(text, str) else None
    if not m:
        return None
    offset = "+0000" if m[7] == "Z" else m[7] and m[7].replace(":", "")
    return "".join(p for p in m.groups()[:6] if p), offset


def _utc(digits, offset):
    moment = datetime.strptime(digits[:12], "%Y%m%d%H%M")
    delta = timedelta(hours=int(offset[1:3]), minutes=int(offset[3:5]))
    return moment - delta if offset[0] == "+" else moment + delta


def compare(source, found):
    """Return "kept", "shortened" (right but less precise) or None (different)."""
    a, b = parse_hl7(source), parse_fhir(found)
    if not a or not b:
        return None
    if a[1] and b[1] and len(a[0]) >= 12 and len(b[0]) >= 12:
        try:
            return "kept" if _utc(*a) == _utc(*b) else None
        except ValueError:
            return None
    size = min(len(a[0]), len(b[0]))
    if a[0][:size] != b[0][:size]:
        return None
    # Seconds are ignored: "0908" and "09:08:00" are the same clinical time.
    return "shortened" if len(b[0]) < min(len(a[0]), 12) else "kept"
