"""Lightweight SessionManager compatibility shim for backend tests.

The backend test suite imports a few pure helper methods from the browser
service's ``SessionManager``. The backend container only mounts the
``backend`` directory, so these tests need a small local implementation that
matches the browser-service behavior closely enough for unit coverage.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class SessionManager:
    @staticmethod
    def _truncate_text(value: Any, limit: int = 80) -> str:
        text = str(value).strip()
        if len(text) <= limit:
            return text
        return f"{text[:limit]}..."

    @staticmethod
    def _default_todo_state(task_started_at: str | None = None) -> dict:
        return {
            "items": [],
            "task_started_at": task_started_at,
            "last_updated_at": None,
            "source": "system",
        }

    @classmethod
    def _normalize_todo_items(cls, todos: list[dict] | None) -> list[dict]:
        if not todos:
            return []

        normalized: list[dict] = []
        seen_ids: set[str] = set()
        in_progress_count = 0

        for raw_todo in todos:
            if hasattr(raw_todo, "model_dump"):
                raw = raw_todo.model_dump(exclude_none=True)
            elif isinstance(raw_todo, dict):
                raw = {k: v for k, v in raw_todo.items() if v is not None}
            else:
                raise ValueError("Each todo must be an object")

            todo_id = cls._truncate_text(raw.get("id", ""), 120)
            content = cls._truncate_text(raw.get("content", ""), 240)
            status = raw.get("status")
            if not todo_id:
                raise ValueError("Each todo must include a non-empty id")
            if todo_id in seen_ids:
                raise ValueError(f"Duplicate todo id: {todo_id}")
            if not content:
                raise ValueError(f"Todo '{todo_id}' must include non-empty content")
            if status not in {
                "pending",
                "in_progress",
                "completed",
                "blocked",
                "failed",
                "skipped",
            }:
                raise ValueError(f"Todo '{todo_id}' has invalid status '{status}'")

            seen_ids.add(todo_id)
            if status == "in_progress":
                in_progress_count += 1

            normalized.append(
                {
                    "id": todo_id,
                    "content": content,
                    "status": status,
                    "evidence": cls._truncate_text(raw.get("evidence", ""), 240)
                    or None,
                    "url": cls._truncate_text(raw.get("url", ""), 240) or None,
                    "file_path": cls._truncate_text(raw.get("file_path", ""), 240)
                    or None,
                }
            )

        if in_progress_count > 1:
            raise ValueError("At most one todo may be in_progress")

        return normalized

    @staticmethod
    def _merge_todo_items(current_items: list[dict], incoming_items: list[dict]) -> list[dict]:
        merged: list[dict] = []
        incoming_by_id = {item["id"]: item for item in incoming_items}

        for item in current_items:
            replacement = incoming_by_id.pop(item["id"], None)
            merged.append(replacement or item)

        if incoming_by_id:
            merged.extend(incoming_by_id.values())

        return merged

    @classmethod
    def _apply_todo_update(
        cls,
        current_state: dict | None,
        todos: list[dict] | None,
        *,
        merge: bool,
        source: str = "agent",
        updated_at: str | None = None,
    ) -> dict:
        normalized_items = cls._normalize_todo_items(todos)
        now_iso = updated_at or datetime.utcnow().isoformat()
        base_state = cls._default_todo_state(task_started_at=now_iso)
        if isinstance(current_state, dict):
            base_state.update(
                {k: v for k, v in current_state.items() if k in base_state}
            )

        current_items = [
            item
            for item in base_state.get("items", [])
            if isinstance(item, dict) and item.get("id")
        ]
        next_items = (
            cls._merge_todo_items(current_items, normalized_items)
            if merge
            else normalized_items
        )

        in_progress_count = sum(
            1 for item in next_items if item.get("status") == "in_progress"
        )
        if in_progress_count > 1:
            raise ValueError("At most one todo may be in_progress")

        return {
            "items": next_items,
            "task_started_at": base_state.get("task_started_at") or now_iso,
            "last_updated_at": now_iso,
            "source": source,
        }

    @staticmethod
    def _todo_summary(state: dict | None) -> dict:
        items = state.get("items", []) if isinstance(state, dict) else []
        counts: dict[str, int] = {}
        for item in items:
            status = item.get("status", "pending")
            counts[status] = counts.get(status, 0) + 1
        return {
            "items": items,
            "counts": counts,
            "task_started_at": (
                state.get("task_started_at") if isinstance(state, dict) else None
            ),
            "last_updated_at": (
                state.get("last_updated_at") if isinstance(state, dict) else None
            ),
            "source": state.get("source") if isinstance(state, dict) else None,
        }

    @staticmethod
    def _normalize_final_result_text(value: Any) -> str | None:
        if value is None:
            return None

        if isinstance(value, str):
            text = value.strip()
        elif isinstance(value, dict):
            text = json.dumps(value, ensure_ascii=False).strip()
        elif isinstance(value, (list, tuple)):
            parts = [str(item).strip() for item in value if str(item).strip()]
            text = "\n".join(parts).strip()
        else:
            text = str(value).strip()

        return text or None

    @classmethod
    def _extract_final_result_text(cls, history) -> str | None:
        if history is None or not hasattr(history, "final_result"):
            return None

        try:
            final_result = history.final_result()
        except Exception:
            return None

        return cls._normalize_final_result_text(final_result)

    @staticmethod
    def _task_started_timestamp(session) -> float | None:
        task_started_at = getattr(session, "task_started_at", None)
        if task_started_at is None:
            return None
        if hasattr(task_started_at, "timestamp"):
            try:
                return float(task_started_at.timestamp())
            except Exception:
                return None
        return None

    @staticmethod
    def _collect_downloaded_files(
        downloads_path: str | Path | None,
        *,
        limit: int | None = None,
        since_ts: float | None = None,
    ) -> list[str]:
        files = SessionManager._iter_download_paths(
            downloads_path, limit=limit, since_ts=since_ts
        )
        return [path.name for path in files]

    @staticmethod
    def _collect_downloaded_file_paths(
        downloads_path: str | Path | None,
        *,
        limit: int | None = None,
        since_ts: float | None = None,
    ) -> list[str]:
        files = SessionManager._iter_download_paths(
            downloads_path, limit=limit, since_ts=since_ts
        )
        return [str(path) for path in files]

    @staticmethod
    def _iter_download_paths(
        downloads_path: str | Path | None,
        *,
        limit: int | None,
        since_ts: float | None,
    ) -> list[Path]:
        if not downloads_path:
            return []
        root = Path(downloads_path)
        if not root.exists():
            return []

        files = [path for path in root.iterdir() if path.is_file()]
        if since_ts is not None:
            files = [path for path in files if path.stat().st_mtime >= since_ts]
        files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        if limit is not None:
            files = files[:limit]
        return files

    @staticmethod
    def _collect_debug_artifacts(
        downloads_path: str | Path | None,
        *,
        expected_paths=None,
        limit: int | None = None,
        since_ts: float | None = None,
        include_invalid_videos: bool = False,
    ) -> list[dict]:
        return []

    @staticmethod
    def _collect_actions(history) -> list[str]:
        return []

    @staticmethod
    def _collect_visited_urls(history) -> list[str]:
        return []

    @staticmethod
    def _collect_error_notes(history, *, error: str | None = None) -> list[str]:
        return [error] if error else []

    @staticmethod
    def _build_task_summary(report: dict) -> str:
        final_result = report.get("final_result")
        if isinstance(final_result, str) and final_result.strip():
            return final_result.strip()
        status = report.get("status")
        return f"Browser task {status}." if status else ""

    def _build_task_report(
        self,
        session,
        history=None,
        *,
        status: str,
        error: str | None = None,
    ) -> dict:
        final_result = self._extract_final_result_text(history)
        task_since_ts = self._task_started_timestamp(session)
        task_run_id = getattr(session, "task_run_id", None)
        task_started_at = getattr(session, "task_started_at", None)
        input_history = list(getattr(session, "input_history", [])[-3:])
        todo_state = getattr(session, "todo_state", {})

        report = {
            "summary": "",
            "status": status,
            "task_run_id": task_run_id,
            "task_started_at": (
                task_started_at.isoformat()
                if task_started_at is not None and hasattr(task_started_at, "isoformat")
                else None
            ),
            "actions": self._collect_actions(history),
            "visited_urls": self._collect_visited_urls(history),
            "downloaded_files": self._collect_downloaded_files(
                session.downloads_path,
                limit=24,
                since_ts=task_since_ts,
            ),
            "downloaded_file_paths": self._collect_downloaded_file_paths(
                session.downloads_path,
                limit=24,
                since_ts=task_since_ts,
            ),
            "all_downloaded_files": self._collect_downloaded_files(
                session.downloads_path,
                limit=None,
                since_ts=None,
            ),
            "all_downloaded_file_paths": self._collect_downloaded_file_paths(
                session.downloads_path,
                limit=None,
                since_ts=None,
            ),
            "debug_artifacts": self._collect_debug_artifacts(
                session.downloads_path,
                expected_paths=getattr(session, "browser_debug_paths", {}),
                limit=32,
                since_ts=task_since_ts,
            ),
            "all_debug_artifacts": self._collect_debug_artifacts(
                session.downloads_path,
                expected_paths=getattr(session, "browser_debug_paths", {}),
                limit=None,
                since_ts=None,
                include_invalid_videos=True,
            ),
            "user_inputs": input_history,
            "errors": self._collect_error_notes(history, error=error),
            "stats": {"steps": 0, "duration_seconds": None},
            "todos": self._todo_summary(todo_state),
            "fresh_start": {
                "requested": getattr(session, "fresh_start_requested", False),
                "succeeded": getattr(session, "fresh_start_succeeded", False),
                "reason": getattr(session, "fresh_start_reason", None),
            },
        }
        if final_result:
            report["final_result"] = final_result
        if getattr(session, "debug_snapshot", None):
            report["debug_snapshot"] = session.debug_snapshot
        report["summary"] = self._build_task_summary(report)
        return report
