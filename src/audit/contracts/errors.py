"""Error behaviour and pagination-bound contracts."""

from __future__ import annotations

from ..harness import Scenario, scenario

ERROR_TOOLS = [
    "list_statuses", "list_work_packages", "list_projects",
    "get_work_package_by_id", "get_project_by_id", "get_status_by_id",
    "get_attachment_by_id", "delete_project", "delete_work_package",
    "update_document", "list_principals",
]


@scenario("errors", "errors_and_pagination_bounds", tools=ERROR_TOOLS)
def errors_and_pagination_bounds(sc: Scenario) -> None:
    missing = 999999999
    sc.allow(str(missing))
    sc.expect_error("get missing work package", "get_work_package_by_id", {
        "id": missing,
    }, contains=("404", "not found", "does not exist"))
    sc.expect_error("get missing project", "get_project_by_id", {
        "id": missing,
    }, contains=("404", "not found", "does not exist"))
    sc.expect_error("get missing status", "get_status_by_id", {
        "id": missing,
    }, contains=("404", "not found", "does not exist"))
    sc.expect_error("get missing attachment", "get_attachment_by_id", {
        "id": missing,
    }, contains=("404", "not found", "does not exist"))
    sc.expect_error("delete missing project", "delete_project", {
        "id": missing,
    }, contains=("404", "not found", "does not exist"))
    sc.expect_error("delete missing work package", "delete_work_package", {
        "id": missing,
    }, contains=("404", "not found", "does not exist"))
    sc.expect_error("update missing document", "update_document", {
        "id": missing, "title": "missing",
    }, contains=("404", "not found", "does not exist"))

    sc.expect_error("reject page_size zero", "list_statuses", {
        "page_size": 0, "offset": 1,
    }, contains=("page_size must be", "between 1 and 100"))
    sc.expect_error("reject page_size above max", "list_statuses", {
        "page_size": 101, "offset": 1,
    }, contains=("page_size must be", "between 1 and 100"))
    sc.expect_error("reject offset zero", "list_work_packages", {
        "page_size": 20, "offset": 0,
    }, contains=("offset must be", ">= 1"))
    sc.expect_error("reject negative page_size on principals", "list_principals", {
        "page_size": -1, "offset": 1,
    }, contains=("page_size must be", "between 1 and 100"))
