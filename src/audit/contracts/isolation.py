"""Visibility and credential-isolation contract."""

from __future__ import annotations

import time

from ..expect import as_dict, find_items, require
from ..harness import Scenario, scenario
from ._helpers import make_user

ISOLATION_TOOLS = [
    "health_check", "list_projects", "get_project_by_id", "create_user",
    "delete_user", "list_users", "get_user_by_id",
]


@scenario("isolation", "credential_isolation_and_disposable_user", tools=ISOLATION_TOOLS)
def credential_isolation_and_disposable_user(sc: Scenario) -> None:
    health = as_dict(sc.call("health check", "health_check", {}))
    require(health.get("status") == "ok", f"health_check returned {health}")

    projects = sc.call("list projects as admin", "list_projects", {"page_size": 10})
    items = find_items(projects)
    require(bool(items), "list_projects returned no projects")
    project_id = int(items[0]["id"])
    sc.call("get project as admin", "get_project_by_id", {"id": project_id})

    user_id, login = make_user(sc, "isolation-user")
    require(bool(as_dict(sc.call("get disposable user", "get_user_by_id", {
        "id": int(user_id),
    }))), "get_user_by_id returned empty")
    filtered = sc.call("list users by login", "list_users", {
        "page_size": 50,
        "filters": {"conditions": [{
            "field": "login", "operator": "contains", "values": [login],
        }]},
    })
    require(any(str(u.get("id")) == user_id for u in find_items(filtered)),
            "list_users login filter did not include disposable user")
    sc.call("delete disposable user", "delete_user", {"id": int(user_id)})
    time.sleep(1.5)
    sc.expect_error("get deleted disposable user", "get_user_by_id", {
        "id": int(user_id),
    }, contains=("404", "not found", "does not exist"))

    sc.expect_error("invalid token denied", "list_projects", {"page_size": 5},
                    contains=("401", "Unauthenticated", "credentials", "not authorized", "403"),
                    account="invalid")
    sc.expect_error("invalid token denied on get project", "get_project_by_id", {
        "id": project_id,
    }, contains=("401", "Unauthenticated", "credentials", "not authorized", "403"),
                    account="invalid")
    sc.expect_error("missing token denied", "list_projects", {"page_size": 5},
                    contains=("Missing OpenProject API token", "401", "Unauthenticated",
                              "credentials"),
                    account="anonymous")

    sc.skip(
        "cross-user data isolation",
        "",
        "OpenProject REST API does not expose programmatic API-token minting for a second "
        "user; a disposable second user is created/removed and credential denial with an "
        "invalid/missing token is verified instead.",
    )
