# 古树名木保护管理系统

古树保护工程师、巡护技师和养护专员共同管理古树名木保护信息，记录生长监测数据，制定养护方案后按规程编制保护档案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 古树登记 | `tree_register` | 古树档案 | 古树编号、树种名称、树龄估算 |
| 生长监测 | `growth_monitor` | 监测记录 | 监测编号、古树编号、新梢长度 |
| 土壤检测 | `soil_test` | 检测记录 | 检测编号、古树编号、有机质含量 |
| 养护方案 | `conserve_plan` | 养护方案 | 方案编号、古树编号、养护类型 |
| 病虫害防治 | `pest_control` | 防治记录 | 防治编号、古树编号、害虫种类 |
| 空洞探测 | `cavity_detect` | 探测记录 | 探测编号、古树编号、探测方法 |
| 修剪记录 | `pruning_record` | 修剪记录 | 修剪编号、古树编号、修剪部位 |
| 支撑加固 | `support_install` | 加固记录 | 加固编号、古树编号、支撑类型 |
| 根系保护 | `root_protect` | 保护记录 | 记录编号、古树编号、根系裸露 |
| 树干测量 | `trunk_measure` | 测量记录 | 测量编号、古树编号、胸径CM |
| 叶片分析 | `leaf_analysis` | 分析记录 | 分析编号、古树编号、叶片含氮 |
| 灌溉记录 | `irrigation_log` | 灌溉记录 | 灌溉编号、古树编号、灌溉方式 |
| 铭牌管理 | `heritage_sign` | 铭牌档案 | 铭牌编号、古树编号、铭牌材质 |
| 光照条件 | `light_condition` | 光照记录 | 记录编号、古树编号、光照强度 |
| 风险评估 | `risk_assess` | 评估记录 | 评估编号、古树编号、倒伏风险 |
| 施肥方案 | `fertilizer_plan` | 施肥记录 | 施肥编号、古树编号、肥料类型 |
| 周边环境 | `surround_env` | 环境记录 | 记录编号、古树编号、硬化面积 |
| 繁殖培育 | `propagation` | 繁殖记录 | 繁殖编号、母树编号、繁殖方式 |
| 应急救护 | `emergency_rescue` | 救护记录 | 救护编号、古树编号、受灾类型 |
| 保护档案 | `archive_report` | 档案记录 | 档案编号、古树编号、档案类型 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 终测交割回执（死亡确认 × 生长监测接续）

古树登记的「登记死亡」会开具一棵树**唯一**的生效死亡登记回执（SQLite 持久化，重复/并发上报幂等合并），
并在生长监测侧建立「终测交割」案卷。生长监测经办人凭**终测交割回执**接办死亡前最终评估：

- 查清「已实测未回报」的未归测量（如 T6 在 09:54 实测的 72 厘米），支持补报；
- 严格区分`死前实测`（实测时间早于死亡确认）与`事后误挂`（如 10:03 误挂），
  晚于死亡时刻或带误挂标记的观测**不能被终测采用、不能形成生长结论**，
  已死亡古树也不能通过「确认正常」等通用动作恢复生长正常（后端在 `GrowthMonitorService` 与
  `TreeRegisterService` 做了终局保护）；
- 终测回执记录**实际采用的死前观测编号**、终测结论、生长口径
  （`死亡前终测归档·不恢复生长正常`）和班次决定：
  `保留当班继续交付`（原班任务闭合，巡护员才可派往同时申请该班的邻树）或
  `转接班历史补查`（原班交接，生成接班历史补查任务）；
- 录入人员可对未采用/误挂观测执行`驳回误挂 / 作废 / 隔离待核 / 标记未采用`，全过程写入时间线；
- 死亡回执与终测回执都落在独立台账表（`death_receipts` / `final_receipts` /
  `shift_tasks` / `patrol_applications` / `case_events`），浏览器中断、刷新或服务重启后
  按古树编号原样恢复。

前端入口：左侧导航「终测交割」（路由 `/final-delivery`，`frontend/src/views/FinalDeliveryView.vue`），
古树登记/生长监测列表每行有「死亡详情 / 终测案卷」链接，页顶有待办摘要横幅。

后端实现：

- `app/services/ledger.py`：终测交割台账（持久化、唯一约束、时间解析）；
- `app/services/final_delivery.py`：案卷聚合与全部办理规则；
- `app/routers/final_delivery.py`：`/api/final-delivery/...` 接口（`/todos`、`/cases/{tree}`、
  `/death-receipts/{tree}`、`/receipts/{tree}`、`/death-registrations`、
  `/observations/{id}/report|dispose`、`/observations/attach`、`/receipts/issue`、
  `/patrol-applications` 与 `.../{app_no}/assign`）；
- `app/scenario_t6.py`：幂等的 T6 标准场景种子
  （TREE-0006/T6 枫香：09:54 的 72cm 未回报、10:00 死亡、10:02 邻树 TREE-0007 申请同班次、
  10:03 误挂 88cm）。`run.sh` 与 `docker-compose.yml` 默认设置
  `ANCIENT_TREE_SCENARIO=t6`；pytest 使用临时数据库且不设置该变量，保持 20 模块原始种子。
  也可手工执行：`cd backend && .venv/bin/python -m app.scenario_t6`。

场景验收测试见 `backend/tests/test_final_delivery.py`（11 个用例，覆盖完整闭环、
误挂拒绝、派班冲突、转接班分支、并发唯一死亡登记、重启恢复）。
