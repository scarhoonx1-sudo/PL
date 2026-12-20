"""Dashboard statistics and history query service."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func

from database import session_scope
from integrations.registry import IntegrationRegistry
from models.account import IGAccount
from models.group import IGGroup
from models.history import MessageLog
from models.task import Task
from task_manager.manager import ACTIVE_STATUSES


class DashboardService:
    def __init__(self, registry: IntegrationRegistry) -> None:
        self.registry = registry

    def get_stats(self) -> dict[str, Any]:
        with session_scope() as db:
            total_accounts = db.query(func.count(IGAccount.id)).scalar() or 0
            connected_accounts = (
                db.query(func.count(IGAccount.id))
                .filter(IGAccount.connection_status == "connected")
                .scalar()
                or 0
            )
            attention_accounts = (
                db.query(func.count(IGAccount.id))
                .filter(IGAccount.connection_status.in_(["expired", "challenge_required", "error"]))
                .scalar()
                or 0
            )
            total_groups = db.query(func.count(IGGroup.id)).scalar() or 0
            active_tasks = (
                db.query(func.count(Task.id))
                .filter(Task.status.in_(list(ACTIVE_STATUSES)))
                .scalar()
                or 0
            )
            total_tasks = db.query(func.count(Task.id)).scalar() or 0
            messages_sent = (
                db.query(func.count(MessageLog.id))
                .filter(MessageLog.operation_type == "message", MessageLog.status == "success")
                .scalar()
                or 0
            )
            messages_failed = (
                db.query(func.count(MessageLog.id))
                .filter(MessageLog.operation_type == "message", MessageLog.status == "failed")
                .scalar()
                or 0
            )
            renames_ok = (
                db.query(func.count(MessageLog.id))
                .filter(MessageLog.operation_type == "rename", MessageLog.status == "success")
                .scalar()
                or 0
            )
            renames_failed = (
                db.query(func.count(MessageLog.id))
                .filter(MessageLog.operation_type == "rename", MessageLog.status == "failed")
                .scalar()
                or 0
            )

        integrations = self.registry.list_status()
        available_integrations = [i for i in integrations if i.get("available")]
        return {
            "accounts": {
                "total": total_accounts,
                "connected": connected_accounts,
                "attention": attention_accounts,
            },
            "groups": {
                "total": total_groups,
            },
            "tasks": {
                "active": active_tasks,
                "total": total_tasks,
            },
            "messages": {
                "success": messages_sent,
                "failed": messages_failed,
            },
            "renames": {
                "success": renames_ok,
                "failed": renames_failed,
            },
            "integrations": {
                "available_count": len(available_integrations),
                "total_evaluated": len(integrations),
                "items": integrations,
            },
        }

    def get_history(
        self,
        *,
        account_id: int | None = None,
        operation_type: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        with session_scope() as db:
            query = db.query(MessageLog)
            if account_id is not None:
                query = query.filter(MessageLog.account_id == account_id)
            if operation_type in {"message", "rename"}:
                query = query.filter(MessageLog.operation_type == operation_type)
            if status in {"success", "failed"}:
                query = query.filter(MessageLog.status == status)
            rows = query.order_by(MessageLog.id.desc()).limit(max(1, min(limit, 500))).all()
            return [r.to_dict() for r in rows]
