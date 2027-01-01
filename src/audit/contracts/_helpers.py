"""Shared fixture helpers for audit contracts (not a contract module)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from ..expect import find_items, first_id
from ..harness import Scenario


def future_datetime(days: int = 30, hour: int = 10) -> dt.datetime:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).replace(
        hour=hour, minute=0, second=0, microsecond=0
    )


def iso_future(days: int = 30, hour: int = 10, offset_hours: int = 0) -> str:
    base = future_datetime(days=days, hour=hour)
    tz = dt.timezone(dt.timedelta(hours=offset_hours))
    return base.astimezone(tz).isoformat()


def lookup_id(sc: Scenario, label: str, tool: str, args: dict[str, Any] | None = None) -> str:
    return first_id(sc.call(label, tool, args or {}))


def reference_meta(sc: Scenario) -> dict[str, Any]:
    type_id = lookup_id(sc, "reference types", "list_types", {"page_size": 50})
    status_id = lookup_id(sc, "reference statuses", "list_statuses", {"page_size": 50})
    priority_id = lookup_id(sc, "reference priorities", "list_priorities", {"page_size": 50})
    role_id = lookup_id(sc, "reference roles", "list_roles", {"page_size": 50})
    user_id = lookup_id(sc, "reference users", "list_users", {"page_size": 50})
    return {
        "type_id": type_id,
        "status_id": status_id,
        "priority_id": priority_id,
        "role_id": role_id,
        "user_id": user_id,
    }


def make_project(sc: Scenario, suffix: str = "project") -> str:
    name = sc.fixture(suffix)
    identifier = sc.identifier(suffix)
    call = sc.call(
        f"create {suffix}",
        "create_project",
        {
            "name": name,
            "identifier": identifier,
            "description": f"{name} description",
            "public": True,
            "active": True,
        },
    )
    project_id = first_id(call)
    sc.own(project_id)
    sc.cleanup("delete_project", {"id": project_id})
    return project_id


def make_user(sc: Scenario, suffix: str = "user") -> tuple[str, str]:
    login = sc.identifier(suffix)
    password = "Pw!" + uuid.uuid4().hex[:16] + "Aa1"
    call = sc.call(
        f"create {suffix}",
        "create_user",
        {
            "login": login,
            "first_name": "Audit",
            "last_name": "User",
            "email": f"{login}@example.test",
            "password": password,
            "language": "en",
            "admin": False,
        },
    )
    user_id = first_id(call)
    sc.own(user_id)
    sc.cleanup("delete_user", {"id": user_id})
    return user_id, login


def make_work_package(sc: Scenario, project_id: str, meta: dict[str, Any],
                      suffix: str = "wp", **extra: Any) -> str:
    subject = sc.fixture(suffix)
    args: dict[str, Any] = {
        "subject": subject,
        "project_id": int(project_id),
        "type_id": int(meta["type_id"]),
        "status_id": int(meta["status_id"]),
        "priority_id": int(meta["priority_id"]),
        "description": f"{subject} description",
    }
    args.update(extra)
    call = sc.call(f"create {suffix}", "create_work_package", args)
    wp_id = first_id(call)
    sc.own(wp_id)
    sc.cleanup("delete_work_package", {"id": int(wp_id)})
    return wp_id


def assignable_role_id(sc: Scenario) -> str:
    roles = sc.call("list roles", "list_roles", {"page_size": 50})
    for item in find_items(roles):
        if str(item.get("name", "")).lower() in ("member", "project admin", "reader"):
            return str(item["id"])
    return first_id(roles)


def expect_not_found_eventually(sc: Scenario, label: str, tool: str,
                                args: dict[str, Any], timeout: float = 12.0) -> None:
    import time
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        call = sc._call_client("primary").call(tool, args)
        sc.run.tools_called.add(tool)
        last = call
        if call.is_error:
            lowered = call.error.lower()
            if any(n in lowered for n in ("404", "not found", "does not exist")):
                sc._record(label, tool, "PASS", "", call.elapsed, args)
                return
        time.sleep(0.5)
    sc._record(label, tool, "FAIL",
               f"resource still present after {timeout}s: {last.error if last else ''}",
               0.0, args)


def admin_user_id(sc: Scenario) -> str:
    users = sc.call("list users for admin id", "list_users", {"page_size": 100})
    items = find_items(users)
    for item in items:
        if str(item.get("login", "")) == "admin" or item.get("admin") is True:
            return str(item["id"])
    if items:
        return str(items[0]["id"])
    raise AssertionError("list_users returned no users")
