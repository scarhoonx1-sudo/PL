"""Single-group and multi-group management with defensive GC FETCH normalization."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from account_manager.service import AccountService
from database import session_scope
from integrations.registry import IntegrationRegistry
from logging_system.event_bus import event_bus
from models.account import IGAccount
from models.group import IGGroup
from security.crypto import CryptoError
from security.validators import ValidationError, validate_group_name, validate_thread_id


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _safe_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        parsed = int(val)
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError):
        return None


def _normalize_fetched_item(raw: Any) -> dict[str, Any] | None:
    """Defensively normalize an API group item regardless of missing/unexpected fields."""
    if not isinstance(raw, dict):
        return None
    raw_id = raw.get("thread_id") or raw.get("id") or raw.get("conversation_id")
    valid, cleaned_id, note = validate_thread_id(raw_id)
    if not valid:
        return None

    name_val = raw.get("name") or raw.get("thread_title") or raw.get("title") or ""
    name = str(name_val).strip()[:200] if name_val is not None else ""
    member_count = _safe_int(raw.get("member_count"))
    is_admin = raw.get("is_admin") if isinstance(raw.get("is_admin"), bool) else None
    is_group = raw.get("is_group") if isinstance(raw.get("is_group"), bool) else True
    meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}

    return {
        "thread_id": cleaned_id,
        "name": name,
        "member_count": member_count,
        "is_admin": is_admin,
        "is_group": is_group,
        "metadata": meta,
        "validation_note": note,
    }


class GroupService:
    def __init__(self, account_service: AccountService, registry: IntegrationRegistry) -> None:
        self.account_service = account_service
        self.registry = registry

    def list_groups(
        self,
        account_id: int,
        *,
        source: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            query = db.query(IGGroup).filter(IGGroup.account_id == account_id)
            if source in {"manual", "fetched"}:
                query = query.filter(IGGroup.source == source)
            rows = query.order_by(IGGroup.created_at.desc()).all()
            items = [r.to_dict() for r in rows]

        if search and search.strip():
            needle = search.strip().lower()
            items = [
                g
                for g in items
                if needle in g["name"].lower() or needle in g["thread_id"].lower()
            ]
        return items

    def add_manual_groups(self, account_id: int, entries: list[dict[str, Any] | str]) -> dict[str, Any]:
        if not isinstance(entries, list) or not entries:
            raise ValidationError("Provide at least one group/thread ID.")

        added: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        invalid: list[dict[str, str]] = []

        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            username = acc.username

            for entry in entries:
                if isinstance(entry, str):
                    raw_id = entry
                    raw_name = ""
                elif isinstance(entry, dict):
                    raw_id = entry.get("thread_id") or entry.get("id") or ""
                    raw_name = entry.get("name") or ""
                else:
                    invalid.append({"thread_id": str(entry)[:40], "reason": "Invalid entry format."})
                    continue

                is_valid, cleaned_id, note = validate_thread_id(raw_id)
                if not is_valid:
                    invalid.append({"thread_id": str(raw_id)[:64], "reason": note})
                    continue

                try:
                    clean_name = validate_group_name(raw_name, required=False)
                except ValidationError as exc:
                    invalid.append({"thread_id": cleaned_id, "reason": str(exc)})
                    continue

                existing = (
                    db.query(IGGroup)
                    .filter(IGGroup.account_id == account_id, IGGroup.thread_id == cleaned_id)
                    .first()
                )
                if existing is not None:
                    if clean_name and not existing.name:
                        existing.name = clean_name
                    skipped.append({"thread_id": cleaned_id, "reason": "Already saved for this account."})
                    continue

                group = IGGroup(
                    account_id=account_id,
                    thread_id=cleaned_id,
                    name=clean_name,
                    source="manual",
                    is_group=True,
                    is_valid=True,
                    validation_note=note,
                    selected_for_messaging=True,
                    selected_for_rename=False,
                )
                db.add(group)
                db.flush()
                added.append(group.to_dict())

        event_bus.emit(
            f"Manual group save completed: {len(added)} added, {len(skipped)} duplicate, {len(invalid)} invalid.",
            level="info" if not invalid else "warning",
            category="groups",
            account_id=account_id,
            account_username=username,
        )
        return {"added": added, "skipped": skipped, "invalid": invalid}

    def fetch_groups(self, account_id: int) -> dict[str, Any]:
        """Execute GC FETCH via the account's configured integration adapter."""
        try:
            creds, method, integration_type, username = self.account_service.decrypt_account_credentials(account_id)
        except CryptoError as exc:
            event_bus.emit(str(exc), level="error", category="groups", account_id=account_id)
            return {"ok": False, "error": str(exc), "error_category": "config_error", "groups": []}

        adapter = self.registry.get(integration_type)
        event_bus.emit(
            f"GC FETCH started via {adapter.display_name}...",
            level="info",
            category="groups",
            account_id=account_id,
            account_username=username,
        )
        res = adapter.fetch_groups(creds, method)
        if not res.ok:
            self.account_service.mark_runtime_error(
                account_id,
                res.error_category,
                res.error_message,
                res.reconnect_instructions,
            )
            event_bus.emit(
                f"GC FETCH failed: {res.error_message}",
                level="error",
                category="groups",
                account_id=account_id,
                account_username=username,
                http_status=res.http_status,
            )
            return {**res.to_error_dict(), "groups": []}

        raw_list = res.data if isinstance(res.data, list) else []
        invalid_count = 0
        now = _utcnow()
        saved_count = 0
        updated_count = 0

        with session_scope() as db:
            for raw_item in raw_list:
                normalized = _normalize_fetched_item(raw_item)
                if normalized is None:
                    invalid_count += 1
                    continue
                existing = (
                    db.query(IGGroup)
                    .filter(IGGroup.account_id == account_id, IGGroup.thread_id == normalized["thread_id"])
                    .first()
                )
                if existing is not None:
                    if normalized["name"]:
                        existing.name = normalized["name"]
                    existing.member_count = normalized["member_count"]
                    existing.is_admin = normalized["is_admin"]
                    existing.is_group = normalized["is_group"]
                    existing.metadata_json = json.dumps(normalized["metadata"])
                    existing.last_synced_at = now
                    existing.is_valid = True
                    existing.validation_note = normalized["validation_note"]
                    updated_count += 1
                else:
                    row = IGGroup(
                        account_id=account_id,
                        thread_id=normalized["thread_id"],
                        name=normalized["name"],
                        source="fetched",
                        member_count=normalized["member_count"],
                        is_admin=normalized["is_admin"],
                        is_group=normalized["is_group"],
                        metadata_json=json.dumps(normalized["metadata"]),
                        last_synced_at=now,
                        is_valid=True,
                        validation_note=normalized["validation_note"],
                    )
                    db.add(row)
                    saved_count += 1

        groups = self.list_groups(account_id)
        event_bus.emit(
            f"GC FETCH completed: {saved_count} new, {updated_count} updated, {invalid_count} skipped invalid.",
            level="success",
            category="groups",
            account_id=account_id,
            account_username=username,
            http_status=res.http_status,
        )
        return {
            "ok": True,
            "new_count": saved_count,
            "updated_count": updated_count,
            "skipped_invalid": invalid_count,
            "groups": groups,
        }

    def fetch_group_details(self, account_id: int, thread_id: str) -> dict[str, Any]:
        is_valid, cleaned_id, note = validate_thread_id(thread_id)
        if not is_valid:
            return {"ok": False, "error": note, "error_category": "invalid_input"}

        try:
            creds, method, integration_type, username = self.account_service.decrypt_account_credentials(account_id)
        except CryptoError as exc:
            return {"ok": False, "error": str(exc), "error_category": "config_error"}

        adapter = self.registry.get(integration_type)
        res = adapter.fetch_group_details(creds, method, cleaned_id)
        if not res.ok:
            self.account_service.mark_runtime_error(
                account_id,
                res.error_category,
                res.error_message,
                res.reconnect_instructions,
            )
            event_bus.emit(
                f"Group details lookup failed ({cleaned_id}): {res.error_message}",
                level="error",
                category="groups",
                account_id=account_id,
                account_username=username,
                http_status=res.http_status,
            )
            return res.to_error_dict()

        normalized = _normalize_fetched_item(res.data)
        if normalized is None:
            return {
                "ok": False,
                "error": "API returned invalid group details structure.",
                "error_category": "api_error",
            }

        with session_scope() as db:
            existing = (
                db.query(IGGroup)
                .filter(IGGroup.account_id == account_id, IGGroup.thread_id == cleaned_id)
                .first()
            )
            now = _utcnow()
            if existing:
                if normalized["name"]:
                    existing.name = normalized["name"]
                existing.member_count = normalized["member_count"]
                existing.is_admin = normalized["is_admin"]
                existing.is_group = normalized["is_group"]
                existing.metadata_json = json.dumps(normalized["metadata"])
                existing.last_synced_at = now
                group_dict = existing.to_dict()
            else:
                group_dict = {
                    **normalized,
                    "raw_name": normalized["name"],
                    "source": "fetched",
                    "is_valid": True,
                }
        event_bus.emit(
            f"Fetched details for group {cleaned_id} ({normalized['name'] or 'unnamed'}).",
            level="success",
            category="groups",
            account_id=account_id,
            account_username=username,
            http_status=res.http_status,
        )
        return {"ok": True, "group": group_dict}

    def update_selection(
        self,
        account_id: int,
        *,
        purpose: str,
        selected_group_ids: list[int] | None = None,
        selected_thread_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        if purpose not in {"messaging", "rename"}:
            raise ValidationError("Purpose must be 'messaging' or 'rename'.")

        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            rows = db.query(IGGroup).filter(IGGroup.account_id == account_id).all()
            id_set = {int(x) for x in (selected_group_ids or []) if str(x).isdigit()}
            tid_set = {str(x).strip() for x in (selected_thread_ids or []) if str(x).strip()}
            selected_count = 0
            for row in rows:
                is_sel = (row.id in id_set) or (row.thread_id in tid_set)
                if purpose == "messaging":
                    row.selected_for_messaging = is_sel
                else:
                    row.selected_for_rename = is_sel
                if is_sel:
                    selected_count += 1
            username = acc.username

        event_bus.emit(
            f"Saved {selected_count} selected group(s) for {purpose}.",
            level="info",
            category="groups",
            account_id=account_id,
            account_username=username,
        )
        return {"ok": True, "purpose": purpose, "selected_count": selected_count}

    def delete_group(self, account_id: int, group_id: int) -> None:
        with session_scope() as db:
            row = (
                db.query(IGGroup)
                .filter(IGGroup.account_id == account_id, IGGroup.id == group_id)
                .first()
            )
            if row is None:
                raise ValidationError("Group not found for this account.")
            db.delete(row)
