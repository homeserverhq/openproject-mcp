"""Meetings, agenda items, sections and recurring meetings contracts."""

from __future__ import annotations

from ..expect import as_dict, find_items, first_id, require
from ..harness import Scenario, scenario
from ._helpers import iso_future, make_project

MEETING_TOOLS = [
    "list_meetings", "create_meeting", "get_meeting_by_id", "update_meeting",
    "delete_meeting", "list_meeting_agenda_items", "list_meeting_sections",
    "create_meeting_agenda_item", "get_meeting_agenda_item_by_id",
    "update_meeting_agenda_item", "delete_meeting_agenda_item",
    "create_meeting_section", "get_meeting_section_by_id",
    "update_meeting_section", "delete_meeting_section",
    "list_recurring_meetings", "create_recurring_meeting",
    "get_recurring_meeting_by_id", "update_recurring_meeting",
    "delete_recurring_meeting", "create_project", "delete_project",
]


@scenario("meetings", "meetings_agenda_and_recurring", tools=MEETING_TOOLS)
def meetings_agenda_and_recurring(sc: Scenario) -> None:
    project_id = make_project(sc, "meetings-project")
    title = sc.fixture("meeting")
    meeting = sc.call("create meeting", "create_meeting", {
        "title": title,
        "project_id": int(project_id),
        "start_time": iso_future(days=20, hour=10, offset_hours=-4),
        "end_time": iso_future(days=20, hour=11, offset_hours=-4),
        "location": "Audit room",
        "notify": False,
    })
    meeting_id = first_id(meeting)
    sc.own(meeting_id)
    sc.cleanup("delete_meeting", {"id": int(meeting_id)})

    fetched = as_dict(sc.call("get meeting", "get_meeting_by_id", {"id": int(meeting_id)}))
    require(fetched.get("title") == title, "get_meeting_by_id title mismatch")
    listed = sc.call("list meetings", "list_meetings", {"page_size": 50})
    require(any(str(m.get("id")) == meeting_id for m in find_items(listed)),
            "list_meetings did not include created meeting")

    sc.call("update meeting", "update_meeting", {
        "id": int(meeting_id), "title": title + "-upd", "location": "Audit room 2",
    })
    updated = as_dict(sc.call("get updated meeting", "get_meeting_by_id", {"id": int(meeting_id)}))
    require(updated.get("title") == title + "-upd", "update_meeting did not persist title")

    agenda = sc.call("create meeting agenda item", "create_meeting_agenda_item", {
        "meeting_id": int(meeting_id),
        "item_type": "simple",
        "title": sc.fixture("agenda"),
        "duration_in_minutes": 15,
        "notes_text": sc.fixture("agenda-notes"),
    })
    agenda_id = first_id(agenda)
    sc.own(agenda_id)
    sc.cleanup("delete_meeting_agenda_item", {"id": int(agenda_id)})
    sc.call("list meeting agenda default", "list_meeting_agenda_items", {
        "meeting_id": int(meeting_id),
    })
    sc.call("list meeting agenda full", "list_meeting_agenda_items", {
        "meeting_id": int(meeting_id), "include_all_fields": True,
    })
    require(bool(as_dict(sc.call("get meeting agenda item", "get_meeting_agenda_item_by_id", {
        "meeting_id": int(meeting_id), "id": int(agenda_id),
    }))), "get_meeting_agenda_item_by_id returned empty")
    sc.call("update meeting agenda item", "update_meeting_agenda_item", {
        "id": int(agenda_id), "title": sc.fixture("agenda-upd"),
        "notes_text": sc.fixture("agenda-notes-upd"),
    })
    sc.call("delete meeting agenda item", "delete_meeting_agenda_item", {
        "id": int(agenda_id),
    })
    sc.expect_error("get deleted agenda item", "get_meeting_agenda_item_by_id", {
        "meeting_id": int(meeting_id), "id": int(agenda_id),
    }, contains=("404", "not found", "does not exist"))

    section = sc.call("create meeting section", "create_meeting_section", {
        "meeting_id": int(meeting_id),
        "title": sc.fixture("section"),
        "position": 1,
    })
    section_id = first_id(section)
    sc.own(section_id)
    sc.cleanup("delete_meeting_section", {"id": int(section_id)})
    sc.call("list meeting sections default", "list_meeting_sections", {
        "meeting_id": int(meeting_id),
    })
    sc.call("list meeting sections full", "list_meeting_sections", {
        "meeting_id": int(meeting_id), "include_all_fields": True,
    })
    require(bool(as_dict(sc.call("get meeting section", "get_meeting_section_by_id", {
        "meeting_id": int(meeting_id), "id": int(section_id),
    }))), "get_meeting_section_by_id returned empty")
    sc.call("update meeting section", "update_meeting_section", {
        "id": int(section_id), "title": sc.fixture("section-upd"), "position": 2,
    })
    sc.call("delete meeting section", "delete_meeting_section", {
        "id": int(section_id),
    })
    sc.expect_error("get deleted section", "get_meeting_section_by_id", {
        "meeting_id": int(meeting_id), "id": int(section_id),
    }, contains=("404", "not found", "does not exist"))

    sc.call("delete meeting", "delete_meeting", {"id": int(meeting_id)})
    sc.expect_error("get deleted meeting", "get_meeting_by_id", {
        "id": int(meeting_id),
    }, contains=("404", "not found", "does not exist"))

    recurring_title = sc.fixture("recurring")
    recurring = sc.call("create recurring meeting", "create_recurring_meeting", {
        "project_id": int(project_id),
        "title": recurring_title,
        "frequency": "weekly",
        "start_time": iso_future(days=30, hour=10),
        "end_time": iso_future(days=30, hour=11),
        "interval_value": 1,
        "count_limit": 2,
    })
    recurring_id = first_id(recurring)
    sc.own(recurring_id)
    sc.cleanup("delete_recurring_meeting", {"id": int(recurring_id)})
    require(bool(as_dict(sc.call("get recurring meeting", "get_recurring_meeting_by_id", {
        "id": int(recurring_id),
    }))), "get_recurring_meeting_by_id returned empty")
    recurring_list = sc.call("list recurring meetings", "list_recurring_meetings", {
        "page_size": 50,
    })
    require(any(str(r.get("id")) == recurring_id for r in find_items(recurring_list)),
            "list_recurring_meetings did not include created series")
    sc.call("update recurring meeting", "update_recurring_meeting", {
        "id": int(recurring_id), "title": recurring_title + "-upd",
    })
    sc.call("delete recurring meeting", "delete_recurring_meeting", {
        "id": int(recurring_id),
    })
    sc.expect_error("get deleted recurring meeting", "get_recurring_meeting_by_id", {
        "id": int(recurring_id),
    }, contains=("404", "not found", "does not exist"))
