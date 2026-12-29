"""Deterministic machine-readable JSON formatter for ScopeGuard CLI outputs."""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass

from scopeguard.ir import CheckOutput, normalize_repo_path


def _to_json_value(value: object) -> object:
    """Recursively convert frozen IR dataclasses, tuples, and paths into JSON-safe values."""
    if is_dataclass(value) and not isinstance(value, type):
        result: dict[str, object] = {}
        for item_field in fields(value):
            field_val = getattr(value, item_field.name)
            if item_field.name == "file_path" and isinstance(field_val, str) and field_val:
                result[item_field.name] = normalize_repo_path(field_val)
            else:
                result[item_field.name] = _to_json_value(field_val)
        return result

    if isinstance(value, (list, tuple)):
        return [_to_json_value(item) for item in value]

    if isinstance(value, dict):
        return {str(k): _to_json_value(v) for k, v in value.items()}

    return value


def check_output_to_dict(output: CheckOutput) -> dict[str, object]:
    """Convert a frozen CheckOutput payload into a JSON-serializable dictionary."""
    converted = _to_json_value(output)
    if not isinstance(converted, dict):
        raise TypeError("Expected CheckOutput to serialize to a dictionary.")
    return converted


def format_check_output_json(output: CheckOutput, pretty: bool = False) -> str:
    """Serialize a CheckOutput payload to deterministic UTF-8 JSON for stdout."""
    payload = check_output_to_dict(output)
    if pretty:
        return json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
    return json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


class JsonReporter:
    """ReporterProtocol implementation emitting deterministic machine JSON."""

    def __init__(self, pretty: bool = False) -> None:
        self._pretty = pretty

    def format_output(self, output: CheckOutput) -> str:
        """Format a CheckOutput instance as strict UTF-8 JSON."""
        return format_check_output_json(output, pretty=self._pretty)
