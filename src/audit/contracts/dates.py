"""Date-only, duration and datetime class contracts (Section 3I)."""

from __future__ import annotations

from ..expect import (
    as_dict,
    first_id,
    is_date_only,
    is_duration,
    is_iso_datetime,
    require,
)
from ..harness import Scenario, scenario
from ._helpers import iso_future, make_project, make_work_package, reference_meta

DATE_TOOLS = [
    "create_project", "delete_project", "list_types", "list_statuses",
    "list_priorities", "list_roles", "list_users",
    "create_work_package", "get_work_package_by_id", "delete_work_package",
    "create_version", "get_version_by_id", "update_version", "delete_version",
    "create_time_entry", "get_time_entry_by_id", "update_time_entry",
    "delete_time_entry", "create_reminder", "delete_reminder",
    "create_meeting", "update_meeting", "delete_meeting",
    "create_recurring_meeting", "delete_recurring_meeting",
]


@scenario("dates", "date_duration_datetime_classes", tools=DATE_TOOLS)
def date_duration_datetime_classes(sc: Scenario) -> None:
    meta = reference_meta(sc)
    project_id = make_project(sc, "dates-project")

    # Date-only round-trip through versions.
    version = sc.call("create version with date-only", "create_version", {
        "name": sc.fixture("date-version"),
        "project_id": int(project_id),
        "start_date": "2026-06-22",
        "end_date": "2026-06-30",
    })
    version_id = first_id(version)
    sc.own(version_id)
    sc.cleanup("delete_version", {"id": int(version_id)})
    version_full = as_dict(sc.call("get version dates", "get_version_by_id", {
        "id": int(version_id), "include_all_fields": True,
    }))
    for key in ("startDate", "endDate"):
        value = version_full.get(key)
        if value is not None:
            require(is_date_only(str(value)), f"version {key} is not date-only: {value!r}")
    sc.expect_error("reject datetime in version start_date", "update_version", {
        "id": int(version_id), "start_date": "2026-06-22T00:00:00Z",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.call("delete version", "delete_version", {"id": int(version_id)})

    sc.expect_error("reject datetime in list_days date_from", "list_days", {
        "date_from": "2026-06-22T00:00:00Z", "date_to": "2026-06-30",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject space datetime in list_days date_to", "list_days", {
        "date_from": "2026-06-01", "date_to": "2026-06-30 00:00:00",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject epoch in list_days date_from", "list_days", {
        "date_from": "1719000000", "date_to": "2026-06-30",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject datetime in list_non_working_days date_from",
                    "list_non_working_days", {
        "date_from": "2026-06-22T00:00:00Z", "date_to": "2026-06-30",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject space datetime in list_non_working_days date_to",
                    "list_non_working_days", {
        "date_from": "2026-01-01", "date_to": "2026-06-30 00:00:00",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject datetime in get_non_working_day_by_date",
                    "get_non_working_day_by_date", {
        "date": "2026-06-22T00:00:00Z",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject epoch in get_non_working_day_by_date",
                    "get_non_working_day_by_date", {
        "date": "1719000000",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject invalid string in get_non_working_day_by_date",
                    "get_non_working_day_by_date", {
        "date": "not-a-date",
    }, contains=("Invalid date", "ISO 8601 date", "date"))

    # Date-only and duration on work package; returned timestamps are ISO 8601.
    wp_id = make_work_package(
        sc, project_id, meta, "dates-wp",
        start_date="2026-06-22",
        due_date="2026-06-30",
        estimated_time="PT45M",
    )
    wp_full = as_dict(sc.call("get work package dates", "get_work_package_by_id", {
        "id": int(wp_id), "include_all_fields": True,
    }))
    for key in ("startDate", "dueDate"):
        value = wp_full.get(key)
        if value is not None:
            require(is_date_only(str(value)), f"work package {key} is not date-only: {value!r}")
    for key in ("createdAt", "updatedAt"):
        value = wp_full.get(key)
        if value is not None:
            require(is_iso_datetime(str(value)),
                    f"work package {key} is not ISO 8601 with offset: {value!r}")
    sc.expect_error("reject invalid duration on work package", "update_work_package", {
        "id": int(wp_id), "estimated_time": "45 minutes",
    }, contains=("Invalid duration", "ISO 8601 duration", "duration"))

    # Duration and date-only via time entries.
    entry = sc.call("create time entry with duration", "create_time_entry", {
        "project_id": int(project_id),
        "work_package_id": int(wp_id),
        "hours": "PT45M",
        "spent_on": "2026-06-22",
        "comment": sc.fixture("date-time-entry"),
    })
    entry_id = first_id(entry)
    sc.own(entry_id)
    sc.cleanup("delete_time_entry", {"id": int(entry_id)})
    entry_full = as_dict(sc.call("get time entry durations", "get_time_entry_by_id", {
        "id": int(entry_id), "include_all_fields": True,
    }))
    hours = entry_full.get("hours")
    if hours is not None:
        require(is_duration(str(hours)), f"time entry hours is not a duration: {hours!r}")
    spent_on = entry_full.get("spentOn")
    if spent_on is not None:
        require(is_date_only(str(spent_on)), f"time entry spentOn is not date-only: {spent_on!r}")
    sc.expect_error("reject datetime in spent_on", "update_time_entry", {
        "id": int(entry_id), "spent_on": "2026-06-22T00:00:00Z",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    sc.expect_error("reject invalid duration on time entry", "update_time_entry", {
        "id": int(entry_id), "hours": "45 minutes",
    }, contains=("Invalid duration", "ISO 8601 duration", "duration"))
    sc.call("update time entry valid", "update_time_entry", {
        "id": int(entry_id), "hours": "PT1H30M", "spent_on": "2026-06-23",
    })

    # Datetime with explicit offset required for reminders.
    future = iso_future(days=5, hour=15, offset_hours=-4)
    reminder = sc.call("create reminder with offset", "create_reminder", {
        "work_package_id": int(wp_id),
        "remind_at": future,
        "note_text": sc.fixture("date-reminder"),
    })
    reminder_id = first_id(reminder)
    sc.own(reminder_id)
    sc.cleanup("delete_reminder", {"id": int(reminder_id)})
    sc.expect_error("reject naive reminder datetime", "create_reminder", {
        "work_package_id": int(wp_id),
        "remind_at": "2030-01-01T15:00:00",
    }, contains=("Timezone offset is required", "Invalid datetime", "ISO 8601"))
    sc.expect_error("reject space-separated reminder datetime", "create_reminder", {
        "work_package_id": int(wp_id),
        "remind_at": "2030-01-01 15:00:00",
    }, contains=("Timezone offset is required", "Invalid datetime", "ISO 8601"))
    sc.call("delete reminder", "delete_reminder", {"id": int(reminder_id)})

    meeting = sc.call("create meeting with offset", "create_meeting", {
        "title": sc.fixture("date-meeting"),
        "project_id": int(project_id),
        "start_time": "2030-06-22T15:00:00-04:00",
        "end_time": "2030-06-22T16:00:00-04:00",
    })
    meeting_id = first_id(meeting)
    sc.own(meeting_id)
    sc.cleanup("delete_meeting", {"id": int(meeting_id)})
    meeting_full = as_dict(sc.call("get meeting times", "get_meeting_by_id", {
        "id": int(meeting_id), "include_all_fields": True,
    }))
    for key in ("startTime", "endTime"):
        value = meeting_full.get(key)
        if value is not None:
            require(is_iso_datetime(str(value)),
                    f"meeting {key} is not ISO 8601 with offset: {value!r}")
    sc.expect_error("reject naive meeting start_time", "create_meeting", {
        "title": sc.fixture("date-meeting-bad"),
        "project_id": int(project_id),
        "start_time": "2030-06-22T15:00:00",
        "end_time": "2030-06-22T16:00:00-04:00",
    }, contains=("Timezone offset is required", "Invalid datetime", "ISO 8601"))
    sc.expect_error("reject naive meeting update end_time", "update_meeting", {
        "id": int(meeting_id), "end_time": "2030-06-22T16:00:00",
    }, contains=("Timezone offset is required", "Invalid datetime", "ISO 8601"))
    sc.call("update meeting with Z times", "update_meeting", {
        "id": int(meeting_id),
        "start_time": "2030-06-22T15:00:00Z",
        "end_time": "2030-06-22T17:00:00Z",
    })
    sc.call("delete meeting", "delete_meeting", {"id": int(meeting_id)})

    recurring = sc.call("create recurring meeting with offset", "create_recurring_meeting", {
        "project_id": int(project_id),
        "title": sc.fixture("date-recurring"),
        "frequency": "weekly",
        "start_time": "2030-07-01T10:00:00+00:00",
        "end_time": "2030-07-01T11:00:00+00:00",
        "end_date": "2030-12-31",
    })
    recurring_id = first_id(recurring)
    sc.own(recurring_id)
    sc.cleanup("delete_recurring_meeting", {"id": int(recurring_id)})
    recurring_full = as_dict(sc.call("get recurring meeting dates",
                                     "get_recurring_meeting_by_id", {
        "id": int(recurring_id), "include_all_fields": True,
    }))
    end_date = recurring_full.get("endDate")
    if end_date is not None:
        require(is_date_only(str(end_date)),
                f"recurring meeting endDate is not date-only: {end_date!r}")
    bad_end = sc.expect_error("reject datetime in recurring end_date",
                              "create_recurring_meeting", {
        "project_id": int(project_id),
        "title": sc.fixture("date-recurring-end-bad"),
        "frequency": "weekly",
        "start_time": "2030-07-01T10:00:00+00:00",
        "end_time": "2030-07-01T11:00:00+00:00",
        "end_date": "2030-12-31T00:00:00Z",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    if not bad_end.is_error:
        bad_id = first_id(bad_end)
        sc.own(bad_id)
        sc.cleanup("delete_recurring_meeting", {"id": int(bad_id)})
    bad_epoch = sc.expect_error("reject epoch in recurring end_date",
                                "create_recurring_meeting", {
        "project_id": int(project_id),
        "title": sc.fixture("date-recurring-end-epoch"),
        "frequency": "weekly",
        "start_time": "2030-07-01T10:00:00+00:00",
        "end_time": "2030-07-01T11:00:00+00:00",
        "end_date": "1893456000",
    }, contains=("Invalid date", "ISO 8601 date", "date"))
    if not bad_epoch.is_error:
        bad_id = first_id(bad_epoch)
        sc.own(bad_id)
        sc.cleanup("delete_recurring_meeting", {"id": int(bad_id)})
    sc.expect_error("reject naive recurring start_time", "create_recurring_meeting", {
        "project_id": int(project_id),
        "title": sc.fixture("date-recurring-bad"),
        "frequency": "weekly",
        "start_time": "2030-07-01T10:00:00",
        "end_time": "2030-07-01T11:00:00+00:00",
    }, contains=("Timezone offset is required", "Invalid datetime", "ISO 8601"))
    sc.call("delete recurring meeting", "delete_recurring_meeting", {
        "id": int(recurring_id),
    })

    sc.call("delete work package", "delete_work_package", {"id": int(wp_id)})
