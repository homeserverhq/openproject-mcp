"""News, documents, grids and notifications contracts."""

from __future__ import annotations

import time

from ..expect import as_dict, find_items, first_id, require
from ..harness import Scenario, scenario
from ._helpers import admin_user_id, make_project, make_work_package, reference_meta

CONTENT_TOOLS = [
    "list_news", "create_news", "get_news_by_id", "update_news",
    "delete_news", "list_documents", "get_document_by_id", "update_document",
    "list_grids", "create_grid", "get_grid_by_id", "update_grid",
    "delete_grid", "list_notifications", "get_notification_by_id",
    "create_project", "delete_project", "create_work_package",
    "delete_work_package", "list_types", "list_statuses", "list_priorities",
    "list_users",
]


@scenario("content", "news_documents_grids_notifications", tools=CONTENT_TOOLS)
def news_documents_grids_notifications(sc: Scenario) -> None:
    project_id = make_project(sc, "content-project")

    news_title = sc.fixture("news")
    news = sc.call("create news", "create_news", {
        "project_id": int(project_id),
        "title": news_title,
        "summary": "Audit summary",
        "description": "Audit description",
    })
    news_id = first_id(news)
    sc.own(news_id)
    sc.cleanup("delete_news", {"id": int(news_id)})
    require(bool(as_dict(sc.call("get news", "get_news_by_id", {"id": int(news_id)}))),
            "get_news_by_id returned empty")
    news_list = sc.call("list news", "list_news", {"page_size": 50})
    require(any(str(n.get("id")) == news_id for n in find_items(news_list)),
            "list_news did not include created news")
    sc.call("update news", "update_news", {
        "id": int(news_id), "title": news_title + "-upd",
    })
    sc.call("delete news", "delete_news", {"id": int(news_id)})
    sc.expect_error("get deleted news", "get_news_by_id", {"id": int(news_id)},
                    contains=("404", "not found", "does not exist"))

    documents = sc.call("list documents", "list_documents", {"page_size": 50})
    doc_items = find_items(documents)
    require(bool(doc_items), "list_documents returned no seeded document")
    doc_id = str(doc_items[0]["id"])
    sc.allow(doc_id)
    doc_default = as_dict(sc.call("get document", "get_document_by_id", {"id": int(doc_id)}))
    doc_full = as_dict(sc.call("get document full", "get_document_by_id", {
        "id": int(doc_id), "include_all_fields": True,
    }))
    original_title = doc_full.get("title") or doc_default.get("title")
    require(bool(original_title), "seeded document has no title")
    sc.call("update document no-op", "update_document", {
        "id": int(doc_id), "title": original_title,
    })
    after = as_dict(sc.call("get document after no-op", "get_document_by_id", {
        "id": int(doc_id), "include_all_fields": True,
    }))
    require(after.get("title") == original_title, "no-op update_document changed title")

    grid_page = sc.fixture("grid")
    grid = sc.call("create grid", "create_grid", {
        "page": grid_page,
        "row_count": 3,
        "column_count": 2,
        "scope_href": f"/projects/{project_id}/boards",
    })
    grid_id = first_id(grid)
    sc.own(grid_id)
    sc.cleanup("delete_grid", {"id": int(grid_id)})
    require(bool(as_dict(sc.call("get grid", "get_grid_by_id", {"id": int(grid_id)}))),
            "get_grid_by_id returned empty")
    grids = sc.call("list grids", "list_grids", {"page_size": 50})
    require(any(str(g.get("id")) == grid_id for g in find_items(grids)),
            "list_grids did not include created grid")
    sc.call("update grid with widgets", "update_grid", {
        "id": int(grid_id),
        "page": grid_page + "-upd",
        "row_count": 3,
        "widgets": [{
            "row": 1,
            "column": 1,
            "identifier": "work_package_query",
            "start_row": 1,
            "end_row": 2,
            "start_column": 1,
            "end_column": 2,
        }],
    })
    sc.call("delete grid", "delete_grid", {"id": int(grid_id)})
    sc.expect_error("get deleted grid", "get_grid_by_id", {"id": int(grid_id)},
                    contains=("404", "not found", "does not exist"))

    meta = reference_meta(sc)
    admin_id = admin_user_id(sc)
    mention_wp = make_work_package(
        sc, project_id, meta, "mention",
        description=f"Hey @user#{admin_id} audit mention check",
    )
    notification_id = ""
    for _ in range(15):
        listed = sc.call("list notifications filtered", "list_notifications", {
            "page_size": 50,
            "filters": {"conditions": [{
                "field": "reason", "operator": "equals", "values": ["mentioned"],
            }]},
        })
        items = find_items(listed)
        if items:
            notification_id = first_id(listed)
            break
        time.sleep(1)
    require(bool(notification_id), "no mention notification appeared for get_notification_by_id")
    require(bool(as_dict(sc.call("get notification", "get_notification_by_id", {
        "id": int(notification_id),
    }))), "get_notification_by_id returned empty")
    sc.call("delete mention work package", "delete_work_package", {
        "id": int(mention_wp),
    })
