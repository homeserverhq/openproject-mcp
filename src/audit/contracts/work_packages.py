"""Work package, relation, watcher, emoji, reminder and time-entry contracts."""

from __future__ import annotations

from ..expect import as_dict, find_items, first_id, require
from ..harness import Scenario, scenario
from ._helpers import (
    iso_future,
    make_project,
    make_user,
    make_work_package,
    reference_meta,
)

WORK_PACKAGE_TOOLS = [
    "list_work_packages", "create_work_package", "get_work_package_by_id",
    "update_work_package", "delete_work_package",
    "get_work_package_activities", "add_work_package_comment",
    "get_work_package_relations", "create_work_package_relation",
    "get_work_package_watchers", "add_work_package_watcher",
    "remove_work_package_watcher", "list_work_package_attachments",
    "list_emoji_reactions", "toggle_emoji_reaction", "create_reminder",
    "list_reminders", "update_reminder", "delete_reminder",
    "list_time_entries", "create_time_entry", "get_time_entry_by_id",
    "update_time_entry", "delete_time_entry", "list_types", "list_statuses",
    "list_priorities", "list_roles", "list_users", "create_user",
    "delete_user", "create_project", "delete_project",
]


@scenario("work_packages", "work_package_crud_and_related", tools=WORK_PACKAGE_TOOLS)
def work_package_crud_and_related(sc: Scenario) -> None:
    meta = reference_meta(sc)
    project_id = make_project(sc, "wp-project")
    wp_id = make_work_package(sc, project_id, meta, "wp-one")
    wp2_id = make_work_package(sc, project_id, meta, "wp-two")

    fetched = as_dict(sc.call("get work package", "get_work_package_by_id", {
        "id": int(wp_id),
    }))
    require(str(fetched.get("id")) == wp_id, "get_work_package_by_id id mismatch")
    lock = fetched.get("lockVersion", 0)

    listed = sc.call("list work packages", "list_work_packages", {
        "page_size": 50, "project_id": int(project_id),
    })
    require(any(str(w.get("id")) == wp_id for w in find_items(listed)),
            "list_work_packages did not include created work package")

    updated_subject = sc.fixture("wp-one-updated")
    sc.call("update work package", "update_work_package", {
        "id": int(wp_id), "subject": updated_subject, "description": "audit update",
        "lock_version": lock,
    })
    refetched = as_dict(sc.call("get updated work package", "get_work_package_by_id", {
        "id": int(wp_id),
    }))
    require(refetched.get("subject") == updated_subject,
            "update_work_package did not persist subject")

    sc.call("add work package comment", "add_work_package_comment", {
        "id": int(wp_id), "comment": sc.fixture("comment"),
    })
    activities = sc.call("get work package activities", "get_work_package_activities", {
        "id": int(wp_id), "page_size": 50,
    })
    activity_id = first_id(activities)
    sc.own(activity_id)
    sc.call("toggle emoji reaction", "toggle_emoji_reaction", {
        "activity_id": int(activity_id), "reaction": "thumbs_up",
    })
    reactions = sc.call("list emoji reactions", "list_emoji_reactions", {
        "activity_id": int(activity_id),
    })
    require(bool(find_items(reactions)), "list_emoji_reactions returned no reactions")

    relation = sc.call("create work package relation", "create_work_package_relation", {
        "id": int(wp_id), "target_id": int(wp2_id), "relation_type": "relates",
    })
    require(bool(relation.data), "create_work_package_relation returned empty")
    relations = sc.call("get work package relations", "get_work_package_relations", {
        "id": int(wp_id),
    })
    require(bool(relations.data), "get_work_package_relations returned empty")
    sc.call("delete related work package", "delete_work_package", {"id": int(wp2_id)})
    sc.expect_error("get deleted related work package", "get_work_package_by_id", {
        "id": int(wp2_id),
    }, contains=("404", "not found", "does not exist"))

    sc.call("list work package attachments", "list_work_package_attachments", {
        "id": int(wp_id),
    })

    watcher_user_id, _ = make_user(sc, "wp-watcher")
    sc.call("add work package watcher", "add_work_package_watcher", {
        "id": int(wp_id), "user_id": int(watcher_user_id),
    })
    watchers = sc.call("get work package watchers", "get_work_package_watchers", {
        "id": int(wp_id),
    })
    require(bool(watchers.data), "get_work_package_watchers returned empty")
    sc.call("remove work package watcher", "remove_work_package_watcher", {
        "id": int(wp_id), "user_id": int(watcher_user_id),
    })
    sc.call("delete watcher user", "delete_user", {"id": int(watcher_user_id)})

    reminder = sc.call("create reminder", "create_reminder", {
        "work_package_id": int(wp_id),
        "remind_at": iso_future(days=5, hour=9, offset_hours=-4),
        "note_text": sc.fixture("reminder"),
    })
    reminder_id = first_id(reminder)
    sc.own(reminder_id)
    sc.cleanup("delete_reminder", {"id": int(reminder_id)})
    reminders = sc.call("list reminders", "list_reminders", {"page_size": 50})
    require(any(str(r.get("id")) == reminder_id for r in find_items(reminders)),
            "list_reminders did not include created reminder")
    updated_reminder_note = sc.fixture("reminder-updated")
    sc.call("update reminder", "update_reminder", {
        "id": int(reminder_id),
        "work_package_id": int(wp_id),
        "minutes_before": 15,
        "note_text": updated_reminder_note,
    })
    reminder_after = sc.call("re-read reminder after update", "list_reminders", {
        "page_size": 50,
    })
    updated_reminder = next(
        (item for item in find_items(reminder_after)
         if isinstance(item, dict) and str(item.get("id")) == reminder_id),
        None,
    )
    require(updated_reminder is not None,
            "list_reminders did not include updated reminder")
    require(updated_reminder.get("note") == updated_reminder_note,
            f"update_reminder did not persist note: {updated_reminder.get('note')!r}")
    sc.call("delete reminder", "delete_reminder", {"id": int(reminder_id)})
    sc.expect_error("delete reminder again", "delete_reminder", {
        "id": int(reminder_id),
    }, contains=("404", "not found", "400", "does not exist"))

    time_entry = sc.call("create time entry", "create_time_entry", {
        "project_id": int(project_id),
        "work_package_id": int(wp_id),
        "hours": "PT45M",
        "spent_on": "2026-06-22",
        "comment": sc.fixture("time-entry"),
    })
    time_entry_id = first_id(time_entry)
    sc.own(time_entry_id)
    sc.cleanup("delete_time_entry", {"id": int(time_entry_id)})
    entries = sc.call("list time entries", "list_time_entries", {"page_size": 50})
    require(any(str(e.get("id")) == time_entry_id for e in find_items(entries)),
            "list_time_entries did not include created time entry")
    require(bool(as_dict(sc.call("get time entry", "get_time_entry_by_id", {
        "id": int(time_entry_id),
    }))), "get_time_entry_by_id returned empty")
    sc.call("update time entry", "update_time_entry", {
        "id": int(time_entry_id), "hours": "PT1H", "spent_on": "2026-06-23",
    })
    sc.call("delete time entry", "delete_time_entry", {"id": int(time_entry_id)})
    sc.expect_error("get deleted time entry", "get_time_entry_by_id", {
        "id": int(time_entry_id),
    }, contains=("404", "not found", "does not exist"))

    sc.call("delete work package", "delete_work_package", {"id": int(wp_id)})
    sc.expect_error("get deleted work package", "get_work_package_by_id", {
        "id": int(wp_id),
    }, contains=("404", "not found", "does not exist"))
