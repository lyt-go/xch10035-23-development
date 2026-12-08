"""终测交割台账：死亡登记回执、终测交割回执、班次任务与巡护申请的持久化。

设计要点：

- 与通用模块的 JSON 仓库共用同一个 SQLite 文件，但使用独立表，互不影响既有 20 个模块。
- ``death_receipts.tree_code`` 唯一：一棵树在交错上报/重复点击/并发请求下只产生一个
  生效死亡登记，重复办理返回原回执。
- ``final_receipts.tree_code`` 唯一：一个死亡案只开具一张生效终测交割回执，
  浏览器中断、服务重启后均可按古树编号原样恢复。
- 所有业务对象同时保存 JSON 快照（``payload``），查询接口直接还原回执全貌。
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from typing import Any

from app.store import store

# 台账写操作的进程内串行锁；跨进程由 SQLite 的 BEGIN IMMEDIATE + 唯一约束兜底。
_LEDGER_LOCK = threading.RLock()


def now_text() -> str:
    """统一的服务端时间戳文本。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_event_time(value: Any) -> datetime | None:
    """把场景中常见的时间写法解析为 datetime。

    支持 ``2026-12-07 10:00:00``、``2026-12-07T10:00``、``2026/12/07 10:00``
    以及仅含 ``HH:MM`` 的现场时间（按当天日期补全，覆盖 09:54 / 10:00 / 10:03）。
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip().replace("T", " ")
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
        "%Y年%m月%d日 %H:%M:%S",
        "%Y年%m月%d日 %H:%M",
        "%Y年%m月%d日",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", text)
    if match:
        today = datetime.now()
        return today.replace(
            hour=int(match.group(1)),
            minute=int(match.group(2)),
            second=int(match.group(3) or 0),
            microsecond=0,
        )
    return None


def normalize_time_text(value: Any, default: datetime | None = None) -> str:
    """归一化为 ``YYYY-MM-DD HH:MM:SS``；无法解析时用 default 或当前时间。"""
    parsed = parse_event_time(value)
    if parsed is None:
        parsed = default or datetime.now()
    return parsed.strftime("%Y-%m-%d %H:%M:%S")


def safe_code(code: str) -> str:
    """把古树编号/回执编号片段清洗成可入编号的 ASCII 片段。"""
    return re.sub(r"[^0-9A-Za-z]+", "", str(code or "")).upper() or "TREE"


class DeliveryLedger:
    """终测交割相关回执与班次资源的 SQLite 台账。"""

    def __init__(self, db_path: str | None = None):
        self.path = db_path or str(store.path)
        self._init_tables()

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def _init_tables(self) -> None:
        with _LEDGER_LOCK, closing(self.connect()) as db, db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS death_receipts (
                    tree_code TEXT PRIMARY KEY,
                    tree_id INTEGER,
                    receipt_no TEXT UNIQUE,
                    death_time TEXT NOT NULL,
                    reporter TEXT,
                    source TEXT,
                    remark TEXT,
                    idempotency_key TEXT UNIQUE,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS final_receipts (
                    tree_code TEXT PRIMARY KEY,
                    receipt_no TEXT UNIQUE,
                    death_receipt_no TEXT,
                    status TEXT,
                    adopted_obs_id INTEGER,
                    adopted_obs_no TEXT,
                    decision TEXT,
                    keep_shift INTEGER,
                    handler TEXT,
                    conclusion TEXT,
                    growth_verdict TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS shift_tasks (
                    task_no TEXT PRIMARY KEY,
                    task_kind TEXT NOT NULL DEFAULT '巡护任务',
                    tree_code TEXT NOT NULL,
                    shift_date TEXT,
                    shift_name TEXT,
                    ranger TEXT,
                    successor TEXT,
                    state TEXT NOT NULL,
                    close_requested INTEGER NOT NULL DEFAULT 0,
                    related_death_no TEXT,
                    related_final_no TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS patrol_applications (
                    app_no TEXT PRIMARY KEY,
                    tree_code TEXT NOT NULL,
                    tree_name TEXT,
                    shift_date TEXT,
                    shift_name TEXT,
                    requested_ranger TEXT,
                    assigned_ranger TEXT,
                    state TEXT NOT NULL,
                    applicant TEXT,
                    remark TEXT,
                    applied_at TEXT,
                    assigned_at TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS case_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tree_code TEXT NOT NULL,
                    at TEXT NOT NULL,
                    actor TEXT,
                    action TEXT NOT NULL,
                    detail TEXT,
                    receipt_no TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_case_events_tree ON case_events(tree_code, id);
                CREATE INDEX IF NOT EXISTS idx_shift_ranger ON shift_tasks(ranger, shift_date, state);
                """
            )

    # ------------------------------------------------------------------ events
    def add_event(
        self,
        tree_code: str,
        action: str,
        detail: str = "",
        actor: str = "",
        receipt_no: str = "",
        at: str | None = None,
    ) -> dict[str, Any]:
        event = {
            "id": None,
            "tree_code": tree_code,
            "at": at or now_text(),
            "actor": actor or "系统",
            "action": action,
            "detail": detail,
            "receipt_no": receipt_no,
        }
        with _LEDGER_LOCK, closing(self.connect()) as db, db:
            cur = db.execute(
                "INSERT INTO case_events (tree_code, at, actor, action, detail, receipt_no) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (event["tree_code"], event["at"], event["actor"], event["action"],
                 event["detail"], event["receipt_no"]),
            )
            event["id"] = int(cur.lastrowid)
        return event

    def list_events(self, tree_code: str) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT id, tree_code, at, actor, action, detail, receipt_no "
                "FROM case_events WHERE tree_code = ? ORDER BY id",
                (tree_code,),
            ).fetchall()
        return [
            {
                "id": row[0],
                "tree_code": row[1],
                "at": row[2],
                "actor": row[3],
                "action": row[4],
                "detail": row[5] or "",
                "receipt_no": row[6] or "",
            }
            for row in rows
        ]

    # ------------------------------------------------------------- death receipt
    def insert_death_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        """插入生效死亡登记回执；唯一约束冲突时抛出 sqlite3.IntegrityError。"""
        ts = receipt.get("created_at") or now_text()
        record = {
            "tree_code": receipt["tree_code"],
            "tree_id": receipt.get("tree_id"),
            "receipt_no": receipt["receipt_no"],
            "death_time": receipt["death_time"],
            "reporter": receipt.get("reporter", ""),
            "source": receipt.get("source", ""),
            "remark": receipt.get("remark", ""),
            "idempotency_key": receipt.get("idempotency_key"),
            "payload": json.dumps(receipt, ensure_ascii=False),
            "created_at": ts,
            "updated_at": ts,
        }
        with _LEDGER_LOCK, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO death_receipts (tree_code, tree_id, receipt_no, death_time, "
                "reporter, source, remark, idempotency_key, payload, created_at, updated_at) "
                "VALUES (:tree_code, :tree_id, :receipt_no, :death_time, :reporter, :source, "
                ":remark, :idempotency_key, :payload, :created_at, :updated_at)",
                record,
            )
        return receipt

    def get_death_receipt(self, tree_code: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT payload FROM death_receipts WHERE tree_code = ?", (tree_code,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def get_death_receipt_by_idempotency(self, key: str) -> dict[str, Any] | None:
        if not key:
            return None
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT payload FROM death_receipts WHERE idempotency_key = ?", (key,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def list_death_receipts(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT payload FROM death_receipts ORDER BY death_time DESC, tree_code"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    # ------------------------------------------------------------ final receipt
    def upsert_final_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        ts = receipt.get("issued_at") or receipt.get("created_at") or now_text()
        with _LEDGER_LOCK, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO final_receipts (tree_code, receipt_no, death_receipt_no, status, "
                "adopted_obs_id, adopted_obs_no, decision, keep_shift, handler, conclusion, "
                "growth_verdict, payload, created_at, updated_at) "
                "VALUES (:tree_code, :receipt_no, :death_receipt_no, :status, :adopted_obs_id, "
                ":adopted_obs_no, :decision, :keep_shift, :handler, :conclusion, :growth_verdict, "
                ":payload, :created_at, :updated_at) "
                "ON CONFLICT(tree_code) DO UPDATE SET "
                "receipt_no=excluded.receipt_no, payload=excluded.payload, updated_at=excluded.updated_at",
                {
                    "tree_code": receipt["tree_code"],
                    "receipt_no": receipt["receipt_no"],
                    "death_receipt_no": receipt.get("death_receipt_no", ""),
                    "status": receipt.get("status", "已交割"),
                    "adopted_obs_id": receipt.get("adopted_obs_id"),
                    "adopted_obs_no": receipt.get("adopted_obs_no"),
                    "decision": receipt.get("decision", ""),
                    "keep_shift": 1 if receipt.get("keep_shift") else 0,
                    "handler": receipt.get("handler", ""),
                    "conclusion": receipt.get("conclusion", ""),
                    "growth_verdict": receipt.get("growth_verdict", ""),
                    "payload": json.dumps(receipt, ensure_ascii=False),
                    "created_at": receipt.get("created_at", ts),
                    "updated_at": ts,
                },
            )
        return receipt

    def get_final_receipt(self, tree_code: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT payload FROM final_receipts WHERE tree_code = ?", (tree_code,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def list_final_receipts(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT payload FROM final_receipts ORDER BY created_at DESC, tree_code"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    # -------------------------------------------------------------- shift tasks
    def upsert_shift_task(self, task: dict[str, Any]) -> dict[str, Any]:
        ts = now_text()
        payload = json.dumps(task, ensure_ascii=False)
        with _LEDGER_LOCK, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO shift_tasks (task_no, task_kind, tree_code, shift_date, shift_name, "
                "ranger, successor, state, close_requested, related_death_no, related_final_no, "
                "payload, created_at, updated_at) "
                "VALUES (:task_no, :task_kind, :tree_code, :shift_date, :shift_name, :ranger, "
                ":successor, :state, :close_requested, :related_death_no, :related_final_no, "
                ":payload, :created_at, :updated_at) "
                "ON CONFLICT(task_no) DO UPDATE SET task_kind=excluded.task_kind, "
                "tree_code=excluded.tree_code, shift_date=excluded.shift_date, "
                "shift_name=excluded.shift_name, ranger=excluded.ranger, successor=excluded.successor, "
                "state=excluded.state, close_requested=excluded.close_requested, "
                "related_death_no=excluded.related_death_no, related_final_no=excluded.related_final_no, "
                "payload=excluded.payload, updated_at=excluded.updated_at",
                {
                    "task_no": task["task_no"],
                    "task_kind": task.get("task_kind", "巡护任务"),
                    "tree_code": task["tree_code"],
                    "shift_date": task.get("shift_date", ""),
                    "shift_name": task.get("shift_name", ""),
                    "ranger": task.get("ranger", ""),
                    "successor": task.get("successor", ""),
                    "state": task["state"],
                    "close_requested": 1 if task.get("close_requested") else 0,
                    "related_death_no": task.get("related_death_no", ""),
                    "related_final_no": task.get("related_final_no", ""),
                    "payload": payload,
                    "created_at": task.get("created_at", ts),
                    "updated_at": ts,
                },
            )
        return task

    def get_shift_task(self, task_no: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT payload FROM shift_tasks WHERE task_no = ?", (task_no,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def list_shift_tasks(self, tree_code: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT payload FROM shift_tasks"
        params: tuple[Any, ...] = ()
        if tree_code:
            sql += " WHERE tree_code = ?"
            params = (tree_code,)
        sql += " ORDER BY shift_date, task_no"
        with closing(self.connect()) as db:
            rows = db.execute(sql, params).fetchall()
        return [json.loads(row[0]) for row in rows]

    def find_open_shift_task_for_ranger(
        self, ranger: str, shift_date: str, exclude_tree: str | None = None
    ) -> dict[str, Any] | None:
        """查找某巡护员在指定班次上尚未闭合/交接的任务（派班冲突判定用）。"""
        if not ranger:
            return None
        closed_states = {"已交付关闭", "原班继续交付-已闭合", "已交接", "已派班", "已完成"}
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT payload FROM shift_tasks WHERE ranger = ? AND shift_date = ?",
                (ranger, shift_date),
            ).fetchall()
        for row in rows:
            task = json.loads(row[0])
            if exclude_tree and task.get("tree_code") == exclude_tree:
                continue
            if task.get("state") not in closed_states:
                return task
        return None

    # ---------------------------------------------------------- patrol requests
    def upsert_patrol_application(self, app: dict[str, Any]) -> dict[str, Any]:
        ts = now_text()
        with _LEDGER_LOCK, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO patrol_applications (app_no, tree_code, tree_name, shift_date, "
                "shift_name, requested_ranger, assigned_ranger, state, applicant, remark, applied_at, "
                "assigned_at, payload, created_at, updated_at) "
                "VALUES (:app_no, :tree_code, :tree_name, :shift_date, :shift_name, :requested_ranger, "
                ":assigned_ranger, :state, :applicant, :remark, :applied_at, :assigned_at, :payload, "
                ":created_at, :updated_at) "
                "ON CONFLICT(app_no) DO UPDATE SET tree_code=excluded.tree_code, "
                "tree_name=excluded.tree_name, shift_date=excluded.shift_date, "
                "shift_name=excluded.shift_name, requested_ranger=excluded.requested_ranger, "
                "assigned_ranger=excluded.assigned_ranger, state=excluded.state, "
                "applicant=excluded.applicant, remark=excluded.remark, applied_at=excluded.applied_at, "
                "assigned_at=excluded.assigned_at, payload=excluded.payload, updated_at=excluded.updated_at",
                {
                    "app_no": app["app_no"],
                    "tree_code": app["tree_code"],
                    "tree_name": app.get("tree_name", ""),
                    "shift_date": app.get("shift_date", ""),
                    "shift_name": app.get("shift_name", ""),
                    "requested_ranger": app.get("requested_ranger", ""),
                    "assigned_ranger": app.get("assigned_ranger"),
                    "state": app["state"],
                    "applicant": app.get("applicant", ""),
                    "remark": app.get("remark", ""),
                    "applied_at": app.get("applied_at"),
                    "assigned_at": app.get("assigned_at"),
                    "payload": json.dumps(app, ensure_ascii=False),
                    "created_at": app.get("created_at", ts),
                    "updated_at": ts,
                },
            )
        return app

    def get_patrol_application(self, app_no: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT payload FROM patrol_applications WHERE app_no = ?", (app_no,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def list_patrol_applications(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT payload FROM patrol_applications ORDER BY applied_at DESC, app_no"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]


ledger = DeliveryLedger()
