"""Projection, aggregate-gate and public-URL contracts (Section 3G/3J/3L)."""

from __future__ import annotations

import os
from typing import Any

from ..expect import (
    as_dict,
    check_keys_subset,
    check_list_projection,
    find_items,
    first_id,
    require,
)
from ..harness import Scenario, scenario
from ._helpers import make_project, make_work_package, reference_meta

PROJECTION_TOOLS = [
    "create_project", "get_project_by_id", "list_projects", "delete_project",
    "create_work_package", "get_work_package_by_id", "update_work_package",
    "list_work_packages", "delete_work_package", "list_statuses",
    "get_attachment_by_id",
]


def _collect_urls(value: Any, key: str = "") -> list[str]:
    urls: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            urls.extend(_collect_urls(v, str(k)))
    elif isinstance(value, list):
        for item in value:
            urls.extend(_collect_urls(item, key))
    elif isinstance(value, str) and key in ("href", "downloadLocation"):
        urls.append(value)
    return urls


@scenario("projection", "projection_and_aggregate_gate", tools=PROJECTION_TOOLS)
def projection_and_aggregate_gate(sc: Scenario) -> None:
    meta = reference_meta(sc)
    project_id = make_project(sc, "projection-project")
    flag = os.getenv("ALLOW_ALL_AGGREGATE", "false").lower() in ("true", "1", "yes")

    wp_id = make_work_package(sc, project_id, meta, "projection-wp")
    default_wp = as_dict(sc.call("work package default", "get_work_package_by_id", {
        "id": int(wp_id),
    }))
    full_wp = as_dict(sc.call("work package full", "get_work_package_by_id", {
        "id": int(wp_id), "include_all_fields": True,
    }))
    check_keys_subset(default_wp, full_wp, "get_work_package_by_id")
    require(len(default_wp) < len(full_wp),
            "get_work_package_by_id include_all_fields=True returned no additional fields")

    list_default = sc.call("list work packages default", "list_work_packages", {
        "page_size": 50, "project_id": int(project_id),
    })
    list_full = sc.call("list work packages full", "list_work_packages", {
        "page_size": 50, "project_id": int(project_id), "include_all_fields": True,
    })
    check_list_projection(
        find_items(list_default), find_items(list_full), flag, "list_work_packages",
    )

    projects_default = sc.call("list projects default", "list_projects", {"page_size": 100})
    projects_full = sc.call("list projects full", "list_projects", {
        "page_size": 100, "include_all_fields": True,
    })
    check_list_projection(
        find_items(projects_default), find_items(projects_full), flag, "list_projects",
    )

    statuses_default = sc.call("list statuses default", "list_statuses", {"page_size": 50})
    statuses_full = sc.call("list statuses full", "list_statuses", {
        "page_size": 50, "include_all_fields": True,
    })
    check_list_projection(
        find_items(statuses_default), find_items(statuses_full), flag, "list_statuses",
    )

    created = as_dict(sc.call("create work package response", "create_work_package", {
        "subject": sc.fixture("projection-created"),
        "project_id": int(project_id),
        "type_id": int(meta["type_id"]),
        "status_id": int(meta["status_id"]),
        "priority_id": int(meta["priority_id"]),
    }))
    created_id = str(created.get("id") or "")
    require(bool(created_id), "create_work_package response missing id")
    sc.own(created_id)
    sc.cleanup("delete_work_package", {"id": int(created_id)})
    if flag:
        require(len(created) > len(default_wp),
                "create_work_package response was not expanded with ALLOW_ALL_AGGREGATE=true")
    else:
        require(set(created) <= set(default_wp),
                f"ALLOW_ALL_AGGREGATE=false but create_work_package response leaked fields "
                f"{sorted(set(created) - set(default_wp))}")

    updated = as_dict(sc.call("update work package response", "update_work_package", {
        "id": int(created_id),
        "subject": sc.fixture("projection-updated"),
        "lock_version": created.get("lockVersion", 0),
    }))
    require(bool(updated), "update_work_package response empty")
    if flag:
        require(len(updated) > len(default_wp),
                "update_work_package response was not expanded with ALLOW_ALL_AGGREGATE=true")
    else:
        require(set(updated) <= set(default_wp),
                f"ALLOW_ALL_AGGREGATE=false but update_work_package response leaked fields "
                f"{sorted(set(updated) - set(default_wp))}")

    # Public URL rewriting applies to response URLs including nested links.
    attachment = as_dict(sc.call("attachment for URL check", "get_attachment_by_id", {
        "id": 1, "include_all_fields": True,
    }))
    public_url = (
        os.getenv("OPENPROJECT_PUBLIC_URL") or os.getenv("OPENPROJECT_BASE_URL") or ""
    ).rstrip("/")
    require(bool(public_url), "OPENPROJECT_PUBLIC_URL / OPENPROJECT_BASE_URL not set")
    urls = _collect_urls(attachment)
    require(bool(urls), "attachment response had no URL fields to verify")
    bad = [u for u in urls if not u.startswith(public_url + "/")]
    require(not bad, f"returned URLs do not use public origin {public_url}: {bad[:5]}")

    sc.call("delete projection work package", "delete_work_package", {
        "id": int(created_id),
    })
