"""Small expectation helpers shared by audit contracts."""

from __future__ import annotations

import re
from typing import Any

from .mcp_client import AuditError, ToolCall, decode_value


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AuditError(message)


def as_dict(call: ToolCall) -> dict[str, Any]:
    if not isinstance(call.data, dict):
        raise AuditError(f"{call.name}: expected object response, got {type(call.data).__name__}")
    return call.data


def collection(call: ToolCall) -> dict[str, Any]:
    """Return the decoded OpenProject collection payload of a list tool."""
    data = as_dict(call)
    if "items" in data:
        raw = decode_value(data["items"])
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, list):
            return {"_type": "Collection", "total": len(raw),
                    "_embedded": {"elements": raw}}
    return data


def find_items(call: ToolCall) -> list[Any]:
    data = collection(call)
    embedded = data.get("_embedded") if isinstance(data, dict) else None
    if isinstance(embedded, dict):
        elements = embedded.get("elements")
        if isinstance(elements, list):
            return elements
    for field in ("items", "results", "rows", "elements"):
        raw = data.get(field) if isinstance(data, dict) else None
        if isinstance(raw, list):
            return raw
    return []


def first_id(call: ToolCall, field: str = "id") -> str:
    data = as_dict(call)
    value = data.get(field)
    if value:
        return str(value)
    for candidate in find_items(call):
        if isinstance(candidate, dict) and candidate.get(field):
            return str(candidate[field])
    raise AuditError(f"{call.name}: could not find id")


def extract_id(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("id", "jobId", "job_id"):
            if value.get(key):
                return str(value[key])
        for key in ("items", "results", "_embedded"):
            inner = value.get(key)
            if isinstance(inner, list) and inner:
                return extract_id(inner[0])
    if isinstance(value, list) and value:
        return extract_id(value[0])
    return ""


def check_keys_subset(default: dict[str, Any], full: dict[str, Any], label: str) -> None:
    missing = sorted(k for k in default if k not in full)
    require(not missing, f"{label}: include_all_fields response is missing default keys {missing}")


def check_list_projection(
    default_items: list[Any],
    full_items: list[Any],
    aggregate_flag: bool,
    label: str,
) -> None:
    require(
        bool(default_items) and bool(full_items),
        f"{label}: expected at least one item in both default and full responses",
    )
    require(
        all(isinstance(item, dict) for item in default_items)
        and all(isinstance(item, dict) for item in full_items),
        f"{label}: expected object items",
    )

    def keyed(entries: list[Any]) -> dict[str, dict[str, Any]]:
        if all(entry.get("id") is not None for entry in entries):
            return {str(entry["id"]): entry for entry in entries}
        return {str(index): entry for index, entry in enumerate(entries)}

    default_map = keyed(default_items)
    full_map = keyed(full_items)
    require(
        set(default_map) == set(full_map),
        f"{label}: default and full responses contain different items "
        f"({len(default_map)} vs {len(full_map)})",
    )

    expanded = False
    for item_id, default_item in default_map.items():
        full_item = full_map[item_id]
        default_keys = set(default_item)
        full_keys = set(full_item)
        require(
            default_keys <= full_keys,
            f"{label}: full item is missing default keys {sorted(default_keys - full_keys)}",
        )
        if not aggregate_flag:
            require(
                default_keys == full_keys,
                f"{label}: ALLOW_ALL_AGGREGATE=false but include_all_fields=True changed "
                f"item fields (leaked: {sorted(full_keys - default_keys)})",
            )
            for key in default_keys:
                require(
                    default_item.get(key) == full_item.get(key),
                    f"{label}: ALLOW_ALL_AGGREGATE=false but item field {key!r} "
                    "changed when include_all_fields=True",
                )
        elif full_keys - default_keys:
            expanded = True
    if aggregate_flag:
        require(
            expanded,
            f"{label}: ALLOW_ALL_AGGREGATE=true but include_all_fields=True returned no additional fields",
        )


_ISO_DT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)$"
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DURATION_RE = re.compile(
    r"^P(?:\d+W|(?:(?:\d+Y)?(?:\d+M)?(?:\d+D)?(?:T(?:\d+H)?(?:\d+M)?(?:\d+(?:\.\d+)?S)?)?))$"
)


def is_iso_datetime(value: str) -> bool:
    return bool(_ISO_DT_RE.match(value))


def is_date_only(value: str) -> bool:
    return bool(_DATE_RE.match(value))


def is_duration(value: str) -> bool:
    return bool(_DURATION_RE.match(value))
