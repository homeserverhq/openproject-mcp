"""OpenProject MCP flat test harness.

Every test runs unconditionally. No SKIP, no if/else in test flow.
Only PASS or FAIL. Assertion logic lives in helper functions.
Unexpected exceptions crash the runner immediately.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import re

import httpx
from toon_mcp import toon_to_json


MCP_SERVER_PORT = os.environ.get("MCP_SERVER_PORT", "")
API_KEY = os.environ.get("API_KEY", "")
MCP_URL = os.environ.get("MCP_URL") or f"http://localhost:{MCP_SERVER_PORT}/mcp"


def make_name(base: str) -> str:
    rid = getattr(make_name, "_rid", "")
    return f"t{rid}-{base}"


def set_run_id(rid: str) -> None:
    make_name._rid = rid


def gen_run_id() -> str:
    return uuid.uuid4().hex[:8]


# ─── MCP Session ──────────────────────────────────────────────────────


class MCPSession:
    """MCP Streamable HTTP client using JSON-RPC over HTTP POST."""

    def __init__(self, api_key: str) -> None:
        self.base_headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        self.session_headers = dict(self.base_headers)
        self.client = httpx.AsyncClient(timeout=120.0)
        self._request_id = 0
        self._session_id: str | None = None

    async def _send_notification(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params:
            payload["params"] = params
        response = await self.client.post(MCP_URL, headers=self.session_headers, json=payload)
        if response.status_code not in (200, 202):
            response.raise_for_status()

    async def _send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._request_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": self._request_id, "method": method}
        if params:
            payload["params"] = params
        response = await self.client.post(MCP_URL, headers=self.session_headers, json=payload)
        if response.status_code == 202:
            return {}
        response.raise_for_status()
        sid = response.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
            self.session_headers = {**self.base_headers, "mcp-session-id": sid}
        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            data: Any = {}
            for line in response.text.splitlines():
                if line.startswith("data:"):
                    chunk = line[5:].strip()
                    if chunk:
                        try:
                            data = json.loads(chunk)
                        except json.JSONDecodeError:
                            pass
        else:
            data = response.json()
        if isinstance(data, list):
            data = data[0] if data else {}
        if isinstance(data, dict) and "error" in data:
            raise Exception(f"JSON-RPC error: {data['error']}")
        return data.get("result", {}) if isinstance(data, dict) else {}

    async def initialize(self) -> dict[str, Any]:
        result = await self._send("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "openproject-test-runner", "version": "1.0"},
        })
        try:
            await self._send_notification("notifications/initialized")
        except Exception:
            pass
        return result

    async def call_tool(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"name": name}
        if args:
            params["arguments"] = args
        return await self._send("tools/call", params)

    async def list_tools(self) -> dict[str, Any]:
        return await self._send("tools/list")

    async def close(self) -> None:
        await self.client.aclose()


# ─── Data helpers ─────────────────────────────────────────────────────


def is_error(result: dict[str, Any]) -> str | None:
    err = result.get("error")
    if err:
        return json.dumps(err)
    if result.get("isError"):
        return str(result.get("content", result))
    return None


def extract_content(result: dict[str, Any]) -> dict[str, Any]:
    """Extract text content from a tool result. Always returns a dict."""
    content = (result or {}).get("content", [])
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text", "")
                try:
                    parsed = json.loads(text)
                    return parsed if isinstance(parsed, dict) else {}
                except (json.JSONDecodeError, TypeError):
                    return {}
    return {}


TOON_WRAP_KEYS = ("items", "results", "rows", "tree")


def _decode_toon_val(val: Any) -> Any:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            return toon_to_json(val)
        except Exception:
            pass
    return val


def get_list_items(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in TOON_WRAP_KEYS:
            if key in data:
                decoded = _decode_toon_val(data[key])
                if isinstance(decoded, list):
                    return decoded
                if isinstance(decoded, dict):
                    if "_embedded" in decoded and "elements" in decoded["_embedded"]:
                        return decoded["_embedded"]["elements"]
                    if "_embedded" in decoded:
                        for v in decoded["_embedded"].values():
                            if isinstance(v, list):
                                return v
                    return [decoded]
        if "_embedded" in data and "elements" in data["_embedded"]:
            return data["_embedded"]["elements"]
        if "_embedded" in data:
            for v in data["_embedded"].values():
                if isinstance(v, list):
                    return v
        return [data]
    return []


def get_first_id(data: Any) -> int | None:
    items = get_list_items(data)
    if items and isinstance(items[0], dict):
        return items[0].get("id")
    return None


def find_match(data: Any, match_field: str, value: str) -> Any | None:
    items = get_list_items(data)
    for item in items:
        if isinstance(item, dict) and item.get(match_field) == value:
            return item
    return None


def first_field(data: Any, field: str) -> Any:
    items = get_list_items(data)
    if items and isinstance(items[0], dict):
        return items[0].get(field)
    return None


def find_project_role(data: Any) -> int | None:
    for item in get_list_items(data):
        name = str((item or {}).get("name", "")).lower()
        if name in ("member", "project admin", "reader"):
            return (item or {}).get("id")
    return None


def is_test_artifact(name: str) -> bool:
    return bool(re.match(r"^t[0-9a-f]{8}-", name))


def contains_artifact(value: Any) -> bool:
    if isinstance(value, str):
        return is_test_artifact(value)
    if isinstance(value, dict):
        return any(contains_artifact(v) for v in value.values())
    if isinstance(value, list):
        return any(contains_artifact(v) for v in value)
    return False


def nested_value(item: dict[str, Any], path: str) -> Any:
    value: Any = item
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def collect_urls(value: Any, key: str = "") -> list[str]:
    urls: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            urls.extend(collect_urls(v, str(k)))
    elif isinstance(value, list):
        for entry in value:
            urls.extend(collect_urls(entry, key))
    elif isinstance(value, str) and key in ("href", "url", "downloadLocation", "thumbnail"):
        urls.append(value)
    return urls


LEAK_SCAN_CONFIG = [
    {"entity": "projects", "list_tool": "list_projects",
     "match_fields": ["name"], "delete_tool": "delete_project"},
    {"entity": "work_packages", "list_tool": "list_work_packages",
     "match_fields": ["subject"], "delete_tool": "delete_work_package"},
    {"entity": "versions", "list_tool": "list_versions",
     "match_fields": ["name"], "delete_tool": "delete_version"},
    {"entity": "users", "list_tool": "list_users",
     "match_fields": ["login"], "delete_tool": "delete_user"},
    {"entity": "groups", "list_tool": "list_groups",
     "match_fields": ["name"], "delete_tool": "delete_group"},
    {"entity": "memberships", "list_tool": "list_memberships",
     "match_fields": ["_links.project.title", "_links.principal.title"],
     "delete_tool": "delete_membership"},
    {"entity": "reminders", "list_tool": "list_reminders",
     "match_fields": ["note"], "delete_tool": "delete_reminder"},
    {"entity": "meetings", "list_tool": "list_meetings",
     "match_fields": ["title"], "delete_tool": "delete_meeting"},
    {"entity": "news", "list_tool": "list_news",
     "match_fields": ["title"], "delete_tool": "delete_news"},
    {"entity": "grids", "list_tool": "list_grids",
     "match_fields": ["page"], "delete_tool": "delete_grid"},
    {"entity": "time_entries", "list_tool": "list_time_entries",
     "match_fields": ["comment"], "delete_tool": "delete_time_entry"},
    {"entity": "recurring_meetings", "list_tool": "list_recurring_meetings",
     "match_fields": ["title"], "delete_tool": "delete_recurring_meeting"},
    {"entity": "meeting_agenda_items", "kind": "child",
     "parent_tool": "list_meetings", "parent_param": "meeting_id",
     "list_tool": "list_meeting_agenda_items", "match_fields": ["title"],
     "delete_tool": "delete_meeting_agenda_item"},
    {"entity": "meeting_sections", "kind": "child",
     "parent_tool": "list_meetings", "parent_param": "meeting_id",
     "list_tool": "list_meeting_sections", "match_fields": ["title"],
     "delete_tool": "delete_meeting_section"},
    {"entity": "work_package_comments", "kind": "child",
     "parent_tool": "list_work_packages", "parent_param": "id",
     "list_tool": "get_work_package_activities", "params": {"page_size": 100},
     "match_fields": ["comment"], "delete_tool": None,
     "parent_delete_tool": "delete_work_package"},
    {"entity": "work_package_relations", "kind": "child",
     "parent_tool": "list_work_packages", "parent_param": "id",
     "list_tool": "get_work_package_relations", "match_fields": [],
     "match_parent_artifact": True, "delete_tool": None,
     "parent_delete_tool": "delete_work_package"},
    {"entity": "work_package_watchers", "kind": "child",
     "parent_tool": "list_work_packages", "parent_param": "id",
     "list_tool": "get_work_package_watchers", "match_fields": [],
     "match_parent_artifact": True, "delete_tool": None,
     "parent_delete_tool": "delete_work_package"},
    {"entity": "emoji_reactions", "kind": "grandchild",
     "parent_tool": "list_work_packages", "parent_param": "id",
     "mid_tool": "get_work_package_activities", "mid_param": "id",
     "list_tool": "list_emoji_reactions", "mid_param_out": "activity_id",
     "match_parent_artifact": True, "delete_tool": None,
     "parent_delete_tool": "delete_work_package"},
]


# ─── TestResult with honest pass/fail ─────────────────────────────────


class TestResult:
    def __init__(self) -> None:
        self.passed: list[tuple[str, str]] = []
        self.failed: list[tuple[str, str, str]] = []

    def p(self, label: str, tool: str) -> None:
        self.passed.append((label, tool))
        print(f"  PASS: {tool} — {label}")

    def f(self, label: str, tool: str, err: str) -> None:
        self.failed.append((label, tool, err))
        print(f"  FAIL: {tool} — {label} — {err.split(chr(10))[0][:120]}")

    def print_phase(self, phase_label: str) -> None:
        print(f"\n## {phase_label}")

    def check_ok(self, result: dict[str, Any], label: str, tool: str) -> dict[str, Any]:
        err = is_error(result)
        if err:
            self.f(label, tool, err)
        else:
            self.p(label, tool)
        return result

    def check_condition(self, condition: bool, label: str, tool: str,
                        detail: str = "") -> None:
        if condition:
            self.p(label, tool)
        else:
            self.f(label, tool, detail or "condition failed")

    def check_verdel(self, result: dict[str, Any], label: str, tool: str) -> dict[str, Any]:
        """Assert tool returned 'not found' error (verify-delete)."""
        err = is_error(result)
        if err and "not found" in err.lower():
            self.p(label, tool)
        elif err:
            self.f(label, tool, f"Expected 'not found' but got: {err}")
        else:
            self.f(label, tool, "Expected 'not found' but resource exists")
        return result

    def report(self) -> None:
        total = len(self.passed) + len(self.failed)
        print()
        print("=" * 60)
        print(f"# Test Report — OpenProject MCP")
        print(f"# Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
        print(f"# Server: {MCP_URL}")
        print(f"# Total: {total} tests")
        print()
        print(f"| Status  | Count |")
        print(f"|---------|-------|")
        print(f"| PASSED  | {len(self.passed):>5} |")
        print(f"| FAILED  | {len(self.failed):>5} |")
        print()
        if self.failed:
            print(f"## FAILED ({len(self.failed)})")
            for label, tool, err in self.failed:
                print(f"### {tool} — {label}")
                print(f"- **Error**: {err[:200]}")
            print()


# ─── Main test runner ─────────────────────────────────────────────────


async def async_main() -> None:
    global MCP_URL, MCP_SERVER_PORT
    MCP_SERVER_PORT = os.environ.get("MCP_SERVER_PORT", "")
    api_key = os.environ.get("API_KEY", "")
    MCP_URL = os.environ.get("MCP_URL") or f"http://localhost:{MCP_SERVER_PORT}/mcp"

    rid = gen_run_id()
    set_run_id(rid)

    print(f"# OpenProject MCP Test Run — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"# Server: {MCP_URL}")
    print(f"# Run ID: {rid}")

    session = MCPSession(api_key)
    await session.initialize()

    tools_result = await session.list_tools()
    tool_list = tools_result.get("tools", [])
    print(f"\n## Phase 0 — Initialization")
    print(f"  Discovered {len(tool_list)} tools")

    tr = TestResult()

    # ══════════════════════════════════════════════════════════════════
    # Phase 1: Reference Data
    # ══════════════════════════════════════════════════════════════════
    tr.print_phase("Phase 1 — Reference Data")

    status_id = None
    type_id = None
    priority_id = None
    role_id = None
    user_id = None
    principal_id = None

    r = tr.check_ok(await session.call_tool("list_statuses", {}), "Statuses", "list_statuses")
    status_id = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("get_status_by_id", {"id": status_id}), "Statuses", "get_status_by_id")

    r = tr.check_ok(await session.call_tool("list_types", {}), "Types", "list_types")
    type_id = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("get_type_by_id", {"id": type_id}), "Types", "get_type_by_id")

    r = tr.check_ok(await session.call_tool("list_priorities", {}), "Priorities", "list_priorities")
    priority_id = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("get_priority_by_id", {"id": priority_id}), "Priorities", "get_priority_by_id")

    r = tr.check_ok(await session.call_tool("list_roles", {"page_size": 50}), "Roles", "list_roles")
    role_id = find_project_role(extract_content(r))
    tr.check_ok(await session.call_tool("get_role_by_id", {"id": role_id}), "Roles", "get_role_by_id")

    r = tr.check_ok(await session.call_tool("list_users", {}), "Users", "list_users")
    user_id = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("get_user_by_id", {"id": user_id}), "Users", "get_user_by_id")

    r = tr.check_ok(await session.call_tool("list_principals", {}), "Principals", "list_principals")
    principal_id = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("get_principal_by_id", {"id": principal_id}), "Principals", "get_principal_by_id")

    # Create persistent project — deleted at end
    ppn = make_name("base")
    r = tr.check_ok(await session.call_tool("create_project", {
        "name": ppn, "identifier": ppn, "description": "Persistent base project", "public": True, "active": True,
    }), "create base project", "create_project")
    persistent_project_create_id = extract_content(r).get("id")
    gbase = tr.check_ok(await session.call_tool("get_project_by_id", {
        "id": persistent_project_create_id,
    }), "get base project", "get_project_by_id")
    persistent_project_id = (extract_content(gbase).get("id")
                             or persistent_project_create_id)

    # ══════════════════════════════════════════════════════════════════
    # Phase 2: Read-Only Data
    # ══════════════════════════════════════════════════════════════════
    tr.print_phase("Phase 2 — Read-Only Data")

    document_id = None
    nwd_date = None

    tr.check_ok(await session.call_tool("list_notifications", {}), "list_notifications", "list_notifications")
    r = tr.check_ok(await session.call_tool("list_documents", {}), "list_documents", "list_documents")
    document_id = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("list_reminders", {}), "list_reminders", "list_reminders")
    tr.check_ok(await session.call_tool("list_days", {}), "list_days", "list_days")
    r = tr.check_ok(await session.call_tool("list_non_working_days", {"date_from": "2026-01-01", "date_to": "2027-12-31"}), "list_non_working_days", "list_non_working_days")
    first_nwd = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("list_week_days", {}), "list_week_days", "list_week_days")
    tr.check_ok(await session.call_tool("health_check", {}), "health_check", "health_check")

    gdoc = tr.check_ok(await session.call_tool("get_document_by_id", {"id": document_id}), "get document", "get_document_by_id")
    document_id = extract_content(gdoc).get("id") or document_id
    tr.check_ok(await session.call_tool("update_document", {"id": document_id}), "update document", "update_document")

    nwd_date = first_field(extract_content(r), "date")
    tr.check_ok(await session.call_tool("get_non_working_day_by_date", {"date": nwd_date}), "get non-working day", "get_non_working_day_by_date")

    # Fixed data tests
    tr.check_ok(await session.call_tool("get_week_day_by_number", {"day": "monday"}), "get_week_day_mon", "get_week_day_by_number")
    tr.check_ok(await session.call_tool("get_week_day_by_number", {"day": "sunday"}), "get_week_day_sun", "get_week_day_by_number")
    tr.check_ok(await session.call_tool("get_wiki_page_by_id", {"id": 1}), "get_wiki_page_by_id", "get_wiki_page_by_id")
    tr.check_ok(await session.call_tool("get_attachment_by_id", {"id": 1}), "get_attachment_by_id", "get_attachment_by_id")
    pub_r = tr.check_ok(await session.call_tool("get_attachment_by_id", {
        "id": 1, "include_all_fields": True,
    }), "get attachment URLs", "get_attachment_by_id")
    expected_origin = (os.environ.get("OPENPROJECT_PUBLIC_URL", "").strip()
                       or os.environ.get("OPENPROJECT_BASE_URL", "").strip()).rstrip("/")
    attachment_urls = collect_urls(extract_content(pub_r))
    tr.check_condition(
        bool(expected_origin) and bool(attachment_urls) and all(
            url.startswith(expected_origin + "/") for url in attachment_urls
        ),
        "PUBLIC_URL origin or BASE_URL fallback",
        "get_attachment_by_id",
        f"expected origin {expected_origin!r}; urls={attachment_urls[:5]}",
    )

    tr.check_ok(await session.call_tool("get_cost_type_by_id", {"id": 1}), "get cost type", "get_cost_type_by_id")

    # Paginated list tests
    tr.check_ok(await session.call_tool("list_projects", {"page_size": 5, "offset": 1}), "list_projects_paged", "list_projects")
    tr.check_ok(await session.call_tool("list_work_packages", {"page_size": 5}), "list_work_packages_paged", "list_work_packages")
    tr.check_ok(await session.call_tool("list_versions", {"page_size": 5}), "list_versions_paged", "list_versions")
    tr.check_ok(await session.call_tool("list_memberships", {"page_size": 5}), "list_memberships_paged", "list_memberships")
    tr.check_ok(await session.call_tool("list_meetings", {"page_size": 5}), "list_meetings_paged", "list_meetings")
    tr.check_ok(await session.call_tool("list_time_entries", {"page_size": 5}), "list_time_entries_paged", "list_time_entries")
    tr.check_ok(await session.call_tool("list_news", {"page_size": 5}), "list_news_paged", "list_news")
    tr.check_ok(await session.call_tool("list_grids", {"page_size": 5}), "list_grids_paged", "list_grids")
    tr.check_ok(await session.call_tool("list_users", {"page_size": 5}), "list_users_paged", "list_users")
    tr.check_ok(await session.call_tool("list_groups", {"page_size": 5}), "list_groups_paged", "list_groups")
    tr.check_ok(await session.call_tool("list_principals", {"page_size": 5}), "list_principals_paged", "list_principals")

    # Date range tests
    tr.check_ok(await session.call_tool("list_days", {"date_from": "2026-06-01", "date_to": "2026-06-30"}), "get_days_by_range", "list_days")
    tr.check_ok(await session.call_tool("list_non_working_days", {"date_from": "2026-06-01", "date_to": "2026-06-01"}), "list_non_working_empty", "list_non_working_days")

    # ══════════════════════════════════════════════════════════════════
    # Phase 3: CRUD Cycles
    # ══════════════════════════════════════════════════════════════════
    tr.print_phase("Phase 3 — CRUD Cycles")

    # ────────── PROJECT CRUD ──────────
    pn = make_name("project")
    r = tr.check_ok(await session.call_tool("create_project", {
        "name": pn, "identifier": pn, "description": "Test", "public": True, "active": True,
    }), "create", "create_project")
    pid_create = extract_content(r).get("id")

    tr.check_ok(await session.call_tool("list_projects", {}), "list", "list_projects")
    gp = tr.check_ok(await session.call_tool("get_project_by_id", {"id": pid_create}), "get", "get_project_by_id")
    pid = extract_content(gp).get("id") or pid_create

    # ── Copy test ──
    cpy_name = pn + "-cpy"
    cr = tr.check_ok(await session.call_tool("copy_project", {
        "id": pid, "name": cpy_name, "identifier": pn + "_cpy",
    }), "copy", "copy_project")
    job_id = extract_content(cr).get("jobId")

    jr = cr
    for _ in range(30):
        await asyncio.sleep(1)
        jr = await session.call_tool("get_job_status", {"job_id": job_id})

    tr.check_ok(jr, "copy job complete", "get_job_status")

    cpf = None
    for _ in range(10):
        await asyncio.sleep(1)
        cpf = find_match(extract_content(await session.call_tool("list_projects", {"page_size": 100})), "name", cpy_name)

    gcp = tr.check_ok(await session.call_tool("get_project_by_id", {"id": (cpf or {}).get("id")}), "get copy", "get_project_by_id")
    cp_id = extract_content(gcp).get("id") or (cpf or {}).get("id")
    tr.check_ok(await session.call_tool("delete_project", {"id": cp_id}), "delete copy", "delete_project")

    tr.check_ok(await session.call_tool("delete_project", {"id": pid}), "delete", "delete_project")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_project_by_id", {"id": pid}), "verify-delete", "get_project_by_id")

    # ── Update test (separate project) ──
    pn2 = make_name("upd")
    r2 = tr.check_ok(await session.call_tool("create_project", {
        "name": pn2, "identifier": pn2, "description": "Update test", "public": True, "active": True,
    }), "create upd project", "create_project")
    pid2_create = extract_content(r2).get("id")

    g2 = tr.check_ok(await session.call_tool("get_project_by_id", {"id": pid2_create}), "get lock", "get_project_by_id")
    gd2 = extract_content(g2)
    pid2 = gd2.get("id") or pid2_create
    up2 = {"id": pid2, "name": pn2 + "-upd", "lock_version": gd2.get("lockVersion")}
    tr.check_ok(await session.call_tool("update_project", up2), "update", "update_project")
    tr.check_ok(await session.call_tool("delete_project", {"id": pid2}), "delete", "delete_project")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_project_by_id", {"id": pid2}), "verify-delete", "get_project_by_id")

    # ────────── CATEGORIES & BUDGETS ──────────
    r = tr.check_ok(await session.call_tool("list_project_categories", {"project_id": 1}), "list categories", "list_project_categories")
    cid = get_first_id(extract_content(r))
    r = tr.check_ok(await session.call_tool("list_project_budgets", {"project_id": 1}), "list budgets", "list_project_budgets")
    bid = get_first_id(extract_content(r))
    tr.check_ok(await session.call_tool("get_category_by_id", {"id": cid}), "get category", "get_category_by_id")
    tr.check_ok(await session.call_tool("get_budget_by_id", {"id": bid}), "get budget", "get_budget_by_id")

    # ────────── VERSION ──────────
    vn = make_name("ver")
    r = tr.check_ok(await session.call_tool("create_version", {
        "name": vn, "project_id": persistent_project_id,
    }), "create", "create_version")
    vid_create = extract_content(r).get("id")

    tr.check_ok(await session.call_tool("list_versions", {}), "list", "list_versions")
    g = tr.check_ok(await session.call_tool("get_version_by_id", {"id": vid_create}), "get lock", "get_version_by_id")
    gd = extract_content(g)
    vid = gd.get("id") or vid_create
    up = {"id": vid, "lock_version": gd.get("lockVersion"), "name": vn + "-upd"}
    tr.check_ok(await session.call_tool("update_version", up), "update", "update_version")
    tr.check_ok(await session.call_tool("delete_version", {"id": vid}), "delete", "delete_version")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_version_by_id", {"id": vid}), "verify-delete", "get_version_by_id")

    # ────────── USER ──────────
    sun = make_name("usr")
    run_password = "Pw!" + rid + "Aa1"
    r = tr.check_ok(await session.call_tool("create_user", {
        "login": sun, "first_name": "Test", "last_name": "User",
        "email": f"{sun}@test.com", "password": run_password, "admin": False,
    }), "create", "create_user")
    suid_create = extract_content(r).get("id")

    gu = tr.check_ok(await session.call_tool("get_user_by_id", {"id": suid_create}), "get user", "get_user_by_id")
    suid = extract_content(gu).get("id") or suid_create
    g = tr.check_ok(await session.call_tool("get_user_by_id", {"id": suid}), "get lock", "get_user_by_id")
    tr.check_ok(await session.call_tool("update_user", {"id": suid, "first_name": "Updated"}), "update", "update_user")

    # ────────── GROUP + MEMBERSHIP ──────────
    gn = make_name("group")
    r = tr.check_ok(await session.call_tool("create_group", {"name": gn}), "create", "create_group")
    gid_create = extract_content(r).get("id")

    gg = tr.check_ok(await session.call_tool("get_group_by_id", {"id": gid_create}), "get group", "get_group_by_id")
    gid = extract_content(gg).get("id") or gid_create
    tr.check_ok(await session.call_tool("update_group", {
        "id": gid, "name": gn + "-upd", "member_ids": [suid],
    }), "update group", "update_group")

    mc = tr.check_ok(await session.call_tool("create_membership", {
        "project_id": persistent_project_id, "principal_id": gid, "role_ids": [role_id],
    }), "create", "create_membership")
    mid_create = extract_content(mc).get("id")

    tr.check_ok(await session.call_tool("list_memberships", {}), "list", "list_memberships")
    gm = tr.check_ok(await session.call_tool("get_membership_by_id", {"id": mid_create}), "get", "get_membership_by_id")
    mid = extract_content(gm).get("id") or mid_create
    tr.check_ok(await session.call_tool("update_membership", {"id": mid, "role_ids": [role_id]}), "update", "update_membership")
    tr.check_ok(await session.call_tool("delete_membership", {"id": mid}), "delete", "delete_membership")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_membership_by_id", {"id": mid}), "verify-delete", "get_membership_by_id")

    tr.check_ok(await session.call_tool("delete_group", {"id": gid}), "delete group", "delete_group")

    # ────────── WORK PACKAGE CRUD ──────────
    wn = make_name("wp")
    r = tr.check_ok(await session.call_tool("create_work_package", {
        "subject": wn, "project_id": persistent_project_id,
        "type_id": type_id, "priority_id": priority_id, "status_id": status_id,
    }), "create", "create_work_package")
    wpid_create = extract_content(r).get("id")

    tr.check_ok(await session.call_tool("list_work_packages", {}), "list", "list_work_packages")
    gw = tr.check_ok(await session.call_tool("get_work_package_by_id", {"id": wpid_create}), "get", "get_work_package_by_id")
    wpid = extract_content(gw).get("id") or wpid_create
    tr.check_ok(await session.call_tool("add_work_package_comment", {"id": wpid, "comment": make_name("comment")}), "add comment", "add_work_package_comment")

    act_r = tr.check_ok(await session.call_tool("get_work_package_activities", {"id": wpid}), "get activities", "get_work_package_activities")
    act_id = get_first_id(extract_content(act_r))

    tr.check_ok(await session.call_tool("add_work_package_watcher", {"id": wpid, "user_id": suid}), "add watcher", "add_work_package_watcher")
    tr.check_ok(await session.call_tool("get_work_package_watchers", {"id": wpid}), "get watchers", "get_work_package_watchers")
    tr.check_ok(await session.call_tool("remove_work_package_watcher", {"id": wpid, "user_id": suid}), "remove watcher", "remove_work_package_watcher")

    wp2 = tr.check_ok(await session.call_tool("create_work_package", {
        "subject": wn + "-rel", "project_id": persistent_project_id,
        "type_id": type_id, "priority_id": priority_id, "status_id": status_id,
    }), "create related wp", "create_work_package")
    wp2id_create = extract_content(wp2).get("id")
    gw2 = tr.check_ok(await session.call_tool("get_work_package_by_id", {"id": wp2id_create}), "get related wp", "get_work_package_by_id")
    wp2id = extract_content(gw2).get("id") or wp2id_create

    tr.check_ok(await session.call_tool("create_work_package_relation", {
        "id": wpid, "target_id": wp2id, "relation_type": "relates",
    }), "create relation", "create_work_package_relation")
    tr.check_ok(await session.call_tool("get_work_package_relations", {"id": wpid}), "get relations", "get_work_package_relations")
    tr.check_ok(await session.call_tool("delete_work_package", {"id": wp2id}), "delete related wp", "delete_work_package")
    await asyncio.sleep(0.3)
    tr.check_ok(await session.call_tool("list_work_package_attachments", {"id": wpid}), "list attachments", "list_work_package_attachments")

    tr.check_ok(await session.call_tool("toggle_emoji_reaction", {
        "activity_id": act_id, "reaction": "thumbs_up",
    }), "toggle emoji", "toggle_emoji_reaction")
    tr.check_ok(await session.call_tool("list_emoji_reactions", {"activity_id": act_id}), "list emoji", "list_emoji_reactions")

    future = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    reminder_note = make_name("reminder")
    rr = tr.check_ok(await session.call_tool("create_reminder", {
        "work_package_id": wpid, "remind_at": future, "note_text": reminder_note,
    }), "create reminder", "create_reminder")
    rrid_create = extract_content(rr).get("id")

    rl = await session.call_tool("list_reminders", {"page_size": 100})
    matched_reminder = find_match(extract_content(rl), "note", reminder_note)
    rrid = matched_reminder.get("id") if isinstance(matched_reminder, dict) else None
    if rrid is None:
        tr.f("GET-read reminder ID from list_reminders", "list_reminders",
             is_error(rl) or f"created reminder note {reminder_note!r} not found in list_reminders")
        rrid = rrid_create

    tr.check_ok(await session.call_tool("update_reminder", {
        "id": rrid, "note_text": make_name("reminder-upd"),
    }), "update reminder", "update_reminder")
    tr.check_ok(await session.call_tool("delete_reminder", {"id": rrid}), "delete reminder", "delete_reminder")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("delete_reminder", {"id": rrid}), "verify reminder delete", "delete_reminder")

    g = tr.check_ok(await session.call_tool("get_work_package_by_id", {"id": wpid}), "get lock", "get_work_package_by_id")
    gd = extract_content(g)
    wpid = gd.get("id") or wpid
    up = {"id": wpid, "subject": wn + "-upd", "lock_version": gd.get("lockVersion")}
    tr.check_ok(await session.call_tool("update_work_package", up), "update", "update_work_package")
    tr.check_ok(await session.call_tool("delete_work_package", {"id": wpid}), "delete", "delete_work_package")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_work_package_by_id", {"id": wpid}), "verify-delete", "get_work_package_by_id")

    # ────────── NOTIFICATION ──────────
    nn = make_name("notif")
    nr = tr.check_ok(await session.call_tool("create_work_package", {
        "subject": nn, "project_id": persistent_project_id,
        "type_id": type_id, "priority_id": priority_id, "status_id": status_id,
        "description": f"Hey @user#{user_id} check this",
    }), "create notif WP", "create_work_package")
    nwid_create = extract_content(nr).get("id")
    gnp = tr.check_ok(await session.call_tool("get_work_package_by_id", {"id": nwid_create}), "get notif WP", "get_work_package_by_id")
    nwid = extract_content(gnp).get("id") or nwid_create

    deadline = asyncio.get_running_loop().time() + 30.0
    nid_r: dict[str, Any] = {}
    while True:
        nid_r = await session.call_tool("list_notifications", {})
        nid = None if is_error(nid_r) else get_first_id(extract_content(nid_r))
        if nid is not None or asyncio.get_running_loop().time() >= deadline:
            break
        await asyncio.sleep(1.0)

    nid_r = tr.check_ok(nid_r, "list notifications", "list_notifications")
    nid = get_first_id(extract_content(nid_r))
    tr.check_ok(await session.call_tool("get_notification_by_id", {"id": nid}), "get notification", "get_notification_by_id")
    tr.check_ok(await session.call_tool("delete_work_package", {"id": nwid}), "delete notif WP", "delete_work_package")
    await asyncio.sleep(0.3)

    # ────────── DELETE USER ──────────
    tr.check_ok(await session.call_tool("delete_user", {"id": suid}), "delete user", "delete_user")
    await asyncio.sleep(1.5)
    tr.check_verdel(await session.call_tool("get_user_by_id", {"id": suid}), "verify user delete", "get_user_by_id")

    # ────────── MEETING CRUD ──────────
    mn = make_name("mtg")
    r = tr.check_ok(await session.call_tool("create_meeting", {
        "title": mn, "project_id": persistent_project_id,
        "start_time": "2026-07-01T10:00:00+00:00", "end_time": "2026-07-01T11:00:00+00:00",
    }), "create", "create_meeting")
    mtid_create = extract_content(r).get("id")

    tr.check_ok(await session.call_tool("list_meetings", {}), "list", "list_meetings")
    gmt = tr.check_ok(await session.call_tool("get_meeting_by_id", {"id": mtid_create}), "get", "get_meeting_by_id")
    mtid = extract_content(gmt).get("id") or mtid_create
    tr.check_ok(await session.call_tool("list_meeting_agenda_items", {"meeting_id": mtid}), "list agenda", "list_meeting_agenda_items")
    tr.check_ok(await session.call_tool("list_meeting_sections", {"meeting_id": mtid}), "list sections", "list_meeting_sections")

    ac = tr.check_ok(await session.call_tool("create_meeting_agenda_item", {
        "meeting_id": mtid, "item_type": "simple", "title": make_name("agenda"),
    }), "create agenda", "create_meeting_agenda_item")
    agid_create = extract_content(ac).get("id")

    gag = tr.check_ok(await session.call_tool("get_meeting_agenda_item_by_id", {"meeting_id": mtid, "id": agid_create}), "get agenda", "get_meeting_agenda_item_by_id")
    agid = extract_content(gag).get("id") or agid_create
    tr.check_ok(await session.call_tool("update_meeting_agenda_item", {"id": agid, "title": make_name("agenda-upd")}), "update agenda", "update_meeting_agenda_item")
    tr.check_ok(await session.call_tool("delete_meeting_agenda_item", {"id": agid}), "delete agenda", "delete_meeting_agenda_item")

    sc = tr.check_ok(await session.call_tool("create_meeting_section", {
        "meeting_id": mtid, "title": make_name("section"), "position": 1,
    }), "create section", "create_meeting_section")
    scid_create = extract_content(sc).get("id")

    gsec = tr.check_ok(await session.call_tool("get_meeting_section_by_id", {"meeting_id": mtid, "id": scid_create}), "get section", "get_meeting_section_by_id")
    scid = extract_content(gsec).get("id") or scid_create
    tr.check_ok(await session.call_tool("update_meeting_section", {"id": scid, "title": make_name("section-upd")}), "update section", "update_meeting_section")
    tr.check_ok(await session.call_tool("delete_meeting_section", {"id": scid}), "delete section", "delete_meeting_section")

    tr.check_ok(await session.call_tool("update_meeting", {"id": mtid, "title": mn + "-upd"}), "update", "update_meeting")
    tr.check_ok(await session.call_tool("delete_meeting", {"id": mtid}), "delete", "delete_meeting")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_meeting_by_id", {"id": mtid}), "verify-delete", "get_meeting_by_id")

    # ────────── NEWS CRUD ──────────
    nn = make_name("news")
    r = tr.check_ok(await session.call_tool("create_news", {
        "title": nn, "project_id": persistent_project_id,
    }), "create", "create_news")
    nid_create = extract_content(r).get("id")

    tr.check_ok(await session.call_tool("list_news", {}), "list", "list_news")
    gnw = tr.check_ok(await session.call_tool("get_news_by_id", {"id": nid_create}), "get", "get_news_by_id")
    nid = extract_content(gnw).get("id") or nid_create
    tr.check_ok(await session.call_tool("update_news", {"id": nid, "title": nn + "-upd"}), "update", "update_news")
    tr.check_ok(await session.call_tool("delete_news", {"id": nid}), "delete", "delete_news")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_news_by_id", {"id": nid}), "verify-delete", "get_news_by_id")

    # ────────── GRID CRUD ──────────
    gn = make_name("grid")
    scope_href = f"/projects/{persistent_project_id}/boards"
    r = tr.check_ok(await session.call_tool("create_grid", {
        "page": gn, "row_count": 3, "column_count": 2, "scope_href": scope_href,
    }), "create", "create_grid")
    grid_create_id = extract_content(r).get("id")

    tr.check_ok(await session.call_tool("list_grids", {}), "list", "list_grids")
    ggr = tr.check_ok(await session.call_tool("get_grid_by_id", {"id": grid_create_id}), "get", "get_grid_by_id")
    grid_id = extract_content(ggr).get("id") or grid_create_id
    tr.check_ok(await session.call_tool("update_grid", {"id": grid_id}), "update", "update_grid")
    tr.check_ok(await session.call_tool("delete_grid", {"id": grid_id}), "delete", "delete_grid")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_grid_by_id", {"id": grid_id}), "verify-delete", "get_grid_by_id")

    # ────────── TIME ENTRY CRUD ──────────
    ten = make_name("te")
    te_wp_r = tr.check_ok(await session.call_tool("create_work_package", {
        "subject": ten, "project_id": persistent_project_id,
        "type_id": type_id, "priority_id": priority_id, "status_id": status_id,
    }), "create te wp", "create_work_package")
    te_wpid_create = extract_content(te_wp_r).get("id")
    gtewp = tr.check_ok(await session.call_tool("get_work_package_by_id", {"id": te_wpid_create}), "get te wp", "get_work_package_by_id")
    te_wpid = extract_content(gtewp).get("id") or te_wpid_create

    te = tr.check_ok(await session.call_tool("create_time_entry", {
        "project_id": persistent_project_id, "work_package_id": te_wpid,
        "hours": "PT2H", "spent_on": "2026-06-27", "comment": ten,
    }), "create", "create_time_entry")
    teid_create = extract_content(te).get("id")

    gte = tr.check_ok(await session.call_tool("get_time_entry_by_id", {"id": teid_create}), "get", "get_time_entry_by_id")
    teid = extract_content(gte).get("id") or teid_create
    tr.check_ok(await session.call_tool("update_time_entry", {"id": teid, "hours": "PT4H"}), "update", "update_time_entry")
    tr.check_ok(await session.call_tool("delete_time_entry", {"id": teid}), "delete", "delete_time_entry")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_time_entry_by_id", {"id": teid}), "verify-delete", "get_time_entry_by_id")

    tr.check_ok(await session.call_tool("list_time_entries", {}), "list", "list_time_entries")
    tr.check_ok(await session.call_tool("delete_work_package", {"id": te_wpid}), "delete te wp", "delete_work_package")

    # ────────── RECURRING MEETING CRUD ──────────
    rmn = make_name("rm")
    rm_start = (datetime.now(timezone.utc) + timedelta(days=30)).replace(hour=10, minute=0, second=0, microsecond=0)
    rm_end = rm_start + timedelta(hours=1)
    r = tr.check_ok(await session.call_tool("create_recurring_meeting", {
        "project_id": persistent_project_id, "title": rmn, "frequency": "weekly",
        "start_time": rm_start.isoformat(), "end_time": rm_end.isoformat(),
    }), "create", "create_recurring_meeting")
    rmid_create = extract_content(r).get("id")

    tr.check_ok(await session.call_tool("list_recurring_meetings", {}), "list", "list_recurring_meetings")
    grm = tr.check_ok(await session.call_tool("get_recurring_meeting_by_id", {"id": rmid_create}), "get", "get_recurring_meeting_by_id")
    rmid = extract_content(grm).get("id") or rmid_create
    tr.check_ok(await session.call_tool("update_recurring_meeting", {"id": rmid, "title": rmn + "-upd"}), "update", "update_recurring_meeting")
    tr.check_ok(await session.call_tool("delete_recurring_meeting", {"id": rmid}), "delete", "delete_recurring_meeting")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_recurring_meeting_by_id", {"id": rmid}), "verify-delete", "get_recurring_meeting_by_id")

    # ────────── CLEANUP ──────────
    tr.check_ok(await session.call_tool("delete_project", {"id": persistent_project_id}), "delete base project", "delete_project")
    await asyncio.sleep(0.3)
    tr.check_verdel(await session.call_tool("get_project_by_id", {"id": persistent_project_id}), "verify base deleted", "get_project_by_id")

    # ══════════════════════════════════════════════════════════════════
    # Phase 5: Leak Detection
    # ══════════════════════════════════════════════════════════════════
    tr.print_phase("Phase 5 — Leak Detection")

    async def fetch_items(tool: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        result = await session.call_tool(tool, params or {})
        if is_error(result):
            return []
        return [item for item in get_list_items(extract_content(result))
                if isinstance(item, dict)]

    leaks: list[dict[str, Any]] = []

    def add_leak(entity: str, item_id: Any, detail: str,
                 delete_tool: str | None, delete_args: dict[str, Any],
                 parent_id: Any = None, parent_delete_tool: str | None = None) -> None:
        leaks.append({
            "entity": entity,
            "item_id": item_id,
            "detail": detail,
            "delete_tool": delete_tool,
            "delete_args": delete_args,
            "parent_id": parent_id,
            "parent_delete_tool": parent_delete_tool,
        })

    for cfg in LEAK_SCAN_CONFIG:
        kind = cfg.get("kind", "global")
        if kind == "global":
            items = await fetch_items(cfg["list_tool"], {"page_size": 100})
            for item in items:
                values = [nested_value(item, field) for field in cfg["match_fields"]]
                if any(contains_artifact(value) for value in values):
                    add_leak(cfg["entity"], item.get("id"),
                             f"{cfg['match_fields']}={values}",
                             cfg["delete_tool"], {"id": item.get("id")})
        elif kind == "child":
            parents = await fetch_items(cfg["parent_tool"], {"page_size": 100})
            for parent in parents:
                parent_id = parent.get("id")
                params = dict(cfg.get("params") or {})
                params[cfg["parent_param"]] = parent_id
                children = await fetch_items(cfg["list_tool"], params)
                for child in children:
                    matched = bool(cfg.get("match_parent_artifact")
                                   and contains_artifact(parent))
                    values = [nested_value(child, field)
                              for field in cfg.get("match_fields", [])]
                    if any(contains_artifact(value) for value in values):
                        matched = True
                    if not matched:
                        continue
                    child_id = child.get("id")
                    detail = (f"{cfg.get('match_fields')}={values}"
                              if values else f"parent_id={parent_id}")
                    add_leak(cfg["entity"], child_id, detail,
                             cfg.get("delete_tool"),
                             {"id": child_id} if cfg.get("delete_tool") else {},
                             parent_id=parent_id,
                             parent_delete_tool=cfg.get("parent_delete_tool"))
        elif kind == "grandchild":
            parents = await fetch_items(cfg["parent_tool"], {"page_size": 100})
            for parent in parents:
                if not contains_artifact(parent):
                    continue
                parent_id = parent.get("id")
                mids = await fetch_items(cfg["mid_tool"], {
                    cfg["mid_param"]: parent_id, "page_size": 100,
                })
                for mid in mids:
                    children = await fetch_items(cfg["list_tool"], {
                        cfg["mid_param_out"]: mid.get("id"),
                    })
                    for child in children:
                        add_leak(cfg["entity"], child.get("id"),
                                 f"parent_id={parent_id} mid_id={mid.get('id')}",
                                 None, {}, parent_id=parent_id,
                                 parent_delete_tool=cfg.get("parent_delete_tool"))

    cleaned: set[tuple[str, str]] = set()
    for leak in leaks:
        entity = leak["entity"]
        item_id = leak["item_id"]
        print(f"  LEAK DETECTED: {entity} id={item_id} {leak['detail']}")
        tr.f(f"LEAK {entity} id={item_id}", "leak_scan", leak["detail"])
        delete_tool = leak["delete_tool"]
        delete_args = dict(leak["delete_args"])
        if delete_tool is None and leak.get("parent_delete_tool"):
            delete_tool = leak["parent_delete_tool"]
            delete_args = {"id": leak.get("parent_id")}
        if delete_tool:
            key = (delete_tool, str(delete_args.get("id")))
            if key not in cleaned:
                cleaned.add(key)
                tr.check_ok(
                    await session.call_tool(delete_tool, delete_args),
                    f"cleanup {entity} id={item_id}", delete_tool,
                )

    if not leaks:
        tr.p("Leak Detection", "leak_scan")

    # Report
    tr.report()
    await session.close()

    if tr.failed:
        sys.exit(1)


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
