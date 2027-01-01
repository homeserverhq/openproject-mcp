"""Users, groups and memberships contracts."""

from __future__ import annotations

import time

from ..expect import as_dict, find_items, first_id, require
from ..harness import Scenario, scenario
from ._helpers import assignable_role_id, make_project, make_user

USER_TOOLS = [
    "list_users", "get_user_by_id", "create_user", "update_user",
    "delete_user", "list_groups", "get_group_by_id", "create_group",
    "update_group", "delete_group", "list_memberships", "create_membership",
    "get_membership_by_id", "update_membership", "delete_membership",
    "list_principals", "list_roles", "create_project", "delete_project",
]


@scenario("users", "users_groups_memberships", tools=USER_TOOLS)
def users_groups_memberships(sc: Scenario) -> None:
    project_id = make_project(sc, "users-project")
    role_id = assignable_role_id(sc)

    user_id, login = make_user(sc, "user")
    user = as_dict(sc.call("get user", "get_user_by_id", {"id": int(user_id)}))
    require(str(user.get("login")) == login, "get_user_by_id login mismatch")

    filtered_users = sc.call("list users with filters", "list_users", {
        "page_size": 50,
        "filters": {"conditions": [{
            "field": "status", "operator": "equals", "values": ["active"],
        }]},
    })
    require(any(str(u.get("id")) == user_id for u in find_items(filtered_users)),
            "list_users filter did not include created user")

    sc.call("update user", "update_user", {
        "id": int(user_id), "first_name": "Audited", "last_name": "Person",
    })
    fetched = as_dict(sc.call("get updated user", "get_user_by_id", {"id": int(user_id)}))
    require(fetched.get("firstName") == "Audited", "update_user did not persist firstName")

    principals = sc.call("list principals with filters", "list_principals", {
        "page_size": 50,
        "filters": {"conditions": [{
            "field": "type", "operator": "equals", "values": ["User"],
        }]},
    })
    require(any(str(p.get("id")) == user_id for p in find_items(principals)),
            "list_principals filter did not include created user")

    group_name = sc.fixture("group")
    group = sc.call("create group", "create_group", {
        "name": group_name, "member_ids": [int(user_id)],
    })
    group_id = first_id(group)
    sc.own(group_id)
    sc.cleanup("delete_group", {"id": int(group_id)})
    require(bool(as_dict(sc.call("get group", "get_group_by_id", {"id": int(group_id)}))),
            "get_group_by_id returned empty")
    sc.call("update group", "update_group", {
        "id": int(group_id), "name": group_name + "-upd",
    })
    groups = sc.call("list groups", "list_groups", {"page_size": 50})
    require(any(str(g.get("id")) == group_id for g in find_items(groups)),
            "list_groups did not include created group")

    membership = sc.call("create membership", "create_membership", {
        "project_id": int(project_id),
        "principal_id": int(group_id),
        "role_ids": [int(role_id)],
    })
    membership_id = first_id(membership)
    sc.own(membership_id)
    sc.cleanup("delete_membership", {"id": int(membership_id)})
    require(bool(as_dict(sc.call("get membership", "get_membership_by_id", {
        "id": int(membership_id),
    }))), "get_membership_by_id returned empty")
    memberships = sc.call("list memberships", "list_memberships", {
        "page_size": 50, "project_id": int(project_id),
    })
    require(any(str(m.get("id")) == membership_id for m in find_items(memberships)),
            "list_memberships did not include created membership")
    sc.call("update membership", "update_membership", {
        "id": int(membership_id), "role_ids": [int(role_id)],
    })
    sc.call("delete membership", "delete_membership", {"id": int(membership_id)})
    sc.expect_error("get deleted membership", "get_membership_by_id", {
        "id": int(membership_id),
    }, contains=("404", "not found", "does not exist"))

    sc.call("delete group", "delete_group", {"id": int(group_id)})
    sc.expect_error("get deleted group", "get_group_by_id", {"id": int(group_id)},
                    contains=("404", "not found", "does not exist"))

    sc.call("delete user", "delete_user", {"id": int(user_id)})
    time.sleep(1.5)
    sc.expect_error("get deleted user", "get_user_by_id", {"id": int(user_id)},
                    contains=("404", "not found", "does not exist"))
