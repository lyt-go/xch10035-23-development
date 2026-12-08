"""T6（TREE-0006）终测交割标准场景种子。

时间线（2026-12-07）：

- 09:54 当班巡护员林巡护实测 T6 生长观测 72 厘米，终端已采集但未回报（未归测量）；
- 10:00 林巡护报告 T6 死亡，古树登记开具唯一生效死亡登记回执，当日早班任务中断；
- 10:02 邻树 TREE-0007（香樟）管护班组同时申请林巡护承接该班巡护；
- 10:03 值班录入员误挂一笔 88 厘米的事后测量（晚于死亡时刻，标记「事后误挂」）。

本模块幂等：重复调用不会产生第二张死亡回执或重复观测。开发服务在
``ANCIENT_TREE_SCENARIO=t6``（run.sh / docker-compose 默认开启）时由 main 自动执行；
测试也可以直接调用 :func:`bootstrap_t6_scenario` 构造同一案卷。
"""
from __future__ import annotations

import os
import sys
from typing import Any

from app.services.final_delivery import (
    APP_PENDING,
    DELIV_MISATTACH,
    DELIV_PENDING,
    KIND_POST_DEATH,
    KIND_PRE_DEATH,
    TASK_INTERRUPTED,
    final_delivery_service,
)
from app.services.ledger import now_text
from app.store import store

SCENARIO_DATE = "2026-12-07"
T6_CODE = "TREE-0006"
T6_ALIAS = "T6"
NEIGHBOR_CODE = "TREE-0007"
NEIGHBOR_ALIAS = "T7"
RANGER = "林巡护"
OPERATOR = "值班录入员"

OBS_VALID_NO = "GROW-T6-0954"
OBS_MISATTACH_NO = "GROW-T6-1003"
DEATH_IDEMPOTENCY_KEY = "t6-death-20261207-1000"
PATROL_APP_NO = "PAT-20261207-TREE0007"
SHIFT_TASK_NO = "SHIFT-20261207-TREE0006"


def _ensure_tree(code: str, values: dict[str, Any]) -> dict[str, Any]:
    existing = next(
        (row for row in store.rows("tree_register") if row.get("古树编号") == code), None
    )
    if existing is not None:
        return existing
    with store.edit("tree_register"):
        rows = store.rows("tree_register")
        if any(row.get("古树编号") == code for row in rows):
            return next(row for row in rows if row.get("古树编号") == code)
        entry: dict[str, Any] = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "已建档",
            "pending": False,
            "abnormal": False,
        }
        entry.update(values)
        rows.append(entry)
        return entry


def _ensure_growth_row(obs_no: str, builder) -> dict[str, Any]:
    existing = next(
        (row for row in store.rows("growth_monitor") if row.get("监测编号") == obs_no), None
    )
    if existing is not None:
        return existing
    with store.edit("growth_monitor"):
        rows = store.rows("growth_monitor")
        if any(row.get("监测编号") == obs_no for row in rows):
            return next(row for row in rows if row.get("监测编号") == obs_no)
        entry = builder(max((int(row.get("id", 0)) for row in rows), default=0) + 1)
        rows.append(entry)
        return entry


