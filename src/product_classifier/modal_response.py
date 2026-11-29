"""Validate primitive values crossing Modal's Python serialization boundary."""

import math


def validate_json_values(value):
    kind = type(value)
    if kind is dict and all(type(key) is str for key in value):
        for item in value.values():
            validate_json_values(item)
    elif kind is list:
        for item in value:
            validate_json_values(item)
    elif not (value is None or kind in (str, bool, int) or (kind is float and math.isfinite(value))):
        raise ValueError("Modal response requires JSON primitive values")
    return value
