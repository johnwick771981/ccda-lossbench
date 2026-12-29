"""Adapter for NurraHealth ccda-to-fhir (MIT).

An adapter reads C-CDA on stdin and writes a FHIR Bundle, and nothing else, to
stdout. This library logs to stdout, so its logs are sent to stderr instead.
"""
import json
import sys

real_stdout, sys.stdout = sys.stdout, sys.stderr

from ccda_to_fhir import convert_document  # noqa: E402

result = convert_document(sys.stdin.read())
json.dump(result["bundle"], real_stdout, default=str)
