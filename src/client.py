"""OpenProject API v3 client."""

from __future__ import annotations

import base64
import datetime as dt
import os
import re
from typing import Any
from urllib.parse import urlparse

import httpx


def _validate_origin(url: str, env_name: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            f"{env_name} must be an http:// or https:// origin, got {url!r}"
        )
    return url.rstrip("/")


_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)$"
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DURATION_RE = re.compile(
    r"^P(?:\d+W|(?:(?:\d+Y)?(?:\d+M)?(?:\d+D)?(?:T(?:\d+H)?(?:\d+M)?(?:\d+(?:\.\d+)?S)?)?))$"
)

_DATETIME_FIELDS = {"startTime", "endTime", "remindAt", "start_time", "end_time"}
_DATE_FIELDS = {
    "startDate", "dueDate", "endDate", "spentOn", "fixedDate", "date",
    "date_from", "date_to", "end_date",
}
_DURATION_FIELDS = {"estimatedTime", "duration", "hours"}


def _parse_iso_datetime(value: str) -> dt.datetime:
    if not _ISO_DATETIME_RE.match(value):
        raise ValueError(
            f"Invalid datetime: {value}. Timezone offset is required. "
            "Must use format: 2026-06-22T15:00:00-04:00"
        )
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def _normalize_datetime(value: str) -> str:
    """Validate ISO 8601 input with explicit offset and return canonical UTC ISO 8601."""
    return _parse_iso_datetime(value).astimezone(dt.timezone.utc).isoformat()


def _normalize_date(value: str) -> str:
    """Validate a date-only value and return it unchanged."""
    if not _DATE_RE.fullmatch(value):
        raise ValueError(
            f"Invalid date: {value}. Use ISO 8601 date format (2026-06-22)."
        )
    dt.date.fromisoformat(value)
    return value


def _normalize_duration(value: str) -> str:
    """Validate an ISO 8601 duration value and return it unchanged."""
    if not _DURATION_RE.fullmatch(value):
        raise ValueError(
            f"Invalid duration: {value}. Use ISO 8601 duration (e.g. PT45M)."
        )
    return value


def _duration_between(start: str, end: str) -> str:
    start_dt = _parse_iso_datetime(start)
    end_dt = _parse_iso_datetime(end)
    seconds = (end_dt - start_dt).total_seconds()
    if seconds <= 0:
        raise ValueError("end_time must be after start_time")
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    out = "PT"
    if hours:
        out += f"{hours}H"
    if minutes:
        out += f"{minutes}M"
    if secs:
        out += f"{secs}S"
    return out if out != "PT" else "PT0S"


_DATETIME_RE = re.compile(
    r'^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?Z$'
)


