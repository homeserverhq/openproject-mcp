"""Pagination envelope, loop termination and post-delete list exclusion contracts."""

from __future__ import annotations

from ..expect import collection, find_items, require
from ..harness import Scenario, scenario
from ._helpers import make_project, make_work_package, reference_meta

PAGINATION_TOOLS = [
    "list_projects", "list_statuses", "list_work_packages",
    "create_project", "delete_project", "create_work_package",
    "delete_work_package", "list_types", "list_priorities", "list_users",
]


@scenario("pagination", "collection_envelope_loop_and_delete_exclusion",
          tools=PAGINATION_TOOLS)
def collection_envelope_loop_and_delete_exclusion(sc: Scenario) -> None:
    first_call = sc.call("list projects first page", "list_projects", {
        "page_size": 2, "offset": 1,
    })
    env = collection(first_call)
    for key in ("total", "count", "pageSize", "offset"):
        require(key in env,
                f"list_projects collection missing envelope key {key!r}: {sorted(env)}")
    total = int(env["total"])
    count = int(env["count"])
    page_size = int(env["pageSize"])
    offset = int(env["offset"])
    first_items = find_items(first_call)
    require(total >= count >= 0, f"invalid total/count envelope: {env}")
    require(page_size == 2, f"expected pageSize=2, got {page_size}")
    require(offset == 1, f"expected offset=1, got {offset}")
    require(count == len(first_items),
            f"count={count} does not match elements={len(first_items)}")
    require(count <= page_size,
            f"count={count} exceeds pageSize={page_size}")

    second_call = sc.call("list projects second page", "list_projects", {
        "page_size": 2, "offset": 2,
    })
    env2 = collection(second_call)
    second_items = find_items(second_call)
    require(int(env2.get("pageSize", -1)) == 2,
            f"second page pageSize mismatch: {env2}")
    require(int(env2.get("offset", -1)) == 2,
            f"second page offset mismatch: {env2}")
    require(int(env2.get("total", -1)) == total,
            f"total changed across pages: {total} vs {env2.get('total')}")
    require(int(env2.get("count", -1)) == len(second_items),
            f"second page count mismatch: {env2.get('count')} vs {len(second_items)}")
    require(int(env2.get("count", 99)) <= 2,
            f"second page count exceeds pageSize: {env2.get('count')}")

    seen_ids: list[str] = []
    page = 1
    pages = 0
    total_items: int | None = None
    loop_page_size = 5
    while True:
        call = sc.call(f"list work packages page {page}", "list_work_packages", {
            "page_size": loop_page_size, "offset": page,
        })
        page_env = collection(call)
        items = find_items(call)
        require(int(page_env.get("pageSize", -1)) == loop_page_size,
                f"work packages page {page} pageSize mismatch: {page_env}")
        require(int(page_env.get("offset", -1)) == page,
                f"work packages page {page} offset mismatch: {page_env}")
        require(int(page_env.get("count", -1)) == len(items),
                f"work packages page {page} count mismatch: {page_env}")
        require(int(page_env.get("count", loop_page_size + 1)) <= loop_page_size,
                f"work packages page {page} count exceeds pageSize: {page_env}")
        if total_items is None:
            total_items = int(page_env["total"])
            require(total_items > loop_page_size,
                    f"expected multi-page work package collection, total={total_items}")
        else:
            require(int(page_env["total"]) == total_items,
                    f"work package total changed across pages: "
                    f"{total_items} vs {page_env['total']}")
        for item in items:
            seen_ids.append(str(item.get("id")))
        pages += 1
        require(pages <= total_items + 2,
                f"pagination loop did not terminate: pages={pages} "
                f"total={total_items}")
        if len(seen_ids) >= total_items or not items:
            break
        page += 1
    require(len(seen_ids) == total_items,
            f"multi-page loop collected {len(seen_ids)} of {total_items} items")
    require(pages >= 2, f"expected multi-page loop, got {pages} page(s)")
    require(len(set(seen_ids)) == len(seen_ids),
            f"pagination loop returned duplicate ids: {seen_ids}")

    meta = reference_meta(sc)
    project_id = make_project(sc, "pagination-project")
    wp_id = make_work_package(sc, project_id, meta, "pagination-wp")
    before = sc.call("list work packages before delete", "list_work_packages", {
        "page_size": 100, "project_id": int(project_id),
    })
    require(any(str(item.get("id")) == wp_id for item in find_items(before)),
            "created work package missing from list before delete")
    sc.call("delete pagination work package", "delete_work_package", {
        "id": int(wp_id),
    })
    after = sc.call("list work packages after delete", "list_work_packages", {
        "page_size": 100, "project_id": int(project_id),
    })
    require(all(str(item.get("id")) != wp_id for item in find_items(after)),
            "deleted work package still appears in list after delete")
