"""Validate the shared prediction artifact without reading benchmark labels."""

import re


def prediction_rows(records, cohort, *, complete=True):
    entries = cohort["entries"]
    found = {}
    for record in records:
        index = record["job_row_index"]
        label = record["classification"]
        errors = record["errors"]
        if (type(index) is not int or not 0 <= index < len(entries) or index in found
                or type(record["original_row_index"]) is not int
                or record["original_row_index"] != entries[index]["original_row_index"]
                or record.get("sample_id") != entries[index]["sample_id"]
                or (record["status"], label) not in (("completed", "PER"), ("completed", "FIX"), ("failed", None))
                or not isinstance(errors, list)
                or any(not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9_]{1,64}", code) for code in errors)):
            raise ValueError("Invalid or duplicate inference record")
        found[index] = record
    if complete and len(found) != len(entries):
        raise ValueError("Inference must account for every row, including explicit technical failures")
    return [found[index] for index in sorted(found)]
