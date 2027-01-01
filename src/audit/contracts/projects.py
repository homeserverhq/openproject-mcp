"""Projects and versions contracts."""

from __future__ import annotations

import time

from ..expect import as_dict, find_items, first_id, require
from ..harness import Scenario, scenario
from ._helpers import expect_not_found_eventually, make_project

PROJECT_TOOLS = [
    "list_projects", "create_project", "get_project_by_id", "update_project",
    "delete_project", "copy_project", "get_job_status", "list_versions",
    "create_version", "get_version_by_id", "update_version", "delete_version",
]


@scenario("projects", "projects_and_versions", tools=PROJECT_TOOLS)
def projects_and_versions(sc: Scenario) -> None:
    project_id = make_project(sc, "projects-crud")
    project = as_dict(sc.call("get project", "get_project_by_id", {"id": int(project_id)}))
    require(str(project.get("id")) == project_id, "get_project_by_id id mismatch")
    lock_version = project.get("lockVersion", 0)

    listed = sc.call("list projects", "list_projects", {"page_size": 100, "offset": 1})
    require(any(str(p.get("id")) == project_id for p in find_items(listed)),
            "list_projects did not include created project")

    updated_name = sc.fixture("projects-crud-updated")
    sc.call("update project", "update_project", {
        "id": int(project_id),
        "name": updated_name,
        "description": "updated by audit",
        "lock_version": lock_version,
    })
    fetched = as_dict(sc.call("get updated project", "get_project_by_id", {"id": int(project_id)}))
    require(fetched.get("name") == updated_name, "update_project did not persist name")

    copy_name = sc.fixture("projects-crud-copy")
    copy_identifier = sc.identifier("copy")
    copy_call = sc.call("copy project", "copy_project", {
        "id": int(project_id), "name": copy_name, "identifier": copy_identifier,
    })
    job_id = str(as_dict(copy_call).get("jobId") or as_dict(copy_call).get("id") or "")
    require(bool(job_id), f"copy_project returned no jobId: {copy_call.data}")
    for _ in range(30):
        sc.call("poll copy job", "get_job_status", {"job_id": job_id})
        time.sleep(0.5)
        listed_now = sc.call("list projects for copy", "list_projects", {"page_size": 100})
        copy_item = next(
            (p for p in find_items(listed_now) if p.get("name") == copy_name), None
        )
        if copy_item:
            break
    else:
        raise AssertionError("copy_project did not produce a listed copy")
    copy_id = str(copy_item["id"])
    sc.own(copy_id)
    sc.cleanup("delete_project", {"id": int(copy_id)})
    sc.call("get copied project", "get_project_by_id", {"id": int(copy_id)})
    sc.call("delete copied project", "delete_project", {"id": int(copy_id)})
    expect_not_found_eventually(sc, "get deleted copied project", "get_project_by_id", {
        "id": int(copy_id),
    })

    sc.call("delete project", "delete_project", {"id": int(project_id)})
    expect_not_found_eventually(sc, "get deleted project", "get_project_by_id", {
        "id": int(project_id),
    })

    # Versions require a live project.
    version_project = make_project(sc, "versions-project")
    version_name = sc.fixture("version")
    created = sc.call("create version", "create_version", {
        "name": version_name,
        "project_id": int(version_project),
        "description": "audit version",
        "status": "open",
        "sharing": "none",
    })
    version_id = first_id(created)
    sc.own(version_id)
    sc.cleanup("delete_version", {"id": int(version_id)})
    versions = sc.call("list versions", "list_versions", {"page_size": 50})
    require(any(str(v.get("id")) == version_id for v in find_items(versions)),
            "list_versions did not include created version")
    fetched_version = as_dict(sc.call("get version", "get_version_by_id", {
        "id": int(version_id),
    }))
    require(fetched_version.get("name") == version_name, "get_version_by_id name mismatch")
    version_lock = fetched_version.get("lockVersion", 0)
    updated_version_name = version_name + "-upd"
    sc.call("update version", "update_version", {
        "id": int(version_id),
        "name": updated_version_name,
        "lock_version": version_lock,
    })
    refetched = as_dict(sc.call("get updated version", "get_version_by_id", {
        "id": int(version_id),
    }))
    require(refetched.get("name") == updated_version_name,
            "update_version did not persist name")
    sc.call("delete version", "delete_version", {"id": int(version_id)})
    sc.expect_error("get deleted version", "get_version_by_id", {
        "id": int(version_id),
    }, contains=("404", "not found", "does not exist"))
