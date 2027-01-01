"""Reference/read-only domain contracts."""

from __future__ import annotations

from ..expect import as_dict, find_items, first_id, require
from ..harness import Scenario, scenario

REFERENCE_TOOLS = [
    "list_statuses", "get_status_by_id", "list_types", "get_type_by_id",
    "list_priorities", "get_priority_by_id", "list_roles", "get_role_by_id",
    "list_principals", "get_principal_by_id", "get_category_by_id",
    "list_project_categories", "get_wiki_page_by_id", "get_budget_by_id",
    "list_project_budgets", "get_cost_type_by_id", "list_days",
    "list_non_working_days", "get_non_working_day_by_date", "list_week_days",
    "get_week_day_by_number", "get_attachment_by_id", "health_check",
    "list_projects",
]


@scenario("reference", "reference_reads_and_pagination", tools=REFERENCE_TOOLS)
def reference_reads_and_pagination(sc: Scenario) -> None:
    status_id = first_id(sc.call("list statuses", "list_statuses", {"page_size": 50}))
    status = as_dict(sc.call("get status", "get_status_by_id", {"id": int(status_id)}))
    require(str(status.get("id")) == status_id, "get_status_by_id returned a different id")

    type_id = first_id(sc.call("list types", "list_types", {"page_size": 50}))
    type_data = as_dict(sc.call("get type", "get_type_by_id", {"id": int(type_id)}))
    require(str(type_data.get("id")) == type_id, "get_type_by_id returned a different id")

    priority_id = first_id(sc.call("list priorities", "list_priorities", {"page_size": 50}))
    priority = as_dict(sc.call("get priority", "get_priority_by_id", {"id": int(priority_id)}))
    require(str(priority.get("id")) == priority_id, "get_priority_by_id returned a different id")

    role_id = first_id(sc.call("list roles", "list_roles", {"page_size": 50}))
    role = as_dict(sc.call("get role", "get_role_by_id", {"id": int(role_id)}))
    require(str(role.get("id")) == role_id, "get_role_by_id returned a different id")

    principals = sc.call("list principals with filters", "list_principals", {
        "page_size": 50,
        "filters": {"conditions": [{
            "field": "type", "operator": "equals", "values": ["User"],
        }]},
    })
    principal_id = first_id(principals)
    principal = as_dict(sc.call("get principal", "get_principal_by_id", {"id": int(principal_id)}))
    require(str(principal.get("id")) == principal_id, "get_principal_by_id id mismatch")

    projects = sc.call("list projects for reference ids", "list_projects", {"page_size": 100})
    project_items = find_items(projects)
    require(bool(project_items), "list_projects returned no projects")
    demo = next(
        (p for p in project_items if p.get("identifier") == "demo-project"),
        project_items[0],
    )
    project_id = int(demo["id"])

    categories = sc.call("list project categories", "list_project_categories", {
        "project_id": project_id, "page_size": 50,
    })
    category_id = first_id(categories)
    category = as_dict(sc.call("get category", "get_category_by_id", {"id": int(category_id)}))
    require(str(category.get("id")) == category_id, "get_category_by_id id mismatch")

    budgets = sc.call("list project budgets", "list_project_budgets", {
        "project_id": project_id, "page_size": 50,
    })
    budget_id = first_id(budgets)
    budget = as_dict(sc.call("get budget", "get_budget_by_id", {"id": int(budget_id)}))
    require(str(budget.get("id")) == budget_id, "get_budget_by_id id mismatch")

    wiki = as_dict(sc.call("get wiki page", "get_wiki_page_by_id", {"id": 1}))
    require(bool(wiki.get("title")), "get_wiki_page_by_id returned no title")
    attachment = as_dict(sc.call("get attachment", "get_attachment_by_id", {"id": 1}))
    require(bool(attachment.get("fileName")), "get_attachment_by_id returned no fileName")
    cost_type = as_dict(sc.call("get cost type", "get_cost_type_by_id", {"id": 1}))
    require(bool(cost_type.get("name")), "get_cost_type_by_id returned no name")

    days = sc.call("list days", "list_days", {
        "page_size": 50, "date_from": "2026-06-01", "date_to": "2026-06-30",
    })
    require(bool(find_items(days)), "list_days returned no working days")
    week_days = sc.call("list week days", "list_week_days", {"page_size": 20})
    require(len(find_items(week_days)) == 7, "list_week_days must return seven days")
    monday = as_dict(sc.call("get week day monday", "get_week_day_by_number", {"day": "monday"}))
    require(str(monday.get("day")) in ("1", "Monday", "monday"),
            f"unexpected week day payload: {monday}")

    nwd_list = sc.call("list non working days", "list_non_working_days", {
        "date_from": "2026-01-01", "date_to": "2027-12-31", "page_size": 50,
    })
    require(bool(find_items(nwd_list)), "list_non_working_days returned no seeded non-working day")
    nwd = as_dict(sc.call("get non working day", "get_non_working_day_by_date", {
        "date": "2026-12-31",
    }))
    require(str(nwd.get("date")) == "2026-12-31", "get_non_working_day_by_date date mismatch")

    health = as_dict(sc.call("health check", "health_check", {}))
    require(health.get("status") == "ok", f"health_check returned {health}")
