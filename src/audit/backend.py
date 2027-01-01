"""Backend truth/snapshot/residue helper for the OpenProject semantic audit.

Direct REST calls are used ONLY for independent truth checks, pre/post
snapshots, allowlist discovery, residue scans and fixture-cleanup verification.
Never for replacing an MCP call whose behavior is under test.
"""

from __future__ import annotations

import base64
import os
from typing import Any

import httpx

from .mcp_client import AuditError


class OpenProjectAdapter:
    def __init__(self, api_key: str, base_url: str | None = None):
        self.api_key = api_key or ""
        self.base_url = (
            base_url or os.getenv("OPENPROJECT_BASE_URL") or ""
        ).rstrip("/")
        if not self.base_url:
            raise AuditError("OPENPROJECT_BASE_URL is required for snapshot/residue checks")
        basic = base64.b64encode(f"apikey:{self.api_key}".encode("utf-8")).decode("ascii")
        self.client = httpx.Client(
            timeout=180.0,
            headers={
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/json",
                "Accept": "application/hal+json",
            },
        )
        self.profile: dict[str, Any] = {}
        self.own_user_id = ""
        self.snapshot_before: dict[str, dict[str, Any]] = {}
        self.tenant: dict[str, Any] | None = None
        self.allowed_mutation_ids: set[str] = set()
        self.resources = (
            "projects", "work_packages", "versions", "memberships", "users",
            "groups", "meetings", "recurring_meetings", "time_entries",
            "news", "grids", "reminders", "documents",
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.client.request(method, f"{self.base_url}/api/v3{path}", **kwargs)
        if response.status_code == 204:
            return {}
        if response.status_code >= 400:
            raise AuditError(
                f"backend {method} {path} failed: {response.status_code} {response.text[:400]}"
            )
        if not response.content:
            return {}
        return response.json()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, params=params)

    def _fetch_all(self, path: str) -> list[dict[str, Any]]:
        elements: list[dict[str, Any]] = []
        offset = 1
        page_size = 100
        while offset <= 1000:
            data = self._get(path, {"pageSize": page_size, "offset": offset})
            embedded = (data or {}).get("_embedded") or {}
            page = embedded.get("elements")
            if not isinstance(page, list) or not page:
                break
            elements.extend(item for item in page if isinstance(item, dict))
            count = int((data or {}).get("count") or len(page))
            total = int((data or {}).get("total") or len(elements))
            offset += 1
            if len(elements) >= total or count < page_size:
                break
        return elements

    def _resource_objects(self, resource: str) -> list[dict[str, Any]]:
        try:
            return self._fetch_all(f"/{resource}")
        except Exception:
            return []

    def _resource_ids(self, resource: str) -> set[str]:
        result: set[str] = set()
        for obj in self._resource_objects(resource):
            if obj.get("id") is not None:
                result.add(str(obj["id"]))
        return result

    def snapshot(self) -> dict[str, dict[str, Any]]:
        snap: dict[str, dict[str, Any]] = {}
        for resource in self.resources:
            objs = self._resource_objects(resource)
            ids = {str(o["id"]) for o in objs if o.get("id") is not None}
            snap[resource] = {"ids": ids, "count": len(objs)}
        return snap

    def preflight(self, run_id: str, full: bool = True) -> list[str]:
        warnings: list[str] = []
        try:
            self.profile = self._get("/users/me") or {}
            self.own_user_id = str(self.profile.get("id") or "")
            if self.own_user_id:
                self.allowed_mutation_ids.add(self.own_user_id)
        except Exception as exc:
            warnings.append(f"profile lookup failed: {exc}")
        try:
            docs = self._resource_objects("documents")
            for doc in docs:
                if doc.get("id") is not None:
                    self.allowed_mutation_ids.add(str(doc["id"]))
            if docs:
                warnings.append(
                    "pre-existing document id(s) allowlisted for a no-op update_document "
                    "coverage call (verify_document_unchanged contract re-reads the record)"
                )
        except Exception as exc:
            warnings.append(f"document allowlist discovery failed: {exc}")
        if full:
            self.snapshot_before = self.snapshot()
        self.tenant = None
        return warnings

    def tenant_token(self) -> str:
        return ""

    def teardown_tenant(self) -> list[str]:
        return []

    def residue(self, run_id: str) -> dict[str, Any]:
        prefix = f"MCPAudit-{run_id}"
        counts: dict[str, int] = {}
        examples: dict[str, list[str]] = {}
        errors: dict[str, str] = {}
        count_diffs: dict[str, dict[str, int]] = {}
        missing_pre_existing: dict[str, list[str]] = {}
        ident_fields = ("name", "subject", "title", "login", "identifier", "comment", "page")
        current_snapshot = self.snapshot()
        for resource in self.resources:
            try:
                objs = self._resource_objects(resource)
            except Exception as exc:
                errors[resource] = str(exc)
                continue
            matched: list[str] = []
            for obj in objs:
                for field in ident_fields:
                    value = obj.get(field)
                    if isinstance(value, str) and value.startswith(prefix):
                        matched.append(f"{field}={value[:80]}")
                        break
            counts[resource] = len(matched)
            if matched:
                examples[resource] = matched[:5]
            before = self.snapshot_before.get(resource)
            if before is not None:
                after = current_snapshot.get(resource, {"count": len(objs), "ids": set()})
                if before["count"] != after["count"]:
                    count_diffs[resource] = {
                        "before": before["count"],
                        "after": after["count"],
                    }
                missing = sorted(before["ids"] - after["ids"])
                if missing:
                    missing_pre_existing[resource] = missing[:10]
        return {
            "prefix": prefix,
            "counts": counts,
            "examples": examples,
            "errors": errors,
            "count_diffs": count_diffs,
            "missing_pre_existing": missing_pre_existing,
            "side_effects": {
                "notifications": (
                    "Notification count may change when mention work packages are created "
                    "for notification-tool coverage; documented backend side effect."
                ),
            },
        }

    def close(self) -> None:
        self.client.close()
