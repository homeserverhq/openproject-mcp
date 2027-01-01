"""Schema/metadata-only contract checks (Section 6.8 A/D9)."""

from __future__ import annotations

import re
from typing import Any

from ..harness import Scenario, scenario

DATETIME_HINT = "ISO 8601 format (2026-06-22T15:00:00-04:00)."
DATE_HINT = "ISO 8601 date format (2026-06-22)."
DURATION_HINT = "ISO 8601 duration (e.g. PT45M)."

DATE_PARAMS = {
    ("create_work_package", "start_date"): DATE_HINT,
    ("create_work_package", "due_date"): DATE_HINT,
    ("update_work_package", "start_date"): DATE_HINT,
    ("update_work_package", "due_date"): DATE_HINT,
    ("create_version", "start_date"): DATE_HINT,
    ("create_version", "end_date"): DATE_HINT,
    ("update_version", "start_date"): DATE_HINT,
    ("update_version", "end_date"): DATE_HINT,
    ("list_days", "date_from"): DATE_HINT,
    ("list_days", "date_to"): DATE_HINT,
    ("list_non_working_days", "date_from"): DATE_HINT,
    ("list_non_working_days", "date_to"): DATE_HINT,
    ("get_non_working_day_by_date", "date"): DATE_HINT,
    ("create_recurring_meeting", "end_date"): DATE_HINT,
    ("create_time_entry", "spent_on"): DATE_HINT,
    ("update_time_entry", "spent_on"): DATE_HINT,
    ("create_work_package", "estimated_time"): DURATION_HINT,
    ("create_work_package", "duration"): DURATION_HINT,
    ("update_work_package", "estimated_time"): DURATION_HINT,
    ("update_work_package", "duration"): DURATION_HINT,
    ("create_time_entry", "hours"): DURATION_HINT,
    ("update_time_entry", "hours"): DURATION_HINT,
    ("create_meeting", "start_time"): DATETIME_HINT,
    ("create_meeting", "end_time"): DATETIME_HINT,
    ("update_meeting", "start_time"): DATETIME_HINT,
    ("update_meeting", "end_time"): DATETIME_HINT,
    ("create_recurring_meeting", "start_time"): DATETIME_HINT,
    ("create_recurring_meeting", "end_time"): DATETIME_HINT,
    ("update_recurring_meeting", "start_time"): DATETIME_HINT,
    ("update_recurring_meeting", "end_time"): DATETIME_HINT,
    ("create_reminder", "remind_at"): DATETIME_HINT,
}

NESTED_MODEL_TOOLS = {
    "list_users": "filters",
    "list_principals": "filters",
    "list_notifications": "filters",
    "update_grid": "widgets",
}

DELETE_IDEMPOTENT_TRUE_ALLOWED: set[str] = {"remove_work_package_watcher"}


def _prop(tool: dict[str, Any], name: str) -> dict[str, Any]:
    return ((tool.get("inputSchema") or {}).get("properties") or {}).get(name) or {}