def bootstrap_t6_scenario() -> dict[str, Any]:
    """构造（或恢复）T6 冲突现场，返回关键回执编号与观测 id。"""
    t6_tree = _ensure_tree(
        T6_CODE,
        {
            "古树编号": T6_CODE,
            "别名": T6_ALIAS,
            "树种名称": "枫香",
            "树龄估算": "约320年",
            "胸径CM": "72",
            "树高M": "21.6",
            "冠幅M": "14.2",
            "保护等级": "二级",
            "备注说明": "T6 枫香，2026-12-07 10:00 由当班巡护员林巡护报告死亡；09:54 尚有 72 厘米实测未回报",
        },
    )
    neighbor_tree = _ensure_tree(
        NEIGHBOR_CODE,
        {
            "古树编号": NEIGHBOR_CODE,
            "别名": NEIGHBOR_ALIAS,
            "树种名称": "香樟",
            "树龄估算": "约210年",
            "胸径CM": "118",
            "树高M": "24.0",
            "冠幅M": "16.8",
            "保护等级": "二级",
            "备注说明": "T7 邻树香樟，2026-12-07 同时申请林巡护承接当日早班巡护",
        },
    )

    # 10:00 死亡登记（幂等：重复引导返回原回执）
    death_result = final_delivery_service.register_death(
        tree_code=T6_CODE,
        death_time=f"{SCENARIO_DATE} 10:00:00",
        reporter=RANGER,
        source="巡护员现场报告（T6 死亡）",
        remark="林巡护 10:00 报告 T6 枫香死亡；区站拟关闭当天观察任务并将其派往邻树",
        idempotency_key=DEATH_IDEMPOTENCY_KEY,
        actor=RANGER,
    )
    death_receipt = death_result["receipt"]

    # 09:54 有效 72 厘米实测：已实测、未回报
    valid_obs = _ensure_growth_row(
        OBS_VALID_NO,
        lambda new_id: {
            "id": new_id,
            "status": "已监测",
            "pending": True,
            "abnormal": False,
            "监测编号": OBS_VALID_NO,
            "古树编号": T6_CODE,
            "新梢长度": "72cm",
            "叶色评级": "绿（现场目测）",
            "花果数量": 0,
            "病虫害等级": "无",
            "监测人": RANGER,
            "监测日期": SCENARIO_DATE,
            "测量项": "生长量测量",
            "测量值CM": 72,
            "测量值文本": "72厘米",
            "实测时间": f"{SCENARIO_DATE} 09:54:00",
            "挂接时间": f"{SCENARIO_DATE} 09:54:00",
            "回报时间": None,
            "报送状态": "未回报",
            "观测性质": KIND_PRE_DEATH,
            "交割状态": DELIV_PENDING,
            "误挂标记": False,
            "数据来源": "现场实测终端未回报",
            "录入人": RANGER,
            "备注": "09:54 实测 72 厘米，终端已采集但尚未回报；早于 10:00 死亡确认，属死前实际验收观测",
        },
    )

    # 10:03 事后误挂一笔
    misattach_obs = _ensure_growth_row(
        OBS_MISATTACH_NO,
        lambda new_id: {
            "id": new_id,
            "status": "已监测",
            "pending": True,
            "abnormal": True,
            "监测编号": OBS_MISATTACH_NO,
            "古树编号": T6_CODE,
            "新梢长度": "88cm",
            "叶色评级": "待核",
            "花果数量": 0,
            "病虫害等级": "待核",
            "监测人": OPERATOR,
            "监测日期": SCENARIO_DATE,
            "测量项": "生长量测量",
            "测量值CM": 88,
            "测量值文本": "88厘米",
            "实测时间": f"{SCENARIO_DATE} 10:03:00",
            "挂接时间": f"{SCENARIO_DATE} 10:03:00",
            "回报时间": f"{SCENARIO_DATE} 10:03:00",
            "报送状态": "已回报",
            "观测性质": KIND_POST_DEATH,
            "交割状态": DELIV_MISATTACH,
            "误挂标记": True,
            "数据来源": "事后人工补挂",
            "录入人": OPERATOR,
            "备注": "死亡确认（10:00）之后误挂，疑似邻树数据串挂；晚于死亡时刻，不得采信、不得形成生长结论",
        },
    )

    # 班次任务补充区站关闭诉求（register_death 已建任务，这里补全冲突说明）。
    # 仅在任务仍停留在初始「中断待交割」时补写；服务重启时若终测已闭合/交接，
    # 绝不能把任务状态回退到冲突初态。
    task = final_delivery_service.ledger.get_shift_task(SHIFT_TASK_NO)
    if task is not None and task.get("state") == TASK_INTERRUPTED:
        task.update(
            {
                "state": TASK_INTERRUPTED,
                "close_requested": 1,
                "district_request": "区站要求关闭 T6 当天观察任务并把林巡护派往其他地点；"
                "死亡确认与终测接续冲突，须凭终测交割回执决定原班去留",
                "updated_at": now_text(),
            }
        )
        final_delivery_service.ledger.upsert_shift_task(task)

    # 10:02 邻树同一班次巡护申请
    app = final_delivery_service.ledger.get_patrol_application(PATROL_APP_NO)
    if app is None:
        final_delivery_service.create_patrol_application(
            tree_code=NEIGHBOR_CODE,
            requested_ranger=RANGER,
            shift_date=SCENARIO_DATE,
            shift_name="当日早班（08:00-12:00）",
            tree_name="香樟",
            applicant="TREE-0007 香樟管护班组",
            remark="邻树 T7 同时申请该班巡护，希望由当班林巡护接续；与 T6 终测交付存在派班冲突",
            applied_at=f"{SCENARIO_DATE} 10:02:00",
        )

    # 场景叙事事件时间线：按 (动作, 时间) 幂等补种子事件，
    # 这样首次引导与重启后重复引导都不会重复，也不会因死亡登记已写事件而漏掉 09:54/10:03 记录。
    ledger = final_delivery_service.ledger
    existing_events = ledger.list_events(T6_CODE)

    def ensure_seed_event(action: str, at: str, actor: str, detail: str, receipt_no: str = "") -> None:
        if any(e.get("action") == action and e.get("at") == at for e in existing_events):
            return
        ledger.add_event(T6_CODE, action, detail, actor=actor, at=at, receipt_no=receipt_no)

    ensure_seed_event(
        "现场实测", f"{SCENARIO_DATE} 09:54:00", RANGER,
        f"{RANGER} 于 09:54 实测 {OBS_VALID_NO}：72 厘米，终端已采集但未回报（未归测量）",
    )
    ensure_seed_event(
        "邻树巡护申请", f"{SCENARIO_DATE} 10:02:00", "TREE-0007 管护班组",
        f"邻树 {NEIGHBOR_CODE} 香樟于 10:02 申请 {RANGER} 承接同一早班巡护（{PATROL_APP_NO}）",
        receipt_no=PATROL_APP_NO,
    )
    ensure_seed_event(
        "误挂测量", f"{SCENARIO_DATE} 10:03:00", OPERATOR,
        f"{OPERATOR} 于 10:03 误挂 {OBS_MISATTACH_NO}：88 厘米，时间晚于 10:00 死亡确认，标记事后误挂",
    )

    return {
        "tree_code": T6_CODE,
        "alias": T6_ALIAS,
        "neighbor_code": NEIGHBOR_CODE,
        "ranger": RANGER,
        "death_receipt_no": death_receipt["receipt_no"],
        "death_time": death_receipt["death_time"],
        "valid_observation_id": int(valid_obs["id"]),
        "valid_observation_no": OBS_VALID_NO,
        "misattach_observation_id": int(misattach_obs["id"]),
        "misattach_observation_no": OBS_MISATTACH_NO,
        "patrol_app_no": PATROL_APP_NO,
        "shift_task_no": SHIFT_TASK_NO,
        "t6_tree_id": int(t6_tree["id"]),
        "neighbor_tree_id": int(neighbor_tree["id"]),
    }


def bootstrap_if_enabled() -> dict[str, Any] | None:
    """根据环境变量 ``ANCIENT_TREE_SCENARIO`` 决定是否在服务启动时播种 T6 场景。"""
    flag = os.environ.get("ANCIENT_TREE_SCENARIO", "").strip().lower()
    if flag in {"1", "t6", "true", "yes", "on"}:
        try:
            return bootstrap_t6_scenario()
        except Exception:  # noqa: BLE001 - 场景种子失败不应拖垮主服务
            import traceback

            print("[scenario_t6] T6 场景初始化失败，主服务继续启动：", file=sys.stderr)
            traceback.print_exc()
    return None
