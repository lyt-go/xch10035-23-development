"""终测交割领域服务：死亡登记回执 + 终测交割回执的接办、采用与处置。

业务主线（T6 场景）：

1. 巡护员 10:00 报告 T6 死亡 → 一棵树只生成一张生效死亡登记回执（幂等、可恢复），
   古树档案置为「已死亡」，同时建立当日中断的巡护班次任务。
2. 09:54 实测的 72cm 观测已采集但未回报，终测案卷把它作为「未归测量」查清并支持补报。
3. 10:03 事后误挂的测量带「事后误挂」标记，晚于死亡时刻，任何情况下都不能被终测采用，
   不能形成生长结论，更不能把已死亡古树恢复成「生长正常」。
4. 生长监测经办人开具终测交割回执：选定实际采用的死前观测编号，并决定
   「保留当班巡护任务继续交付」或「转接班人员另作历史补查」。
5. 原班任务闭合后，同一巡护员才能被派往同时申请该班巡护的邻树；未闭合时派班冲突被拒绝。
6. 未采用/误挂的观测由录入人员处置（驳回误挂、作废、隔离、标记未采用），全过程留痕，
   死亡回执与终测回执均持久化，刷新或重开浏览器后原样恢复。
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from typing import Any

from app.services.ledger import (
    DeliveryLedger,
    now_text,
    normalize_time_text,
    parse_event_time,
    safe_code,
)
from app.store import store


class DeliveryError(Exception):
    """业务校验失败：路由层统一转成 ``{ok: False, message}``。"""


# 观测的报送状态
REPORT_UNRETURNED = "未回报"
REPORT_RETURNED = "已回报"

# 观测在终测交割中的状态
DELIV_PENDING = "待核验"
DELIV_CANDIDATE = "可采用"
DELIV_ADOPTED = "已采用"
DELIV_UNADOPTED = "未采用"
DELIV_MISATTACH = "误挂待处置"
DELIV_REJECTED = "已驳回"
DELIV_VOID = "已作废"
DELIV_QUARANTINED = "已隔离"

DISPOSITION_MAP = {
    "驳回误挂": DELIV_REJECTED,
    "reject": DELIV_REJECTED,
    "作废": DELIV_VOID,
    "void": DELIV_VOID,
    "隔离待核": DELIV_QUARANTINED,
    "quarantine": DELIV_QUARANTINED,
    "标记未采用": DELIV_UNADOPTED,
    "unadopted": DELIV_UNADOPTED,
}
DISPOSITION_LABELS = list(DISPOSITION_MAP.keys())[:4] + ["标记未采用"]

# 观测性质
KIND_PRE_DEATH = "死前实测"
KIND_POST_DEATH = "事后误挂"
KIND_ROUTINE = "常规监测"

# 终测班次决定
DECISION_KEEP = "保留当班继续交付"
DECISION_HANDOVER = "转接班历史补查"

# 班次任务状态
TASK_INTERRUPTED = "中断待交割"
TASK_CLOSED = "已交付关闭"
TASK_HANDED_OVER = "已交接"
TASK_SUPPLEMENT = "待历史补查"
TASK_DISPATCHED = "已派班"

APP_PENDING = "待派班"
APP_ASSIGNED = "已派班"

CLOSED_TASK_STATES = {TASK_CLOSED, "原班继续交付-已闭合", TASK_HANDED_OVER, TASK_DISPATCHED, "已完成"}

# 终测后的生长结论口径：死亡树绝不允许回到生长正常
GROWTH_VERDICT_DEATH = "死亡前终测归档·不恢复生长正常"


class FinalDeliveryService:
    """终测交割案卷的聚合与动作编排。"""

    def __init__(self, ledger: DeliveryLedger | None = None):
        self.ledger = ledger or DeliveryLedger()

    # ------------------------------------------------------------------ code
    def resolve_tree_code(self, code: str | None) -> str:
        """把 ``T6`` / ``TREE-0006`` / 别名 / 编号解析为档案中的规范古树编号。"""
        if code is None or str(code).strip() == "":
            raise DeliveryError("缺少古树编号")
        raw = str(code).strip()
        rows = store.rows("tree_register")
        for row in rows:
            if row.get("古树编号") == raw or row.get("别名") == raw:
                return str(row["古树编号"])
        match = re.fullmatch(r"[Tt](\d{1,3})", raw)
        if match:
            candidate = f"TREE-{int(match.group(1)):04d}"
            for row in rows:
                if row.get("古树编号") == candidate:
                    return candidate
        folded = raw.casefold()
        for row in rows:
            if str(row.get("古树编号", "")).casefold() == folded:
                return str(row["古树编号"])
        # 档案里还没有该树，但台账已有案卷（例如只走了回执接口），按原码处理
        if self.ledger.get_death_receipt(raw) or self.ledger.get_final_receipt(raw):
            return raw
        return raw

    def get_tree(self, tree_code: str) -> dict[str, Any] | None:
        canonical = self.resolve_tree_code(tree_code)
        return next(
            (row for row in store.rows("tree_register") if row.get("古树编号") == canonical),
            None,
        )

    # ------------------------------------------------------------- observation
    @staticmethod
    def observation_measure_at(row: dict[str, Any]) -> datetime | None:
        for field in ("实测时间", "挂接时间", "测量时间", "监测日期"):
            parsed = parse_event_time(row.get(field))
            if parsed is not None:
                return parsed
        return None

    @staticmethod
    def observation_value_cm(row: dict[str, Any]) -> float | None:
        raw = row.get("测量值CM")
        if isinstance(raw, (int, float)):
            return float(raw)
        if isinstance(raw, str) and raw.strip():
            try:
                return float(re.sub(r"[^\d.\-]", "", raw))
            except ValueError:
                pass
        for field in ("新梢长度", "测量值文本", "测量值"):
            value = row.get(field)
            if value is None:
                continue
            match = re.search(r"-?\d+(?:\.\d+)?", str(value))
            if match:
                try:
                    return float(match.group(0))
                except ValueError:
                    continue
        return None

    def _observation_kind(self, row: dict[str, Any], death_dt: datetime | None) -> str:
        kind = str(row.get("观测性质") or "").strip()
        measure_dt = self.observation_measure_at(row)
        if kind == KIND_POST_DEATH or row.get("误挂标记") is True or row.get("misattached") is True:
            return KIND_POST_DEATH
        if kind == KIND_PRE_DEATH:
            # 标记与时间冲突时以时间为准：晚于死亡时刻的「死前实测」不成立
            if measure_dt and death_dt and measure_dt > death_dt:
                return KIND_POST_DEATH
            return KIND_PRE_DEATH
        if measure_dt and death_dt:
            return KIND_PRE_DEATH if measure_dt <= death_dt else KIND_POST_DEATH
        return KIND_ROUTINE

    def enrich_observation(
        self, row: dict[str, Any], death_receipt: dict[str, Any] | None
    ) -> dict[str, Any]:
        """把生长监测行包装成终测案卷里的观测视图（附带可采用性判定）。"""
        death_dt = parse_event_time(death_receipt["death_time"]) if death_receipt else None
        measure_dt = self.observation_measure_at(row)
        kind = self._observation_kind(row, death_dt)
        delivery_state = str(row.get("交割状态") or DELIV_PENDING)
        disposed = delivery_state in {DELIV_REJECTED, DELIV_VOID, DELIV_QUARANTINED}
        value_cm = self.observation_value_cm(row)

        blocked_reason = ""
        admissible = False
        if disposed:
            blocked_reason = f"观测已处置（{delivery_state}）"
        elif kind == KIND_POST_DEATH:
            blocked_reason = "测量时间晚于死亡确认或被标记为事后误挂，不得作为死前终测依据"
        elif death_receipt is None:
            blocked_reason = "该树尚未登记死亡，终测交割尚未立案"
        elif measure_dt is None:
            blocked_reason = "缺少实测时间，无法证明观测发生在死亡之前"
        elif death_dt and measure_dt > death_dt:
            blocked_reason = "实测时间晚于死亡确认时间"
        elif value_cm is None:
            blocked_reason = "缺少可核验的测量数值"
        elif delivery_state == DELIV_ADOPTED:
            admissible = False
            blocked_reason = "已被终测回执采用"
        else:
            admissible = True

        view = dict(row)
        view.update(
            {
                "obs_id": row.get("id"),
                "obs_no": row.get("监测编号") or f"OBS-{row.get('id')}",
                "value_cm": value_cm,
                "value_text": row.get("测量值文本")
                or (f"{value_cm:g}厘米" if value_cm is not None else str(row.get("新梢长度") or "")),
                "measure_at": measure_dt.strftime("%Y-%m-%d %H:%M:%S") if measure_dt else "",
                "death_time": death_receipt.get("death_time") if death_receipt else "",
                "obs_kind": kind,
                "report_state": row.get("报送状态") or REPORT_RETURNED,
                "delivery_state": delivery_state,
                "disposed": disposed,
                "admissible": admissible,
                "adopt_blocked_reason": blocked_reason,
                "measurer": row.get("监测人") or row.get("录入人") or "",
            }
        )
        return view

    def _observations_for_tree(
        self, tree_code: str, death_receipt: dict[str, Any] | None
    ) -> list[dict[str, Any]]:
        rows = [
            row
            for row in store.rows("growth_monitor")
            if row.get("古树编号") == tree_code
        ]
        return [self.enrich_observation(row, death_receipt) for row in rows]

    # ------------------------------------------------------------------- case
    def build_case(self, code: str) -> dict[str, Any]:
        """聚合一棵树的完整终测交割案卷（刷新/重开后恢复用）。"""
        canonical = self.resolve_tree_code(code)
        tree = next(
            (row for row in store.rows("tree_register") if row.get("古树编号") == canonical),
            None,
        )
        death = self.ledger.get_death_receipt(canonical)
        final = self.ledger.get_final_receipt(canonical)
        observations = self._observations_for_tree(canonical, death)
        shift_tasks = self.ledger.list_shift_tasks(canonical)
        applications = [
            app for app in self.ledger.list_patrol_applications() if app.get("tree_code") == canonical
        ]
        ranger = next((t.get("ranger") for t in shift_tasks if t.get("ranger")), "")
        shift_date = death.get("death_time", "")[:10] if death else ""
        neighbor_apps = [
            app
            for app in self.ledger.list_patrol_applications()
            if app.get("tree_code") != canonical
            and app.get("requested_ranger")
            and app.get("requested_ranger") == ranger
            and (not shift_date or app.get("shift_date") == shift_date)
            and app.get("state") == APP_PENDING
        ]
        events = self.ledger.list_events(canonical)

        unreturned = [o for o in observations if o["report_state"] == REPORT_UNRETURNED]
        candidates = [o for o in observations if o["admissible"]]
        misattached = [o for o in observations if o["obs_kind"] == KIND_POST_DEATH]
        pending_misattach = [
            o for o in misattached if o["delivery_state"] == DELIV_MISATTACH
        ]
        disposed = [o for o in observations if o["disposed"]]

        stage, stage_hint = self._stage(
            death, final, unreturned, candidates, pending_misattach
        )
        return {
            "tree_code": canonical,
            "query_code": str(code),
            "tree": tree,
            "death_receipt": death,
            "delivery_receipt": final,
            "observations": observations,
            "shift_tasks": shift_tasks,
            "patrol_applications": applications,
            "neighbor_applications": neighbor_apps,
            "events": events,
            "stage": stage,
            "stage_hint": stage_hint,
            "counts": {
                "observations": len(observations),
                "unreturned": len(unreturned),
                "candidates": len(candidates),
                "misattached": len(misattached),
                "pending_misattach": len(pending_misattach),
                "disposed": len(disposed),
            },
        }

    @staticmethod
    def _stage(
        death: dict[str, Any] | None,
        final: dict[str, Any] | None,
        unreturned: list[dict[str, Any]],
        candidates: list[dict[str, Any]],
        pending_misattach: list[dict[str, Any]],
    ) -> tuple[str, str]:
        if death is None:
            return "未立案", "该树尚未登记死亡，终测交割案卷未建立"
        if final is None:
            if unreturned:
                return "待回报", f"有 {len(unreturned)} 条已实测但未回报的观测，先查清并补报"
            if candidates:
                return "待终测交割", f"有 {len(candidates)} 条死亡前有效观测，等待经办人开具终测回执"
            if pending_misattach:
                return "待历史补查决策", "仅有事后误挂等不可采信测量，需转接班人员历史补查"
            return "待终测交割", "等待死亡前最终观测核验"
        if pending_misattach:
            return "待处置误挂", "终测回执已开具，仍有事后误挂观测等待录入人员处置"
        return "已办结", "死亡登记与终测交割回执均已恢复并闭合"

    def list_todos(self) -> dict[str, Any]:
        """生长监测待办列表：所有已立案（或带终测工作流标记）的树案卷。"""
        codes: list[str] = []
        for receipt in self.ledger.list_death_receipts():
            codes.append(receipt["tree_code"])
        for receipt in self.ledger.list_final_receipts():
            if receipt["tree_code"] not in codes:
                codes.append(receipt["tree_code"])
        for row in store.rows("growth_monitor"):
            if row.get("交割状态") or row.get("观测性质") or row.get("报送状态") == REPORT_UNRETURNED:
                code = row.get("古树编号")
                if code and code not in codes:
                    codes.append(str(code))
        cases = [self.build_case(code) for code in codes]
        order = {"待回报": 0, "待历史补查决策": 1, "待终测交割": 2, "待处置误挂": 3, "已办结": 4, "未立案": 5}
        cases.sort(key=lambda c: (order.get(c["stage"], 9), c["death_receipt"].get("death_time", "") if c["death_receipt"] else ""))
        unreturned: list[dict[str, Any]] = []
        misattached: list[dict[str, Any]] = []
        for case in cases:
            for obs in case["observations"]:
                if obs["report_state"] == REPORT_UNRETURNED:
                    unreturned.append({"tree_code": case["tree_code"], **obs})
                if obs["obs_kind"] == KIND_POST_DEATH:
                    misattached.append({"tree_code": case["tree_code"], **obs})
        return {
            "items": cases,
            "total": len(cases),
            "unreturned": unreturned,
            "misattached": misattached,
            "death_receipts": self.ledger.list_death_receipts(),
            "delivery_receipts": self.ledger.list_final_receipts(),
            "shift_tasks": self.ledger.list_shift_tasks(),
            "patrol_applications": self.ledger.list_patrol_applications(),
        }

    # ----------------------------------------------------------- death register
    def register_death(
        self,
        *,
        tree_code: str | None = None,
        entry_id: int | None = None,
        death_time: str | None = None,
        reporter: str | None = None,
        source: str | None = None,
        remark: str | None = None,
        idempotency_key: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """登记死亡并开具（或恢复）唯一生效死亡登记回执。"""
        tree: dict[str, Any] | None = None
        if entry_id is not None:
            tree = store.find("tree_register", int(entry_id))
            if tree is None:
                raise DeliveryError(f"古树档案 {entry_id} 不存在或已归档")
            tree_code = str(tree.get("古树编号") or tree_code)
        if not tree_code:
            raise DeliveryError("登记死亡需要古树编号或档案 id")
        canonical = self.resolve_tree_code(tree_code)
        if tree is None:
            tree = next(
                (row for row in store.rows("tree_register") if row.get("古树编号") == canonical),
                None,
            )
        if tree is None:
            raise DeliveryError(f"古树档案中找不到编号 {canonical}，请先登记古树")

        # 幂等键优先（客户端重试/中断重发）
        if idempotency_key:
            prior = self.ledger.get_death_receipt_by_idempotency(idempotency_key)
            if prior is not None:
                self._ensure_tree_dead(canonical, prior)
                return {
                    "duplicated": True,
                    "message": f"死亡登记回执 {prior['receipt_no']} 已存在（幂等键 {idempotency_key}），原样恢复，不重复登记",
                    "receipt": prior,
                    "entry": store.find("tree_register", int(tree["id"])),
                }

        existing = self.ledger.get_death_receipt(canonical)
        if existing is not None:
            # 交错上报/重复点击：一棵树只保留一个生效死亡登记
            self._ensure_tree_dead(canonical, existing)
            self.ledger.add_event(
                canonical,
                "死亡登记重复上报合并",
                f"收到 {reporter or '未知上报人'} 的重复死亡报告，合并到原回执 {existing['receipt_no']}，未生成第二条死亡登记",
                actor=actor or reporter or "系统",
                receipt_no=existing["receipt_no"],
            )
            return {
                "duplicated": True,
                "message": f"{canonical} 已有生效死亡登记回执 {existing['receipt_no']}（死亡时间 {existing['death_time']}）；"
                "在途观测与死亡确认交错时只保留这一条死亡登记，本次重复上报已合并",
                "receipt": existing,
                "entry": store.find("tree_register", int(tree["id"])),
            }

        death_dt = parse_event_time(death_time) or datetime.now()
        death_text = death_dt.strftime("%Y-%m-%d %H:%M:%S")
        created_at = now_text()
        receipt_no = f"DR-{death_dt.strftime('%Y%m%d')}-{safe_code(canonical)}-01"
        reporter_name = (reporter or actor or "").strip() or "当班巡护员"
        receipt = {
            "receipt_no": receipt_no,
            "tree_code": canonical,
            "tree_id": tree["id"],
            "tree_name": tree.get("树种名称", ""),
            "death_time": death_text,
            "death_time_raw": death_time or "",
            "reporter": reporter_name,
            "source": source or "巡护员报告",
            "remark": remark or "",
            "idempotency_key": idempotency_key or "",
            "status": "生效",
            "created_at": created_at,
        }
        try:
            self.ledger.insert_death_receipt(receipt)
        except sqlite3.IntegrityError:
            # 并发请求抢先写入：恢复赢家回执
            winner = self.ledger.get_death_receipt(canonical) or (
                self.ledger.get_death_receipt_by_idempotency(idempotency_key)
                if idempotency_key else None
            )
            if winner is not None:
                self._ensure_tree_dead(canonical, winner)
                return {
                    "duplicated": True,
                    "message": f"并发死亡登记已合并到原回执 {winner['receipt_no']}，一棵树只产生一个生效死亡登记",
                    "receipt": winner,
                    "entry": store.find("tree_register", int(tree["id"])),
                }
            raise

        self.ledger.add_event(
            canonical,
            "登记死亡",
            f"{reporter_name} 报告 {canonical}（{tree.get('树种名称', '')}）于 {death_text} 死亡，"
            f"开具死亡登记回执 {receipt_no}；等待死亡前最终观测回报与终测交割",
            actor=actor or reporter_name,
            receipt_no=receipt_no,
            at=created_at,
        )

        # 建立当日中断的巡护班次任务（区站要求关任务、派往他处的冲突载体）
        shift_date = death_dt.strftime("%Y-%m-%d")
        hour = death_dt.hour
        shift_name = "当日早班（08:00-12:00）" if hour < 14 else "当日晚班（14:00-18:00）"
        task_no = f"SHIFT-{death_dt.strftime('%Y%m%d')}-{safe_code(canonical)}"
        self.ledger.upsert_shift_task(
            {
                "task_no": task_no,
                "task_kind": "巡护任务",
                "tree_code": canonical,
                "shift_date": shift_date,
                "shift_name": shift_name,
                "ranger": reporter_name,
                "successor": "",
                "state": TASK_INTERRUPTED,
                "close_requested": 1,
                "related_death_no": receipt_no,
                "related_final_no": "",
                "district_request": "区站拟关闭当天观察任务并将巡护员派往其他地点；终测接续完成前不得闭合派班",
                "created_at": created_at,
                "updated_at": created_at,
            }
        )
        self.ledger.add_event(
            canonical,
            "班次任务中断",
            f"当日巡护任务 {task_no} 因死亡确认中断，状态「{TASK_INTERRUPTED}」；"
            "区站关闭任务与终测接续发生冲突，等待终测交割回执明确原班是否继续交付",
            actor="区站调度",
            receipt_no=receipt_no,
        )

        entry = self._ensure_tree_dead(canonical, receipt)
        return {
            "duplicated": False,
            "message": f"已登记 {canonical} 死亡并开具死亡登记回执 {receipt_no}；"
            "系统已挂起当日巡护任务，等待死亡前有效观测回报后办理终测交割",
            "receipt": receipt,
            "entry": entry,
        }

    def _ensure_tree_dead(self, canonical: str, receipt: dict[str, Any]) -> dict[str, Any]:
        """把古树档案置为已死亡并把回执编号印到档案上（幂等）。"""
        with store.edit("tree_register"):
            tree = next(
                (row for row in store.rows("tree_register") if row.get("古树编号") == canonical),
                None,
            )
            if tree is None:
                raise DeliveryError(f"古树档案中找不到编号 {canonical}")
            tree["status"] = "已死亡"
            tree["pending"] = False
            tree["abnormal"] = False
            tree["死亡时间"] = receipt["death_time"]
            tree["死亡回执编号"] = receipt["receipt_no"]
            tree["死亡报告人"] = receipt.get("reporter", "")
            return dict(tree)

    # ------------------------------------------------------------ observation
    def create_observation(
        self,
        *,
        tree_code: str,
        observation_no: str | None = None,
        value_text: str | None = None,
        value_cm: float | str | None = None,
        measure_at: str | None = None,
        measurer: str | None = None,
        kind: str | None = None,
        misattached: bool | None = None,
        source: str | None = None,
        operator: str | None = None,
        remark: str | None = None,
        report_state: str = REPORT_RETURNED,
        delivery_state: str | None = None,
    ) -> dict[str, Any]:
        """登记一条生长监测观测（终测工作流字段随记录持久化）。"""
        canonical = self.resolve_tree_code(tree_code)
        tree = next(
            (row for row in store.rows("tree_register") if row.get("古树编号") == canonical),
            None,
        )
        if tree is None:
            raise DeliveryError(f"古树档案中找不到编号 {canonical}，无法挂接观测")
        death = self.ledger.get_death_receipt(canonical)
        death_dt = parse_event_time(death["death_time"]) if death else None
        measure_dt = parse_event_time(measure_at) or datetime.now()
        measure_text = measure_dt.strftime("%Y-%m-%d %H:%M:%S")

        if misattached is True or kind == KIND_POST_DEATH:
            obs_kind = KIND_POST_DEATH
        elif kind == KIND_PRE_DEATH:
            obs_kind = KIND_PRE_DEATH
        elif death_dt is not None:
            obs_kind = KIND_PRE_DEATH if measure_dt <= death_dt else KIND_POST_DEATH
        else:
            obs_kind = KIND_ROUTINE

        if value_cm is not None and not isinstance(value_cm, (int, float)):
            try:
                value_cm = float(re.sub(r"[^\d.\-]", "", str(value_cm)))
            except ValueError:
                value_cm = None
        if value_text is None and value_cm is not None:
            value_text = f"{value_cm:g}厘米"
        if observation_no is None:
            observation_no = f"GROW-{safe_code(canonical)}-{measure_dt.strftime('%H%M')}-{now_text()[-2:]}"

        if obs_kind == KIND_POST_DEATH:
            default_delivery = DELIV_MISATTACH
            abnormal = True
        elif obs_kind == KIND_PRE_DEATH:
            default_delivery = DELIV_CANDIDATE if report_state == REPORT_RETURNED else DELIV_PENDING
            abnormal = False
        else:
            default_delivery = DELIV_PENDING
            abnormal = False
        final_delivery = delivery_state or default_delivery

        with store.edit("growth_monitor"):
            rows = store.rows("growth_monitor")
            if any(row.get("监测编号") == observation_no for row in rows):
                raise DeliveryError(f"监测编号 {observation_no} 已存在，请勿重复挂接")
            new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            entry: dict[str, Any] = {
                "id": new_id,
                "status": "已监测",
                "pending": True,
                "abnormal": abnormal,
                "监测编号": observation_no,
                "古树编号": canonical,
                "新梢长度": value_text or (f"{value_cm:g}cm" if value_cm is not None else ""),
                "叶色评级": "待核验",
                "花果数量": 0,
                "病虫害等级": "待核验",
                "监测人": measurer or operator or "未填写",
                "监测日期": measure_dt.strftime("%Y-%m-%d"),
                "测量项": "生长量测量",
                "测量值CM": value_cm if value_cm is not None else "",
                "测量值文本": value_text or "",
                "实测时间": measure_text,
                "挂接时间": now_text(),
                "回报时间": now_text() if report_state == REPORT_RETURNED else None,
                "报送状态": report_state,
                "观测性质": obs_kind,
                "交割状态": final_delivery,
                "误挂标记": obs_kind == KIND_POST_DEATH,
                "数据来源": source or ("事后人工补挂" if obs_kind == KIND_POST_DEATH else "现场实测"),
                "录入人": operator or measurer or "",
                "备注": remark or "",
            }
            rows.append(entry)
        self.ledger.add_event(
            canonical,
            "观测挂接",
            f"观测 {observation_no}（{value_text or '无数值'}，实测 {measure_text}）挂接为「{obs_kind}」，"
            f"交割状态「{final_delivery}」" + ("；该记录晚于死亡确认，标记为误挂" if obs_kind == KIND_POST_DEATH else ""),
            actor=operator or measurer or "录入人员",
        )
        return entry

    def report_observation(
        self, obs_id: int, *, reported_at: str | None = None, operator: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        """把「已实测未回报」的在途观测补报回来（刷新后查清未归测量的接续动作）。"""
        row = store.find("growth_monitor", int(obs_id))
        if row is None:
            raise DeliveryError(f"监测记录 {obs_id} 不存在")
        canonical = str(row.get("古树编号") or "")
        death = self.ledger.get_death_receipt(canonical)
        if row.get("报送状态") == REPORT_RETURNED and row.get("交割状态") != DELIV_PENDING:
            return {
                "duplicated": True,
                "message": f"观测 {row.get('监测编号')} 已回报（回报时间 {row.get('回报时间')}），无需重复回报",
                "observation": self.enrich_observation(row, death),
            }
        report_text = normalize_time_text(reported_at)
        with store.edit("growth_monitor"):
            current = store.find("growth_monitor", int(obs_id))
            current["报送状态"] = REPORT_RETURNED
            current["回报时间"] = report_text
            if not current.get("挂接时间"):
                current["挂接时间"] = now_text()
            view = self.enrich_observation(current, death)
            if view["obs_kind"] == KIND_POST_DEATH:
                current["交割状态"] = DELIV_MISATTACH
            elif current.get("交割状态") in (None, "", DELIV_PENDING):
                current["交割状态"] = DELIV_CANDIDATE if view["admissible"] else DELIV_PENDING
            if remark:
                current["回报备注"] = remark
        self.ledger.add_event(
            canonical,
            "测量回报",
            f"未归观测 {row.get('监测编号')}（{row.get('测量值文本') or row.get('新梢长度')}，"
            f"实测 {row.get('实测时间')}）完成回报，回报时间 {report_text}",
            actor=operator or row.get("监测人") or "巡护员",
        )
        updated = store.find("growth_monitor", int(obs_id))
        return {
            "duplicated": False,
            "message": f"观测 {row.get('监测编号')} 已回报并进入终测核验；"
            + ("系统判定为死亡前有效观测，可被终测回执采用"
               if self.enrich_observation(updated, death)["admissible"]
               else "系统判定其不可作为死前终测依据，请按误挂/异常处置"),
            "observation": self.enrich_observation(updated, death),
        }

    def dispose_observation(
        self, obs_id: int, *, disposition: str, reason: str | None = None,
        operator: str | None = None,
    ) -> dict[str, Any]:
        """录入人员处置未采用的观测（驳回误挂 / 作废 / 隔离 / 标记未采用）。"""
        target_state = DISPOSITION_MAP.get((disposition or "").strip())
        if target_state is None:
            raise DeliveryError(
                f"不支持的处置方式「{disposition}」，可选：{'、'.join(DISPOSITION_LABELS)}"
            )
        row = store.find("growth_monitor", int(obs_id))
        if row is None:
            raise DeliveryError(f"监测记录 {obs_id} 不存在")
        if row.get("交割状态") == DELIV_ADOPTED:
            raise DeliveryError(
                f"观测 {row.get('监测编号')} 已被终测回执 {row.get('终测回执编号')} 采用，"
                "不能作为未采用观测处置；如需更正请先办理回执更正"
            )
        canonical = str(row.get("古树编号") or "")
        at = now_text()
        with store.edit("growth_monitor"):
            current = store.find("growth_monitor", int(obs_id))
            current["交割状态"] = target_state
            current["处置结论"] = disposition
            current["处置人"] = operator or "录入人员"
            current["处置时间"] = at
            current["处置原因"] = reason or ""
            if target_state in {DELIV_REJECTED, DELIV_VOID}:
                current["abnormal"] = True
        self.ledger.add_event(
            canonical,
            "处置观测",
            f"录入人员对观测 {row.get('监测编号')}（{row.get('观测性质') or '常规监测'}，"
            f"{row.get('测量值文本') or row.get('新梢长度')}）执行「{disposition}」→ {target_state}"
            + (f"；原因：{reason}" if reason else ""),
            actor=operator or "录入人员",
        )
        updated = store.find("growth_monitor", int(obs_id))
        return {
            "ok": True,
            "message": f"观测 {row.get('监测编号')} 已处置为「{target_state}」，不再参与终测结论",
            "observation": self.enrich_observation(updated, self.ledger.get_death_receipt(canonical)),
        }

    # ------------------------------------------------------------- final receipt
    def issue_receipt(
        self,
        *,
        tree_code: str,
        adopted_observation_id: int | None = None,
        decision: str | None = None,
        handler: str | None = None,
        conclusion: str | None = None,
        successor: str | None = None,
        remark: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """开具（或恢复）终测交割回执，完成死亡前最终评估接办。"""
        canonical = self.resolve_tree_code(tree_code)
        death = self.ledger.get_death_receipt(canonical)
        if death is None:
            raise DeliveryError(
                f"{canonical} 尚未登记死亡，不能开具终测交割回执；请先由古树登记办理「登记死亡」"
            )

        existing = self.ledger.get_final_receipt(canonical)
        if existing is not None:
            return {
                "duplicated": True,
                "message": f"终测交割回执 {existing['receipt_no']} 已开具并持久化，刷新/重开后原样恢复，不重复开具",
                "receipt": existing,
                "case": self.build_case(canonical),
            }

        handler_name = (handler or actor or "").strip() or "生长监测经办人"
        adopted_view: dict[str, Any] | None = None
        adopted_row: dict[str, Any] | None = None
        if adopted_observation_id is not None:
            adopted_row = store.find("growth_monitor", int(adopted_observation_id))
            if adopted_row is None or adopted_row.get("古树编号") != canonical:
                raise DeliveryError(f"待采用观测 {adopted_observation_id} 不存在或不属于 {canonical}")
            adopted_view = self.enrich_observation(adopted_row, death)
            if not adopted_view["admissible"]:
                if adopted_view["obs_kind"] == KIND_POST_DEATH:
                    raise DeliveryError(
                        f"观测 {adopted_view['obs_no']} 的实测/挂接时间为 {adopted_view['measure_at']}，"
                        f"晚于死亡确认时间 {death['death_time']}，且属于事后误挂：10:03 一类误挂"
                        "不得作为死亡前最终观测采用，不能形成生长结论；古树已确认死亡，"
                        "不得用误测恢复「生长正常」"
                    )
                raise DeliveryError(
                    f"观测 {adopted_view['obs_no']} 不能被终测采用：{adopted_view['adopt_blocked_reason']}"
                )

        if decision is None or decision == "":
            decision = DECISION_KEEP if adopted_view is not None else DECISION_HANDOVER
        if decision not in {DECISION_KEEP, DECISION_HANDOVER}:
            raise DeliveryError(f"班次决定只能是「{DECISION_KEEP}」或「{DECISION_HANDOVER}」")
        if decision == DECISION_KEEP and adopted_view is None:
            raise DeliveryError(
                f"选择「{DECISION_KEEP}」必须指定一条经核验的死亡前有效观测作为实际采用编号；"
                "若无有效观测，应选择「转接班历史补查」"
            )

        issued_at = now_text()
        date_compact = issued_at[:10].replace("-", "")
        receipt_no = f"FD-{date_compact}-{safe_code(canonical)}-01"

        if conclusion is None or not str(conclusion).strip():
            if adopted_view is not None:
                conclusion = (
                    f"终测交割结论：采用死亡前实际验收观测 {adopted_view['obs_no']}"
                    f"（{adopted_view['value_text']}，实测时间 {adopted_view['measure_at']}，"
                    f"监测人 {adopted_view['measurer'] or '当班巡护员'}）。"
                    f"该观测实测早于死亡确认时间 {death['death_time']}，作为 {canonical} 死亡前最终评估归档；"
                    "古树已确认死亡，本回执不产生「生长正常」结论，事后误挂测量一律不予采信。"
                )
            else:
                conclusion = (
                    f"终测交割结论：未查到可由当班交付的死亡前有效观测（未归测量无法核验，"
                    "或仅有 10:03 一类事后误挂），本次终测不采用任何测量编号；"
                    f"决定{DECISION_HANDOVER}，由接班人员另作历史补查。事后误挂测量不得形成生长结论。"
                )

        receipt = {
            "receipt_no": receipt_no,
            "tree_code": canonical,
            "tree_id": death.get("tree_id"),
            "death_receipt_no": death["receipt_no"],
            "status": "已交割",
            "adopted_obs_id": adopted_view["obs_id"] if adopted_view else None,
            "adopted_obs_no": adopted_view["obs_no"] if adopted_view else None,
            "adopted_value": adopted_view["value_text"] if adopted_view else "",
            "adopted_measure_at": adopted_view["measure_at"] if adopted_view else "",
            "adopted_measurer": adopted_view["measurer"] if adopted_view else "",
            "decision": decision,
            "keep_shift": decision == DECISION_KEEP,
            "successor": successor or "",
            "handler": handler_name,
            "conclusion": conclusion,
            "growth_verdict": GROWTH_VERDICT_DEATH,
            "remark": remark or "",
            "issued_at": issued_at,
            "created_at": issued_at,
        }

        # 1) 回写生长监测记录的采用/未采用状态（模块事务先提交，避免跨连接嵌套锁）
        with store.edit("growth_monitor"):
            for row in store.rows("growth_monitor"):
                if row.get("古树编号") != canonical:
                    continue
                if adopted_view is not None and int(row["id"]) == int(adopted_view["obs_id"]):
                    row["交割状态"] = DELIV_ADOPTED
                    row["报送状态"] = REPORT_RETURNED
                    if not row.get("回报时间"):
                        row["回报时间"] = issued_at
                    row["status"] = "已评估"
                    row["pending"] = False
                    row["abnormal"] = False
                    row["终测回执编号"] = receipt_no
                    row["终测采用"] = True
                    row["终测结论"] = conclusion
                    row["采用时间"] = issued_at
                elif row.get("交割状态") in (DELIV_PENDING, DELIV_CANDIDATE) and row.get("观测性质") != KIND_POST_DEATH:
                    row["交割状态"] = DELIV_UNADOPTED
                    row["终测回执编号"] = receipt_no
                    row["未采用原因"] = "本次终测回执未采用该观测"

        # 2) 持久化终测回执（一棵树一张生效回执）
        try:
            self.ledger.upsert_final_receipt(receipt)
        except sqlite3.IntegrityError:
            winner = self.ledger.get_final_receipt(canonical)
            if winner is not None:
                return {
                    "duplicated": True,
                    "message": f"并发开具的终测回执已合并，恢复原回执 {winner['receipt_no']}",
                    "receipt": winner,
                    "case": self.build_case(canonical),
                }
            raise

        # 3) 班次任务处置：保留原班闭合交付，或转接班历史补查
        shift_date = death["death_time"][:10]
        task_no = f"SHIFT-{death['death_time'][:10].replace('-', '')}-{safe_code(canonical)}"
        task = self.ledger.get_shift_task(task_no)
        if decision == DECISION_KEEP:
            if task is not None:
                task.update(
                    {
                        "state": TASK_CLOSED,
                        "related_final_no": receipt_no,
                        "delivery_closed_at": issued_at,
                        "final_decision": decision,
                        "adopted_obs_no": receipt["adopted_obs_no"],
                        "updated_at": issued_at,
                    }
                )
                self.ledger.upsert_shift_task(task)
            self.ledger.add_event(
                canonical,
                "终测交割完成",
                f"经办人 {handler_name} 开具终测交割回执 {receipt_no}，实际采用死前观测 "
                f"{receipt['adopted_obs_no']}（{receipt['adopted_value']}，{receipt['adopted_measure_at']}）；"
                f"决定「{DECISION_KEEP}」，当班巡护任务 {task_no} 继续交付并闭合，巡护员可转派邻树",
                actor=handler_name,
                receipt_no=receipt_no,
                at=issued_at,
            )
        else:
            successor_name = (successor or "").strip() or "接班巡查员"
            if task is not None:
                task.update(
                    {
                        "state": TASK_HANDED_OVER,
                        "successor": successor_name,
                        "related_final_no": receipt_no,
                        "handed_over_at": issued_at,
                        "final_decision": decision,
                        "updated_at": issued_at,
                    }
                )
                self.ledger.upsert_shift_task(task)
            hist_no = f"HIST-{death['death_time'][:10].replace('-', '')}-{safe_code(canonical)}"
            self.ledger.upsert_shift_task(
                {
                    "task_no": hist_no,
                    "task_kind": "历史补查任务",
                    "tree_code": canonical,
                    "shift_date": shift_date,
                    "shift_name": "接班历史补查",
                    "ranger": successor_name,
                    "successor": successor_name,
                    "state": TASK_SUPPLEMENT,
                    "close_requested": 0,
                    "related_death_no": death["receipt_no"],
                    "related_final_no": receipt_no,
                    "remark": "原班未取得可交付的死前有效观测，由接班人员另作历史补查",
                    "created_at": issued_at,
                    "updated_at": issued_at,
                }
            )
            self.ledger.add_event(
                canonical,
                "终测交割完成",
                f"经办人 {handler_name} 开具终测交割回执 {receipt_no}，未采用任何测量编号；"
                f"决定「{DECISION_HANDOVER}」，原班任务 {task_no} 交接，接班人员 {successor_name} "
                f"建立历史补查任务 {hist_no}",
                actor=handler_name,
                receipt_no=receipt_no,
                at=issued_at,
            )

        return {
            "duplicated": False,
            "message": (
                f"终测交割回执 {receipt_no} 已开具：采用 {receipt['adopted_obs_no'] or '无（转历史补查）'}，"
                f"班次决定「{decision}」；回执已持久化，刷新后可在死亡详情与生长监测待办中恢复"
            ),
            "receipt": receipt,
            "case": self.build_case(canonical),
        }

    # ---------------------------------------------------------- patrol dispatch
    def create_patrol_application(
        self,
        *,
        tree_code: str,
        requested_ranger: str,
        shift_date: str | None = None,
        shift_name: str | None = None,
        tree_name: str | None = None,
        applicant: str | None = None,
        remark: str | None = None,
        applied_at: str | None = None,
    ) -> dict[str, Any]:
        canonical = self.resolve_tree_code(tree_code)
        tree = next(
            (row for row in store.rows("tree_register") if row.get("古树编号") == canonical),
            None,
        )
        date_text = (parse_event_time(shift_date) or datetime.now()).strftime("%Y-%m-%d")
        app_no = f"PAT-{date_text.replace('-', '')}-{safe_code(canonical)}"
        existing = self.ledger.get_patrol_application(app_no)
        if existing is not None:
            return {"duplicated": True, "message": f"巡护申请 {app_no} 已存在", "application": existing}
        app = {
            "app_no": app_no,
            "tree_code": canonical,
            "tree_name": tree_name or (tree.get("树种名称", "") if tree else ""),
            "shift_date": date_text,
            "shift_name": shift_name or "当日早班（08:00-12:00）",
            "requested_ranger": requested_ranger,
            "assigned_ranger": None,
            "state": APP_PENDING,
            "applicant": applicant or f"{canonical} 管护班组",
            "remark": remark or "",
            "applied_at": normalize_time_text(
            applied_at, parse_event_time(date_text + " 10:02") or datetime.now()
        ),
            "assigned_at": None,
            "created_at": now_text(),
            "updated_at": now_text(),
        }
        self.ledger.upsert_patrol_application(app)
        self.ledger.add_event(
            canonical,
            "邻树巡护申请",
            f"{canonical}（{app['tree_name']}）申请 {date_text} {app['shift_name']} 由 {requested_ranger} 巡护，"
            f"申请单号 {app_no}",
            actor=app["applicant"],
        )
        return {"duplicated": False, "message": f"已登记邻树巡护申请 {app_no}", "application": app}

    def assign_patrol_application(
        self, app_no: str, *, assigned_ranger: str | None = None, operator: str | None = None
    ) -> dict[str, Any]:
        app = self.ledger.get_patrol_application(app_no)
        if app is None:
            raise DeliveryError(f"巡护申请 {app_no} 不存在")
        if app.get("state") == APP_ASSIGNED and app.get("assigned_ranger"):
            return {
                "duplicated": True,
                "message": f"申请 {app_no} 已派班给 {app['assigned_ranger']}，原派班回执已恢复",
                "application": app,
            }
        ranger = (assigned_ranger or app.get("requested_ranger") or "").strip()
        if not ranger:
            raise DeliveryError("派班需要指定巡护员")
        # 冲突判定：同一巡护员同一班次是否还有未闭合的原树任务（T6 死亡终测未交割时禁止派走）
        blocking = self.ledger.find_open_shift_task_for_ranger(
            ranger, app.get("shift_date", ""), exclude_tree=app["tree_code"]
        )
        if blocking is not None:
            death_no = blocking.get("related_death_no", "")
            raise DeliveryError(
                f"派班冲突：{ranger} 在 {app.get('shift_date')} 当班的 "
                f"{blocking.get('tree_code')} 任务 {blocking.get('task_no')} 仍为「{blocking.get('state')}」"
                + (f"（死亡回执 {death_no} 尚未完成终测交割）" if death_no else "")
                + "。请先在终测交割回执中确认「保留当班继续交付并闭合」或「转接班历史补查」，"
                f"原班释放后才能把 {ranger} 派往 {app.get('tree_code')} 邻树"
            )
        at = now_text()
        app["state"] = APP_ASSIGNED
        app["assigned_ranger"] = ranger
        app["assigned_at"] = at
        app["updated_at"] = at
        self.ledger.upsert_patrol_application(app)
        task_no = f"SHIFT-{app.get('shift_date', '').replace('-', '')}-{safe_code(app['tree_code'])}"
        self.ledger.upsert_shift_task(
            {
                "task_no": task_no,
                "task_kind": "巡护任务",
                "tree_code": app["tree_code"],
                "shift_date": app.get("shift_date", ""),
                "shift_name": app.get("shift_name", ""),
                "ranger": ranger,
                "successor": "",
                "state": TASK_DISPATCHED,
                "close_requested": 0,
                "related_death_no": "",
                "related_final_no": "",
                "patrol_app_no": app_no,
                "created_at": at,
                "updated_at": at,
            }
        )
        self.ledger.add_event(
            app["tree_code"],
            "邻树巡护派班",
            f"申请 {app_no} 已批准：{ranger} 派往 {app['tree_code']}（{app.get('tree_name', '')}）"
            f"执行 {app.get('shift_date')} 该班巡护，任务 {task_no}",
            actor=operator or "区站调度",
            receipt_no=app_no,
            at=at,
        )
        # 在被释放的原树案卷上留镜像事件：T6 死亡详情需要看到巡护员已转派邻树
        for source_task in self.ledger.list_shift_tasks():
            if (
                source_task.get("ranger") == ranger
                and source_task.get("shift_date") == app.get("shift_date")
                and source_task.get("tree_code") != app["tree_code"]
                and source_task.get("state") in CLOSED_TASK_STATES
            ):
                self.ledger.add_event(
                    source_task["tree_code"],
                    "当班巡护员转派邻树",
                    f"原班任务 {source_task.get('task_no')} 已闭合/交接，{ranger} 转派邻树 "
                    f"{app['tree_code']}（申请 {app_no}）承接同一班次巡护，区站派班冲突解除",
                    actor=operator or "区站调度",
                    receipt_no=app_no,
                    at=at,
                )
        return {
            "duplicated": False,
            "message": f"已派班：{ranger} 承接邻树 {app['tree_code']} 同一班次巡护（申请 {app_no}）",
            "application": app,
            "shift_task": self.ledger.get_shift_task(task_no),
        }

    # ------------------------------------------------------------- recovery API
    def get_death_receipt(self, code: str) -> dict[str, Any] | None:
        canonical = self.resolve_tree_code(code)
        return self.ledger.get_death_receipt(canonical)

    def get_final_receipt(self, code: str) -> dict[str, Any] | None:
        canonical = self.resolve_tree_code(code)
        return self.ledger.get_final_receipt(canonical)


final_delivery_service = FinalDeliveryService()