def _postprocess_dates(data: Any) -> Any:
    """Recursively walk response data and convert Z-suffix datetimes to explicit offset ISO 8601."""
    if isinstance(data, dict):
        return {k: _postprocess_dates(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_postprocess_dates(item) for item in data]
    if isinstance(data, str):
        m = _DATETIME_RE.match(data)
        if m:
            return f"{m.group(1)}T{m.group(2)}+00:00"
    return data


_URL_KEYS = {"href", "url", "downloadLocation", "thumbnail"}


def _rewrite_public_urls(data: Any, base_url: str, public_url: str) -> Any:
    """Rewrite relative and internal-origin URLs to the configured public origin."""
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for k, v in data.items():
            if isinstance(v, str) and k in _URL_KEYS:
                if v.startswith("/"):
                    out[k] = f"{public_url}{v}"
                elif base_url and (v == base_url or v.startswith(base_url + "/")):
                    out[k] = f"{public_url}{v[len(base_url):]}"
                elif v.startswith("http://") or v.startswith("https://"):
                    if base_url and v.startswith(base_url):
                        out[k] = f"{public_url}{v[len(base_url):]}"
                    else:
                        out[k] = v
                else:
                    out[k] = v
            elif isinstance(v, str) and base_url and (v == base_url or v.startswith(base_url + "/")):
                out[k] = f"{public_url}{v[len(base_url):]}"
            else:
                out[k] = _rewrite_public_urls(v, base_url, public_url)
        return out
    if isinstance(data, list):
        return [_rewrite_public_urls(item, base_url, public_url) for item in data]
    return data


ALLOW_ALL_AGGREGATE = os.getenv("ALLOW_ALL_AGGREGATE", "false").lower() in ("true", "1", "yes")

COMMON_FIELDS: dict[str, set[str]] = {
    "work_package": {"id", "subject", "lockVersion"},
    "project": {"id", "name", "identifier", "active", "public", "lockVersion"},
    "version": {"id", "name", "status", "sharing", "lockVersion"},
    "membership": {"id"},
    "user": {"id", "login", "firstName", "lastName", "email", "admin"},
    "group": {"id", "name"},
    "principal": {"id", "name"},
    "meeting": {"id", "title", "lockVersion", "state", "notify"},
    "meeting_agenda_item": {"id", "title", "itemType", "durationInMinutes", "lockVersion"},
    "meeting_section": {"id", "title", "position", "lockVersion"},
    "recurring_meeting": {"id", "title", "frequency", "interval"},
    "time_entry": {"id", "hours"},
    "news": {"id", "title", "summary"},
    "grid": {"id", "rowCount", "columnCount"},
    "status": {"id", "name", "isDefault", "isClosed"},
    "type": {"id", "name", "isDefault"},
    "priority": {"id", "name", "isDefault"},
    "role": {"id", "name"},
    "category": {"id", "name"},
    "wiki_page": {"id", "title"},
    "budget": {"id", "subject"},
    "cost_type": {"id", "name", "unit"},
    "notification": {"id", "reason", "readIAN"},
    "day": {"id", "date", "name", "working"},
    "non_working_day": {"id", "date", "name"},
    "week_day": {"id", "day", "name", "working"},
    "attachment": {"id", "fileName", "fileSize", "contentType", "status"},
    "document": {"id", "title", "lockVersion"},
    "emoji_reaction": {"id", "reaction", "userId"},
    "reminder": {"id", "note"},
    "activity": {"id", "comment"},
    "relation": {"id", "type", "description"},
}

LINK_FIELDS: dict[str, set[str]] = {
    "work_package": {"project", "type", "status", "priority", "assignee", "responsible", "version", "parent", "category", "author"},
    "project": {"status"},
    "version": {"definingProject"},
    "membership": {"project", "principal"},
    "meeting": {"project", "author", "recurringMeeting"},
    "recurring_meeting": {"project"},
    "time_entry": {"workPackage", "project"},
    "news": {"project", "author"},
    "category": {"project"},
    "wiki_page": {"project"},
    "budget": {"project"},
    "document": {"project", "author"},
}


COLLECTION_KEYS = {"_type", "total", "count", "pageSize", "offset", "_embedded"}


def _filter_fields(data: Any, common_set: set[str], link_set: set[str] | None = None) -> Any:
    """Filter a dict or list of dicts to only the common field set. Also filters _links if link_set provided."""
    if isinstance(data, dict):
        if "_embedded" in data and "elements" in data["_embedded"] and isinstance(data["_embedded"]["elements"], list):
            filtered_elements = _filter_fields(data["_embedded"]["elements"], common_set, link_set)
            result: dict[str, Any] = {k: v for k, v in data.items() if k in COLLECTION_KEYS}
            result["_embedded"] = {"elements": filtered_elements}
            return result
        filtered = {k: v for k, v in data.items() if k in common_set}
        if link_set is not None and "_links" in data and isinstance(data["_links"], dict):
            filtered["_links"] = {}
            for lk, lv in data["_links"].items():
                if lk in link_set:
                    if isinstance(lv, dict) and "title" in lv:
                        filtered["_links"][lk] = {"title": lv["title"]}
                    else:
                        filtered["_links"][lk] = lv
        return filtered
    if isinstance(data, list):
        return [_filter_fields(item, common_set, link_set) for item in data]
    return data

MAX_PAGE_SIZE = 100


def _validate_pagination(page_size: int, offset: int) -> None:
    if offset < 1:
        raise ValueError("offset must be >= 1")
    if page_size < 1 or page_size > MAX_PAGE_SIZE:
        raise ValueError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")


class OpenProjectClient:
    """HTTP client for OpenProject API v3.

    Stateless singleton. Auth token is passed per-call from the tool handler,
    which gets it from the incoming HTTP request's Authorization header
    via AuthMiddleware + ContextVar.
    """

    def __init__(self) -> None:
        base_url = os.getenv("OPENPROJECT_BASE_URL", "http://openproject-api:80").strip()
        self.base_url = _validate_origin(base_url, "OPENPROJECT_BASE_URL")
        public_raw = os.getenv("OPENPROJECT_PUBLIC_URL", "").strip()
        self.public_url = (
            _validate_origin(public_raw, "OPENPROJECT_PUBLIC_URL")
            if public_raw
            else self.base_url
        )

    def _get_headers(self, api_key: str) -> dict[str, str]:
        token = (api_key or "").strip()
        if not token:
            raise ValueError(
                "Missing OpenProject API token; send 'Authorization: Bearer <token>'"
            )
        basic = base64.b64encode(f"apikey:{token}".encode("utf-8")).decode("ascii")
        return {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _prepare_payload(self, value: Any, key: str | None = None) -> Any:
        if isinstance(value, dict):
            return {k: self._prepare_payload(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self._prepare_payload(v, key) for v in value]
        if isinstance(value, str):
            if key in _DATETIME_FIELDS:
                return _normalize_datetime(value)
            if key in _DATE_FIELDS:
                return _normalize_date(value)
            if key in _DURATION_FIELDS:
                return _normalize_duration(value)
        return value

    async def request(
        self,
        api_key: str,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}/api/v3{path}"
        body = self._prepare_payload(json) if json is not None else None
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            resp = await client.request(
                method, url, headers=self._get_headers(api_key), params=params, json=body
            )
        if resp.status_code in (202, 204):
            return {}
        if resp.status_code >= 400:
            detail = ""
            try:
                body = resp.json()
                if isinstance(body, dict):
                    detail = str(body.get("message") or body)
                else:
                    detail = str(body)
            except Exception:
                detail = resp.text[:500]
            raise ValueError(
                f"OpenProject API error {resp.status_code} {resp.reason_phrase}: {detail[:500]}"
            )
        data = _postprocess_dates(resp.json())
        return _rewrite_public_urls(data, self.base_url, self.public_url)

    async def get(self, api_key: str, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self.request(api_key, "GET", path, params=params)

    async def post(self, api_key: str, path: str, json: dict[str, Any] | None = None) -> Any:
        return await self.request(api_key, "POST", path, json=json)

    async def patch(self, api_key: str, path: str, json: dict[str, Any] | None = None) -> Any:
        return await self.request(api_key, "PATCH", path, json=json)

    async def put(self, api_key: str, path: str, json: dict[str, Any] | None = None) -> Any:
        return await self.request(api_key, "PUT", path, json=json)

    async def delete(self, api_key: str, path: str) -> Any:
        return await self.request(api_key, "DELETE", path)

    # ─── Work Packages ────────────────────────────────────────────────

    async def list_work_packages(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, sort_by: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        if sort_by:
            params["sortBy"] = sort_by
        data = await self.get(api_key, "/work_packages", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["work_package"], LINK_FIELDS.get("work_package"))
        return data

    async def create_work_package(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/work_packages", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["work_package"], LINK_FIELDS.get("work_package"))
        return data

    async def get_work_package_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/work_packages/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["work_package"], LINK_FIELDS.get("work_package"))
        return data

    async def update_work_package(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/work_packages/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["work_package"], LINK_FIELDS.get("work_package"))
        return data

    async def delete_work_package(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/work_packages/{id}")
        return {"message": "Work package successfully deleted."}

    async def get_work_package_activities(self, api_key: str, id: int, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, f"/work_packages/{id}/activities", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["activity"])
        return data

    async def add_work_package_comment(self, api_key: str, id: int, comment: str, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, f"/work_packages/{id}/activities", json={"comment": {"raw": comment}})
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["activity"])
        return data

    async def get_work_package_relations(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/work_packages/{id}/relations")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["relation"])
        return data

    async def create_work_package_relation(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, f"/work_packages/{id}/relations", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["relation"])
        return data

    async def get_work_package_watchers(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/work_packages/{id}/watchers")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["principal"])
        return data

    async def add_work_package_watcher(self, api_key: str, id: int, user_id: int) -> dict[str, Any]:
        return await self.post(api_key, f"/work_packages/{id}/watchers", json={"user": {"href": f"/api/v3/users/{user_id}"}})

    async def remove_work_package_watcher(self, api_key: str, id: int, user_id: int) -> dict[str, Any]:
        return await self.delete(api_key, f"/work_packages/{id}/watchers/{user_id}")

    async def list_work_package_attachments(self, api_key: str, id: int, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, f"/work_packages/{id}/attachments", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["attachment"])
        return data

    # ─── Projects ─────────────────────────────────────────────────────

    async def list_projects(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/projects", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["project"], LINK_FIELDS.get("project"))
        return data

    async def create_project(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/projects", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["project"], LINK_FIELDS.get("project"))
        return data

    async def get_project_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/projects/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["project"], LINK_FIELDS.get("project"))
        return data

    async def update_project(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/projects/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["project"], LINK_FIELDS.get("project"))
        return data

    async def delete_project(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/projects/{id}")
        return {"message": "Project successfully deleted."}

    async def copy_project(self, api_key: str, id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.post(api_key, f"/projects/{id}/copy", json=payload)

    # ─── Versions ─────────────────────────────────────────────────────

    async def list_versions(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/versions", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["version"], LINK_FIELDS.get("version"))
        return data

    async def create_version(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/versions", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["version"], LINK_FIELDS.get("version"))
        return data

    async def get_version_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/versions/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["version"], LINK_FIELDS.get("version"))
        return data

    async def update_version(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/versions/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["version"], LINK_FIELDS.get("version"))
        return data

    async def delete_version(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/versions/{id}")
        return {"message": "Version successfully deleted."}

    # ─── Memberships ──────────────────────────────────────────────────

    async def list_memberships(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/memberships", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["membership"], LINK_FIELDS.get("membership"))
        return data

    async def create_membership(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/memberships", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["membership"], LINK_FIELDS.get("membership"))
        return data

    async def get_membership_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/memberships/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["membership"], LINK_FIELDS.get("membership"))
        return data

    async def update_membership(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/memberships/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["membership"], LINK_FIELDS.get("membership"))
        return data

    async def delete_membership(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/memberships/{id}")
        return {"message": "Membership successfully deleted."}

    # ─── Users ────────────────────────────────────────────────────────

    async def list_users(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/users", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["user"])
        return data

    async def get_user_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/users/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["user"])
        return data

    async def create_user(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/users", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["user"])
        return data

    async def update_user(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/users/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["user"])
        return data

    async def delete_user(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/users/{id}")
        return {"message": "User successfully deleted."}

    # ─── Groups ───────────────────────────────────────────────────────

    async def list_groups(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/groups", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["group"])
        return data

    async def get_group_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/groups/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["group"])
        return data

    async def create_group(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/groups", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["group"])
        return data

    async def update_group(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/groups/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["group"])
        return data

    async def delete_group(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/groups/{id}")
        return {"message": "Group successfully deleted."}

    # ─── Statuses ─────────────────────────────────────────────────────

    async def list_statuses(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/statuses", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["status"])
        return data

    async def get_status_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/statuses/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["status"])
        return data

    # ─── Types ────────────────────────────────────────────────────────

    async def list_types(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/types", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["type"])
        return data

    async def get_type_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/types/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["type"])
        return data

    # ─── Priorities ───────────────────────────────────────────────────

    async def list_priorities(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/priorities", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["priority"])
        return data

    async def get_priority_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/priorities/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["priority"])
        return data

    # ─── Roles ────────────────────────────────────────────────────────

    async def list_roles(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/roles", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["role"])
        return data

    async def get_role_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/roles/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["role"])
        return data

    # ─── Principals ───────────────────────────────────────────────────

    async def list_principals(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/principals", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["principal"])
        return data

    async def get_principal_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/principals/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["principal"])
        return data

    # ─── Categories ───────────────────────────────────────────────────

    async def get_category_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/categories/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["category"], LINK_FIELDS.get("category"))
        return data

    async def list_project_categories(self, api_key: str, project_id: int, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, f"/projects/{project_id}/categories", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["category"], LINK_FIELDS.get("category"))
        return data

    # ─── Wiki Pages ───────────────────────────────────────────────────

    async def get_wiki_page_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/wiki_pages/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["wiki_page"], LINK_FIELDS.get("wiki_page"))
        return data

    # ─── Budgets ──────────────────────────────────────────────────────

    async def get_budget_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/budgets/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["budget"], LINK_FIELDS.get("budget"))
        return data

    async def list_project_budgets(self, api_key: str, project_id: int, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, f"/projects/{project_id}/budgets", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["budget"], LINK_FIELDS.get("budget"))
        return data

    # ─── Cost Types ───────────────────────────────────────────────────

    async def get_cost_type_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/cost_types/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["cost_type"])
        return data

    # ─── Notifications ────────────────────────────────────────────────

    async def list_notifications(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/notifications", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["notification"])
        return data

    async def get_notification_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/notifications/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["notification"])
        return data

    # ─── Days / Calendar ──────────────────────────────────────────────

    async def list_days(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/days", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["day"])
        return data

    async def list_non_working_days(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/days/non_working", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["non_working_day"])
        return data

    async def get_non_working_day_by_date(self, api_key: str, date: str, include_all_fields: bool = False) -> dict[str, Any]:
        date = _normalize_date(date)
        data = await self.get(api_key, f"/days/non_working/{date}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["non_working_day"])
        return data

    async def list_week_days(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/days/week", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["week_day"])
        return data

    async def get_week_day_by_number(self, api_key: str, day: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/days/week/{day}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["week_day"])
        return data

    # ─── Attachments (metadata only) ─────────────────────────────────

    async def get_attachment_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/attachments/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["attachment"])
        return data

    # ─── Documents ────────────────────────────────────────────────────

    async def list_documents(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/documents", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["document"], LINK_FIELDS.get("document"))
        return data

    async def get_document_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/documents/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["document"], LINK_FIELDS.get("document"))
        return data

    async def update_document(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/documents/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["document"], LINK_FIELDS.get("document"))
        return data

    # ─── Emoji Reactions ──────────────────────────────────────────────

    async def list_emoji_reactions(self, api_key: str, activity_id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/activities/{activity_id}/emoji_reactions")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["emoji_reaction"])
        return data

    async def toggle_emoji_reaction(self, api_key: str, activity_id: int, reaction: str, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/activities/{activity_id}/emoji_reactions", json={"reaction": reaction})
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["emoji_reaction"])
        return data

    # ─── Reminders ────────────────────────────────────────────────────

    async def create_reminder(self, api_key: str, work_package_id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, f"/work_packages/{work_package_id}/reminders", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["reminder"])
        return data

    async def list_reminders(self, api_key: str, page_size: int = 20, offset: int = 1, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params = {"pageSize": page_size, "offset": offset}
        data = await self.get(api_key, "/reminders", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["reminder"])
        return data

    async def update_reminder(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/reminders/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["reminder"])
        return data

    async def delete_reminder(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/reminders/{id}")
        return {"message": "Reminder successfully deleted."}

    # ─── Meetings ─────────────────────────────────────────────────────

    async def list_meetings(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/meetings", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting"], LINK_FIELDS.get("meeting"))
        return data

    async def create_meeting(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        body = dict(payload)
        start = body.pop("start_time", body.pop("startTime", None))
        end = body.pop("end_time", body.pop("endTime", None))
        if start is not None:
            body["startTime"] = start
        if end is not None:
            if start is None:
                raise ValueError("start_time is required when end_time is provided")
            body["duration"] = _duration_between(start, end)
        data = await self.post(api_key, "/meetings", json=body)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting"], LINK_FIELDS.get("meeting"))
        return data

    async def get_meeting_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/meetings/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting"], LINK_FIELDS.get("meeting"))
        return data

    async def update_meeting(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        body = dict(payload)
        start = body.pop("start_time", body.pop("startTime", None))
        end = body.pop("end_time", body.pop("endTime", None))
        if start is not None:
            body["startTime"] = start
        if end is not None:
            if start is None:
                current = await self.get(api_key, f"/meetings/{id}")
                start = current.get("startTime")
            if start is None:
                raise ValueError("start_time is required when end_time is provided")
            body["duration"] = _duration_between(start, end)
        data = await self.patch(api_key, f"/meetings/{id}", json=body)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting"], LINK_FIELDS.get("meeting"))
        return data

    async def delete_meeting(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/meetings/{id}")
        return {"message": "Meeting successfully deleted."}

    async def list_meeting_agenda_items(self, api_key: str, meeting_id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/meetings/{meeting_id}/agenda_items")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_agenda_item"])
        return data

    async def list_meeting_sections(self, api_key: str, meeting_id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/meetings/{meeting_id}/sections")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_section"])
        return data

    # ─── Meeting Agenda Items ─────────────────────────────────────────

    async def create_meeting_agenda_item(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/meeting_agenda_items", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_agenda_item"])
        return data

    async def get_meeting_agenda_item_by_id(self, api_key: str, meeting_id: int, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/meetings/{meeting_id}/agenda_items/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_agenda_item"])
        return data

    async def update_meeting_agenda_item(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/meeting_agenda_items/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_agenda_item"])
        return data

    async def delete_meeting_agenda_item(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/meeting_agenda_items/{id}")
        return {"message": "Agenda item successfully deleted."}

    # ─── Meeting Sections ─────────────────────────────────────────────

    async def create_meeting_section(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/meeting_sections", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_section"])
        return data

    async def get_meeting_section_by_id(self, api_key: str, meeting_id: int, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/meetings/{meeting_id}/sections/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_section"])
        return data

    async def update_meeting_section(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/meeting_sections/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["meeting_section"])
        return data

    async def delete_meeting_section(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/meeting_sections/{id}")
        return {"message": "Section successfully deleted."}

    # ─── Recurring Meetings ───────────────────────────────────────────

    async def list_recurring_meetings(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/recurring_meetings", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["recurring_meeting"], LINK_FIELDS.get("recurring_meeting"))
        return data

    async def create_recurring_meeting(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        body = dict(payload)
        start = body.pop("start_time", body.pop("startTime", None))
        end = body.pop("end_time", body.pop("endTime", None))
        if start is not None:
            body["startTime"] = start
        if end is not None:
            if start is None:
                raise ValueError("start_time is required when end_time is provided")
            body["duration"] = _duration_between(start, end)
        body.pop("days", None)
        if "interval_value" in body:
            body["interval"] = body.pop("interval_value")
        if "intervalValue" in body:
            body["interval"] = body.pop("intervalValue")
        count_limit = body.pop("count_limit", body.pop("countLimit", None))
        end_date = body.pop("end_date", body.pop("endDate", None))
        if end_date is not None and not isinstance(end_date, dict):
            body["endAfter"] = "specific_date"
            body["endDate"] = _normalize_date(end_date)
        elif count_limit is not None:
            body["endAfter"] = "iterations"
            body["iterations"] = count_limit
        else:
            body.setdefault("endAfter", "never")
        body.setdefault("timeZone", "UTC")
        data = await self.post(api_key, "/recurring_meetings", json=body)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["recurring_meeting"], LINK_FIELDS.get("recurring_meeting"))
        return data

    async def get_recurring_meeting_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/recurring_meetings/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["recurring_meeting"], LINK_FIELDS.get("recurring_meeting"))
        return data

    async def update_recurring_meeting(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        body = dict(payload)
        start = body.pop("start_time", body.pop("startTime", None))
        end = body.pop("end_time", body.pop("endTime", None))
        if start is not None:
            body["startTime"] = start
        if end is not None:
            if start is None:
                current = await self.get(api_key, f"/recurring_meetings/{id}")
                start = current.get("startTime")
            if start is None:
                raise ValueError("start_time is required when end_time is provided")
            body["duration"] = _duration_between(start, end)
        if "interval_value" in body:
            body["interval"] = body.pop("interval_value")
        if "intervalValue" in body:
            body["interval"] = body.pop("intervalValue")
        data = await self.patch(api_key, f"/recurring_meetings/{id}", json=body)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["recurring_meeting"], LINK_FIELDS.get("recurring_meeting"))
        return data

    async def delete_recurring_meeting(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/recurring_meetings/{id}")
        return {"message": "Recurring meeting successfully deleted."}

    # ─── Time Entries ─────────────────────────────────────────────────

    async def list_time_entries(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/time_entries", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["time_entry"], LINK_FIELDS.get("time_entry"))
        return data

    async def create_time_entry(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/time_entries", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["time_entry"], LINK_FIELDS.get("time_entry"))
        return data

    async def get_time_entry_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/time_entries/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["time_entry"], LINK_FIELDS.get("time_entry"))
        return data

    async def update_time_entry(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/time_entries/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["time_entry"], LINK_FIELDS.get("time_entry"))
        return data

    async def delete_time_entry(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/time_entries/{id}")
        return {"message": "Time entry successfully deleted."}

    # ─── News ─────────────────────────────────────────────────────────

    async def list_news(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/news", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["news"], LINK_FIELDS.get("news"))
        return data

    async def create_news(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/news", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["news"], LINK_FIELDS.get("news"))
        return data

    async def get_news_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/news/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["news"], LINK_FIELDS.get("news"))
        return data

    async def update_news(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/news/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["news"], LINK_FIELDS.get("news"))
        return data

    async def delete_news(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/news/{id}")
        return {"message": "News successfully deleted."}

    # ─── Grids ────────────────────────────────────────────────────────

    async def list_grids(self, api_key: str, page_size: int = 20, offset: int = 1, filters: str | None = None, include_all_fields: bool = False) -> dict[str, Any]:
        _validate_pagination(page_size, offset)
        params: dict[str, Any] = {"pageSize": page_size, "offset": offset}
        if filters:
            params["filters"] = filters
        data = await self.get(api_key, "/grids", params=params)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["grid"])
        return data

    async def create_grid(self, api_key: str, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.post(api_key, "/grids", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["grid"])
        return data

    async def get_grid_by_id(self, api_key: str, id: int, include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.get(api_key, f"/grids/{id}")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["grid"])
        return data

    async def update_grid(self, api_key: str, id: int, payload: dict[str, Any], include_all_fields: bool = False) -> dict[str, Any]:
        data = await self.patch(api_key, f"/grids/{id}", json=payload)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["grid"])
        return data

    async def delete_grid(self, api_key: str, id: int) -> dict[str, Any]:
        await self.delete(api_key, f"/grids/{id}")
        return {"message": "Grid successfully deleted."}

    # ─── Job Status ─────────────────────────────────────────────────

    async def get_job_status(self, api_key: str, job_id: str) -> dict[str, Any]:
        return await self.get(api_key, f"/job_statuses/{job_id}")