def _schema_checks(sc: Scenario) -> None:
    tools = sc.run.client.tools()
    by_name = {str(t.get("name")): t for t in tools}
    names = sorted(by_name)

    def check(label: str, ok: bool, detail: str = "") -> None:
        sc._record(label, "", "PASS" if ok else "FAIL", detail)

    check("tool count is 109", len(tools) == 109, f"found {len(tools)}")
    check("tool names unique", len(names) == len(tools), "duplicate names found")
    check("tool names snake_case",
          all(re.fullmatch(r"[a-z][a-z0-9_]*", n) for n in names),
          f"invalid: {[n for n in names if not re.fullmatch(r'[a-z][a-z0-9_]*', n)]}")
    check("all tools have descriptions",
          all(str(t.get("description") or "").strip() for t in tools),
          f"missing: {[n for n, t in by_name.items() if not str(t.get('description') or '').strip()]}")
    check("all input schemas are objects",
          all((t.get("inputSchema") or {}).get("type") == "object" for t in tools), "")

    missing_param_desc: list[str] = []
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        for prop, spec in props.items():
            if not str(spec.get("description") or "").strip():
                missing_param_desc.append(f"{name}.{prop}")
    check("all parameters have schema descriptions", not missing_param_desc,
          f"missing: {missing_param_desc[:20]}")

    missing_ann: list[str] = []
    for name, tool in by_name.items():
        ann = tool.get("annotations") or {}
        required = ("title", "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
        missing = [k for k in required if k not in ann or ann[k] is None]
        if missing:
            missing_ann.append(f"{name}:{missing}")
        elif not isinstance(ann.get("title"), str) or not ann["title"].strip():
            missing_ann.append(f"{name}:empty-title")
    check("all annotations have five fields", not missing_ann, f"issues: {missing_ann[:20]}")

    conflicts: list[str] = []
    delete_like = (
        lambda n: n.startswith(("delete_", "remove_", "bulk_delete"))
    )
    for name, tool in by_name.items():
        ann = tool.get("annotations") or {}
        if name.startswith("create_") and ann.get("idempotentHint") is True:
            conflicts.append(f"{name}:create-idempotent")
        if delete_like(name) and ann.get("destructiveHint") is not True:
            conflicts.append(f"{name}:destructive")
        if (
            delete_like(name)
            and ann.get("idempotentHint") is True
            and name not in DELETE_IDEMPOTENT_TRUE_ALLOWED
        ):
            conflicts.append(f"{name}:delete-idempotent")
        if name.startswith(("get_", "list_", "health_check")) and ann.get("readOnlyHint") is not True:
            conflicts.append(f"{name}:readonly")
        if ann.get("openWorldHint") is True:
            conflicts.append(f"{name}:openworld-true")
    check("annotation safety hints consistent", not conflicts, f"conflicts: {conflicts}")

    bad_dates: list[str] = []
    for (tool_name, param), hint in DATE_PARAMS.items():
        desc = str(_prop(by_name.get(tool_name, {}), param).get("description") or "")
        if hint not in desc:
            bad_dates.append(f"{tool_name}.{param}")
    check("canonical date/datetime/duration hints on schema", not bad_dates,
          f"bad: {bad_dates}")

    def is_aggregate(name: str, tool: dict[str, Any]) -> bool:
        desc = str(tool.get("description") or "").strip().lower()
        first = desc.split(".")[0]
        return (
            name.startswith("list_")
            or name.endswith("_list")
            or "_list_" in name
            or name.endswith("_index")
            or first.startswith(("list ", "lists ", "get all ", "fetch all ", "retrieve all "))
        )

    bad_pagination: list[str] = []
    paginated = 0
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        if "page_size" not in props and "offset" not in props:
            continue
        paginated += 1
        size = props.get("page_size") or {}
        offset = props.get("offset") or {}
        if size.get("type") != "integer" or size.get("default") != 20:
            bad_pagination.append(f"{name}.page_size")
        if offset.get("type") != "integer" or offset.get("default") != 1:
            bad_pagination.append(f"{name}.offset")
    check("pagination fields present with integer defaults", not bad_pagination,
          f"bad: {bad_pagination}; paginated={paginated}")
    check("paginated list tools found", paginated >= 20, f"found {paginated}")

    include_doc = "Default False (common fields only). Set True for all fields."
    gate_phrase = "honored only when ALLOW_ALL_AGGREGATE=true"
    bad_gate: list[str] = []
    bad_doc: list[str] = []
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        if is_aggregate(name, tool) and "include_all_fields" not in props:
            bad_gate.append(f"{name}:missing-param")
        if "include_all_fields" in props:
            spec = props["include_all_fields"]
            if spec.get("type") != "boolean" or spec.get("default") is not False:
                bad_gate.append(f"{name}:param")
            desc = re.sub(r"\s+", " ", str(spec.get("description") or "")).strip()
            if desc != include_doc:
                bad_doc.append(f"{name}:{desc[:80]}")
    check("aggregate list tools expose include_all_fields bool default false", not bad_gate,
          f"bad: {bad_gate}")
    check("include_all_fields schema description is exact canonical text", not bad_doc,
          f"bad: {bad_doc}")

    exposed: list[str] = []
    for name, tool in by_name.items():
        if name.startswith(("create_", "update_", "delete_", "remove_")):
            props = (tool.get("inputSchema") or {}).get("properties") or {}
            if "include_all_fields" in props:
                exposed.append(name)
    check("create/update/delete do not expose include_all_fields", not exposed,
          f"exposed: {exposed}")

    update_missing_id: list[str] = []
    for name, tool in by_name.items():
        if not name.startswith("update_"):
            continue
        required = (tool.get("inputSchema") or {}).get("required") or []
        if "id" not in required:
            update_missing_id.append(name)
    check("update tools require target id", not update_missing_id,
          f"missing id: {update_missing_id}")

    nested_issues: list[str] = []
    for name, prop_name in NESTED_MODEL_TOOLS.items():
        spec = _prop(by_name.get(name, {}), prop_name)
        desc = str(spec.get("description") or "")
        if "Example:" not in desc:
            nested_issues.append(f"{name}.{prop_name}:missing-example")
        variants = spec.get("anyOf") or []
        item_schema = spec.get("items") or {}
        if not item_schema and variants:
            for variant in variants:
                if isinstance(variant, dict):
                    if variant.get("type") == "array":
                        item_schema = variant.get("items") or {}
                    elif variant.get("type") == "object":
                        item_schema = variant
        props = item_schema.get("properties") or {}
        if not props:
            nested_issues.append(f"{name}.{prop_name}:no-props")
        for p, p_spec in props.items():
            if not str(p_spec.get("description") or "").strip():
                nested_issues.append(f"{name}.{prop_name}.{p}:no-desc")
    check("nested model fields have descriptions and examples", not nested_issues,
          f"issues: {nested_issues}")


@scenario("schema", "metadata_contract", tools=[])
def metadata_contract(sc: Scenario) -> None:
    _schema_checks(sc)
