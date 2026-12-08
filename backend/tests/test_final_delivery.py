"""终测交割回执（T6 场景）业务测试。

覆盖题面要求：

- 09:54 的 72 厘米死前实测未回报，刷新后能查清并补报；
- 10:00 死亡登记一棵树只产生一个生效回执，重复/并发上报幂等合并；
- 10:03 事后误挂与死前实测可区别，不能被终测采用、不能形成生长结论、不能恢复生长正常；
- 终测交割回执记录实际采用的死前观测编号与原班去留决定；
- 原班闭合后才能派班邻树；未闭合时派班冲突；
- 转接班历史补查分支；录入人员处置未采用观测；
- 操作中断/重开后死亡回执与终测回执均可从持久化台账原样恢复。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_client():
    """每个测试使用独立临时数据库，并清理 app 模块缓存以重新装载。"""
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path

    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]

    from app.main import app

    client = TestClient(app)
    yield client

    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        os.environ.pop("WORKBENCH_DB", None)
    try:
        os.unlink(path)
    except OSError:
        pass


def _bootstrap():
    from app.scenario_t6 import bootstrap_t6_scenario

    return bootstrap_t6_scenario()


def _ledger():
    from app.services.ledger import ledger

    return ledger


# ============================================================
# 1. 场景种子与刷新后查清未归测量
# ============================================================

class TestT6ScenarioSeed:
    def test_bootstrap_reproduces_exact_timeline(self, fresh_client):
        info = _bootstrap()
        assert info["tree_code"] == "TREE-0006"
        assert info["alias"] == "T6"
        assert info["death_receipt_no"] == "DR-20261207-TREE0006-01"
        assert info["death_time"] == "2026-12-07 10:00:00"
        assert info["valid_observation_no"] == "GROW-T6-0954"
        assert info["misattach_observation_no"] == "GROW-T6-1003"

        # 用题面简称 T6 也能查到案卷
        resp = fresh_client.get("/api/final-delivery/cases/T6")
        assert resp.status_code == 200
        case = resp.json()
        assert case["tree_code"] == "TREE-0006"
        assert case["stage"] == "待回报"
        assert case["counts"]["unreturned"] == 1
        assert case["counts"]["misattached"] == 1

        by_no = {o["obs_no"]: o for o in case["observations"]}
        valid = by_no["GROW-T6-0954"]
        assert valid["value_cm"] == 72
        assert "72" in valid["value_text"] and "厘米" in valid["value_text"]
        assert valid["measure_at"] == "2026-12-07 09:54:00"
        assert valid["report_state"] == "未回报"
        assert valid["obs_kind"] == "死前实测"
        assert valid["admissible"] is True
        assert valid["measurer"] == "林巡护"

        bad = by_no["GROW-T6-1003"]
        assert bad["measure_at"] == "2026-12-07 10:03:00"
        assert bad["obs_kind"] == "事后误挂"
        assert bad["delivery_state"] == "误挂待处置"
        assert bad["admissible"] is False

        # 死亡回执可按 T6 恢复，终测回执尚未开具
        dr = fresh_client.get("/api/final-delivery/death-receipts/T6")
        assert dr.status_code == 200
        assert dr.json()["reporter"] == "林巡护"
        assert fresh_client.get("/api/final-delivery/receipts/T6").status_code == 404

    def test_todos_listing_is_the_growth_monitor_queue(self, fresh_client):
        _bootstrap()
        resp = fresh_client.get("/api/final-delivery/todos")
        assert resp.status_code == 200
        data = resp.json()
        codes = [c["tree_code"] for c in data["items"]]
        assert "TREE-0006" in codes
        t6 = next(c for c in data["items"] if c["tree_code"] == "TREE-0006")
        assert t6["stage"] == "待回报"
        assert any(o["obs_no"] == "GROW-T6-0954" for o in data["unreturned"])
        assert any(o["obs_no"] == "GROW-T6-1003" for o in data["misattached"])

    def test_bootstrap_is_idempotent(self, fresh_client):
        first = _bootstrap()
        second = _bootstrap()
        assert second["death_receipt_no"] == first["death_receipt_no"]
        assert second["valid_observation_id"] == first["valid_observation_id"]
        assert len(_ledger().list_death_receipts()) == 1
        from app.store import store

        assert sum(1 for r in store.rows("tree_register") if r["古树编号"] == "TREE-0006") == 1
        assert sum(
            1 for r in store.rows("growth_monitor") if r.get("监测编号") == "GROW-T6-0954"
        ) == 1

    def test_rebootstrap_after_resolution_keeps_closed_task(self, fresh_client):
        """服务重启会再次执行场景引导：已闭合的任务/回执不得被场景种子回退。"""
        info = _bootstrap()
        vid = info["valid_observation_id"]
        fresh_client.post(
            f"/api/final-delivery/observations/{vid}/report", json={"operator": "孟监测"}
        )
        issued = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={"tree_code": "T6", "adopted_observation_id": vid,
                  "decision": "保留当班继续交付", "handler": "孟监测"},
        ).json()
        assert issued["ok"] is True
        fresh_client.post(
            f"/api/final-delivery/observations/{info['misattach_observation_id']}/dispose",
            json={"disposition": "驳回误挂", "operator": "录入人员"},
        )
        fresh_client.post(
            f"/api/final-delivery/patrol-applications/{info['patrol_app_no']}/assign",
            json={"operator": "区站调度"},
        )

        # 模拟重启后 bootstrap_if_enabled 再次播种
        again = _bootstrap()
        assert again["death_receipt_no"] == info["death_receipt_no"]
        case = fresh_client.get("/api/final-delivery/cases/T6").json()
        t6_task = next(t for t in case["shift_tasks"] if t["task_no"] == info["shift_task_no"])
        assert t6_task["state"] == "已交付关闭"  # 不得被重置为中断待交割
        assert case["delivery_receipt"]["receipt_no"] == issued["receipt"]["receipt_no"]
        assert len(_ledger().list_final_receipts()) == 1
        assert sum(1 for e in case["events"] if e["action"] == "终测交割完成") == 1
        neighbor = fresh_client.get("/api/final-delivery/cases/TREE-0007").json()
        app = next(a for a in neighbor["patrol_applications"] if a["app_no"] == info["patrol_app_no"])
        assert app["state"] == "已派班"


# ============================================================
# 2. 完整 T6 受理闭环（题面主路径）
# ============================================================

class TestT6ResolutionFlow:
    def test_full_narrative_after_reopen(self, fresh_client):
        info = _bootstrap()
        vid = info["valid_observation_id"]
        mid = info["misattach_observation_id"]
        t6_id = info["t6_tree_id"]
        app_no = info["patrol_app_no"]

        # 2.1 终测未交割前，邻树同班次派班冲突
        resp = fresh_client.post(
            f"/api/final-delivery/patrol-applications/{app_no}/assign",
            json={"operator": "区站调度"},
        )
        data = resp.json()
        assert data["ok"] is False
        assert "派班冲突" in data["message"]
        assert "TREE-0006" in data["message"]

        # 2.2 查清未归测量并补报 09:54 的 72 厘米
        resp = fresh_client.post(
            f"/api/final-delivery/observations/{vid}/report",
            json={"operator": "孟监测", "reported_at": "2026-12-07 10:05:00"},
        )
        data = resp.json()
        assert data["ok"] is True, data
        assert data["observation"]["delivery_state"] == "可采用"
        assert data["observation"]["report_state"] == "已回报"

        # 2.3 试图采用 10:03 误挂 → 拒绝，且不得产生终测回执
        resp = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={
                "tree_code": "T6",
                "adopted_observation_id": mid,
                "decision": "保留当班继续交付",
                "handler": "孟监测",
            },
        )
        data = resp.json()
        assert data["ok"] is False
        assert "误挂" in data["message"]
        assert "生长结论" in data["message"] or "生长正常" in data["message"]
        assert fresh_client.get("/api/final-delivery/receipts/T6").status_code == 404

        # 2.4 古树登记通用动作「登记死亡」重复办理 → 合并到唯一原回执
        resp = fresh_client.post(
            f"/api/tree_register/{t6_id}/actions",
            json={"action": "登记死亡", "operator": "林巡护", "event_time": "2026-12-07 10:00:00"},
        )
        data = resp.json()
        assert data["ok"] is True, data
        assert data["entry"]["status"] == "已死亡"
        assert data["entry"]["死亡回执编号"] == info["death_receipt_no"]
        assert len(_ledger().list_death_receipts()) == 1

        # 专用死亡登记接口再次上报同一棵树（不同幂等键）→ 仍是同一张回执
        resp = fresh_client.post(
            "/api/final-delivery/death-registrations",
            json={"tree_code": "T6", "death_time": "2026-12-07 10:00:30", "reporter": "林巡护"},
        )
        data = resp.json()
        assert data["ok"] is True and data["duplicated"] is True
        assert data["receipt"]["receipt_no"] == info["death_receipt_no"]
        assert len(_ledger().list_death_receipts()) == 1

        # 2.5 开具终测交割回执，实际采用 GROW-T6-0954，保留原班继续交付
        resp = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={
                "tree_code": "T6",
                "adopted_observation_id": vid,
                "decision": "保留当班继续交付",
                "handler": "孟监测",
            },
        )
        data = resp.json()
        assert data["ok"] is True, data
        assert data["duplicated"] is False
        receipt = data["receipt"]
        # 终测回执编号含开具日期（以服务端实际开具时间为准），只校验结构与树编号
        assert receipt["receipt_no"].startswith("FD-")
        assert "TREE0006" in receipt["receipt_no"]
        assert receipt["adopted_obs_id"] == vid
        assert receipt["adopted_obs_no"] == "GROW-T6-0954"
        assert receipt["adopted_value"] == "72厘米"
        assert receipt["adopted_measure_at"] == "2026-12-07 09:54:00"
        assert receipt["decision"] == "保留当班继续交付"
        assert receipt["keep_shift"] is True
        assert receipt["growth_verdict"] == "死亡前终测归档·不恢复生长正常"
        assert "72" in receipt["conclusion"] and "09:54" in receipt["conclusion"]

        # 2.6 死亡树不得通过通用生长动作恢复生长正常；误挂行也被保护
        resp = fresh_client.post(
            f"/api/growth_monitor/{vid}/actions", json={"action": "确认正常"}
        )
        assert resp.json()["ok"] is False
        resp = fresh_client.post(
            f"/api/growth_monitor/{mid}/actions", json={"action": "确认正常"}
        )
        blocked = resp.json()
        assert blocked["ok"] is False
        assert "误挂" in blocked["message"]
        from app.store import store

        t6_growth = [r for r in store.rows("growth_monitor") if r.get("古树编号") == "TREE-0006"]
        assert all(r["status"] != "生长正常" for r in t6_growth)
        adopted_row = next(r for r in t6_growth if r["id"] == vid)
        assert adopted_row["status"] == "已评估"
        assert adopted_row["终测采用"] is True
        assert adopted_row["交割状态"] == "已采用"
        mis_row = next(r for r in t6_growth if r["id"] == mid)
        assert mis_row["status"] == "已监测"

        # 2.7 重复开具终测回执 → 恢复原回执，不产生第二张
        resp = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={"tree_code": "T6", "adopted_observation_id": vid, "handler": "孟监测"},
        )
        data = resp.json()
        assert data["ok"] is True and data["duplicated"] is True
        assert data["receipt"]["receipt_no"] == receipt["receipt_no"]
        assert len(_ledger().list_final_receipts()) == 1

        # 2.8 录入人员处置 10:03 未采用误挂观测
        resp = fresh_client.post(
            f"/api/final-delivery/observations/{mid}/dispose",
            json={"disposition": "驳回误挂", "reason": "晚于10:00死亡确认且疑似邻树串挂", "operator": "录入人员"},
        )
        data = resp.json()
        assert data["ok"] is True, data
        assert data["observation"]["delivery_state"] == "已驳回"

        # 已采用观测不允许再处置
        resp = fresh_client.post(
            f"/api/final-delivery/observations/{vid}/dispose",
            json={"disposition": "作废", "operator": "录入人员"},
        )
        assert resp.json()["ok"] is False

        # 2.9 原班闭合后，邻树同班次派班成功
        resp = fresh_client.post(
            f"/api/final-delivery/patrol-applications/{app_no}/assign",
            json={"operator": "区站调度"},
        )
        data = resp.json()
        assert data["ok"] is True, data
        assert data["application"]["state"] == "已派班"
        assert data["application"]["assigned_ranger"] == "林巡护"
        assert data["shift_task"]["tree_code"] == "TREE-0007"
        assert data["shift_task"]["state"] == "已派班"

        # 2.10 模拟浏览器中断后重开：死亡详情 + 生长监测待办均恢复原回执
        case = fresh_client.get("/api/final-delivery/cases/T6").json()
        assert case["stage"] == "已办结"
        assert case["death_receipt"]["receipt_no"] == info["death_receipt_no"]
        assert case["delivery_receipt"]["receipt_no"] == receipt["receipt_no"]
        assert case["delivery_receipt"]["adopted_obs_id"] == vid
        t6_task = next(t for t in case["shift_tasks"] if t["task_no"] == info["shift_task_no"])
        assert t6_task["state"] == "已交付关闭"
        actions = [e["action"] for e in case["events"]]
        assert "登记死亡" in actions
        assert "测量回报" in actions
        assert "终测交割完成" in actions
        assert "处置观测" in actions
        assert "当班巡护员转派邻树" in actions
        # 邻树案卷上保留正式派班事件
        neighbor_case = fresh_client.get("/api/final-delivery/cases/TREE-0007").json()
        assert "邻树巡护派班" in [e["action"] for e in neighbor_case["events"]]

        queue = fresh_client.get("/api/final-delivery/todos").json()
        t6_todo = next(c for c in queue["items"] if c["tree_code"] == "TREE-0006")
        assert t6_todo["stage"] == "已办结"
        assert t6_todo["delivery_receipt"]["adopted_obs_no"] == "GROW-T6-0954"

        # 2.11 台账文件层重新打开（等价服务重启），两张回执与派班都在
        fresh_ledger = type(_ledger())(str(store.path))
        assert fresh_ledger.get_death_receipt("TREE-0006")["receipt_no"] == info["death_receipt_no"]
        assert fresh_ledger.get_final_receipt("TREE-0006")["receipt_no"] == receipt["receipt_no"]
        assert fresh_ledger.get_patrol_application(app_no)["state"] == "已派班"

    def test_death_is_final_against_other_register_actions(self, fresh_client):
        info = _bootstrap()
        # 死亡后点「确认建档」「标记濒危」都不能改离已死亡
        for action in ("确认建档", "标记濒危"):
            resp = fresh_client.post(
                f"/api/tree_register/{info['t6_tree_id']}/actions", json={"action": action}
            )
            data = resp.json()
            assert data["ok"] is False
            assert "死亡" in data["message"]
        tree = fresh_client.get(f"/api/tree_register/{info['t6_tree_id']}").json()
        assert tree["status"] == "已死亡"


# ============================================================
# 3. 转接班历史补查分支（无有效死前观测）
# ============================================================

class TestHandoverBranch:
    def test_only_post_death_misattach_routes_to_successor(self, fresh_client):
        # 先登记一棵新树 T8
        resp = fresh_client.post(
            "/api/tree_register",
            json={"values": {
                "古树编号": "T8", "树种名称": "皂荚", "树龄估算": "约200年",
                "胸径CM": "60",
            }},
        )
        assert resp.json()["ok"] is True
        t8_id = resp.json()["entry"]["id"]

        resp = fresh_client.post(
            "/api/final-delivery/death-registrations",
            json={"entry_id": t8_id, "death_time": "2026-12-07 10:00:00", "reporter": "秦巡护"},
        )
        assert resp.json()["ok"] is True

        # 10:05 挂来一笔测量（晚于死亡，自动判定事后误挂）
        resp = fresh_client.post(
            "/api/final-delivery/observations/attach",
            json={
                "tree_code": "T8", "observation_no": "GROW-T8-1005",
                "value_text": "77厘米", "measure_at": "2026-12-07 10:05:00",
                "measurer": "值班录入员",
            },
        )
        attach = resp.json()
        assert attach["ok"] is True, attach
        bad_id = attach["observation"]["id"] if "observation" in attach else attach["entry"]["id"]
        # attach 接口返回 observation=entry（原始行）；用案卷复核性质
        case = fresh_client.get("/api/final-delivery/cases/T8").json()
        bad = next(o for o in case["observations"] if o["obs_no"] == "GROW-T8-1005")
        assert bad["obs_kind"] == "事后误挂"
        bad_id = bad["obs_id"]

        # 误挂不能被采用
        resp = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={"tree_code": "T8", "adopted_observation_id": bad_id, "handler": "孟监测"},
        )
        assert resp.json()["ok"] is False

        # 无有效观测 → 转接班历史补查，不指定采用编号
        resp = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={
                "tree_code": "T8",
                "decision": "转接班历史补查",
                "handler": "孟监测",
                "successor": "高接班",
            },
        )
        data = resp.json()
        assert data["ok"] is True, data
        receipt = data["receipt"]
        assert receipt["decision"] == "转接班历史补查"
        assert receipt["keep_shift"] is False
        assert receipt["adopted_obs_id"] is None
        assert receipt["successor"] == "高接班"
        assert "历史补查" in receipt["conclusion"]

        case = fresh_client.get("/api/final-delivery/cases/T8").json()
        states = {t["task_no"]: t["state"] for t in case["shift_tasks"]}
        assert states["SHIFT-20261207-T8"] == "已交接"
        assert states["HIST-20261207-T8"] == "待历史补查"
        hist = next(t for t in case["shift_tasks"] if t["task_no"].startswith("HIST-"))
        assert hist["ranger"] == "高接班"
        assert case["stage"] == "待处置误挂"

        # 原班已交接 → 同一巡护员可立刻派往邻树申请
        resp = fresh_client.post(
            "/api/final-delivery/patrol-applications",
            json={"tree_code": "TREE-0099", "requested_ranger": "秦巡护",
                  "shift_date": "2026-12-07", "tree_name": "邻树"},
        )
        app_no = resp.json()["application"]["app_no"]
        resp = fresh_client.post(
            f"/api/final-delivery/patrol-applications/{app_no}/assign",
            json={"operator": "区站调度"},
        )
        assert resp.json()["ok"] is True, resp.json()

    def test_keep_decision_requires_adopted_observation(self, fresh_client):
        resp = fresh_client.post(
            "/api/tree_register",
            json={"values": {"古树编号": "T10", "树种名称": "朴树", "树龄估算": "约100年"}},
        )
        t10_id = resp.json()["entry"]["id"]
        fresh_client.post(
            "/api/final-delivery/death-registrations",
            json={"entry_id": t10_id, "death_time": "2026-12-07 10:00:00", "reporter": "韩巡护"},
        )
        resp = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={"tree_code": "T10", "decision": "保留当班继续交付", "handler": "孟监测"},
        )
        assert resp.json()["ok"] is False
        assert "保留当班" in resp.json()["message"]


# ============================================================
# 4. 并发交错：一棵树只有一个生效死亡登记
# ============================================================

class TestConcurrentDeathRegistration:
    def test_concurrent_reports_produce_one_receipt(self, fresh_client):
        from app.store import store
        from app.services.final_delivery import final_delivery_service

        with store.edit("tree_register"):
            rows = store.rows("tree_register")
            rows.append({
                "id": max(int(r.get("id", 0)) for r in rows) + 1,
                "status": "已建档", "pending": False, "abnormal": False,
                "古树编号": "T-CONC", "树种名称": "银杏", "树龄估算": "约90年",
            })

        barrier = threading.Barrier(8)
        results: list[dict] = []
        errors: list[Exception] = []

        def report(index: int) -> None:
            try:
                barrier.wait()
                result = final_delivery_service.register_death(
                    tree_code="T-CONC",
                    death_time="2026-12-07 10:00:00",
                    reporter=f"巡护员{index}",
                    source="并发交错上报",
                )
                results.append(result)
            except Exception as exc:  # noqa: BLE001 - 测试需要汇总并发异常
                errors.append(exc)

        threads = [threading.Thread(target=report, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert not errors, [str(e) for e in errors]
        assert len(results) == 8
        receipt_nos = {r["receipt"]["receipt_no"] for r in results}
        assert len(receipt_nos) == 1
        assert all(r["receipt"]["tree_code"] == "T-CONC" for r in results)
        death_rows = [r for r in _ledger().list_death_receipts() if r["tree_code"] == "T-CONC"]
        assert len(death_rows) == 1
        tree = store.find("tree_register", max(
            r["id"] for r in store.rows("tree_register") if r["古树编号"] == "T-CONC"
        ))
        assert tree["status"] == "已死亡"


# ============================================================
# 5. 进程重启级恢复 + 404 契约
# ============================================================

class TestRestartAndContracts:
    def test_reimport_app_recovers_both_receipts(self, fresh_client):
        info = _bootstrap()
        vid = info["valid_observation_id"]
        fresh_client.post(
            f"/api/final-delivery/observations/{vid}/report",
            json={"operator": "孟监测"},
        )
        issued = fresh_client.post(
            "/api/final-delivery/receipts/issue",
            json={"tree_code": "T6", "adopted_observation_id": vid,
                  "decision": "保留当班继续交付", "handler": "孟监测"},
        ).json()
        final_no = issued["receipt"]["receipt_no"]

        # 模拟浏览器关闭、服务/进程重启：清空 app 模块后重新装载，数据库文件不变
        for mod in list(sys.modules):
            if mod.startswith("app"):
                del sys.modules[mod]
        from app.main import app as restarted_app

        restarted_client = TestClient(restarted_app)
        case = restarted_client.get("/api/final-delivery/cases/T6").json()
        assert case["death_receipt"]["receipt_no"] == info["death_receipt_no"]
        assert case["delivery_receipt"]["receipt_no"] == final_no
        assert case["delivery_receipt"]["adopted_obs_no"] == "GROW-T6-0954"
        dr = restarted_client.get("/api/final-delivery/death-receipts/TREE-0006").json()
        assert dr["death_time"] == "2026-12-07 10:00:00"

    def test_unknown_case_returns_404(self, fresh_client):
        resp = fresh_client.get("/api/final-delivery/cases/TREE-404")
        assert resp.status_code == 404
        assert fresh_client.get("/api/final-delivery/death-receipts/TREE-404").status_code == 404
        assert fresh_client.get("/api/final-delivery/receipts/TREE-404").status_code == 404
