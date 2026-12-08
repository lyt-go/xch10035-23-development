/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 终测交割工作流类型（与后端 app/services/final_delivery.py 契约对应）。 */

export type DeliveryObservation = EntryRow & {
  obs_id: number
  obs_no: string
  value_cm: number | null
  value_text: string
  measure_at: string
  death_time: string
  obs_kind: '死前实测' | '事后误挂' | '常规监测' | string
  report_state: '未回报' | '已回报' | string
  delivery_state: string
  disposed: boolean
  admissible: boolean
  adopt_blocked_reason: string
  measurer: string
}

export type DeathReceipt = {
  receipt_no: string
  tree_code: string
  tree_id?: number
  tree_name?: string
  death_time: string
  reporter: string
  source?: string
  remark?: string
  idempotency_key?: string
  status: string
  created_at: string
}

export type FinalReceipt = {
  receipt_no: string
  tree_code: string
  death_receipt_no: string
  status: string
  adopted_obs_id: number | null
  adopted_obs_no: string | null
  adopted_value?: string
  adopted_measure_at?: string
  adopted_measurer?: string
  decision: string
  keep_shift: boolean
  successor?: string
  handler: string
  conclusion: string
  growth_verdict: string
  issued_at: string
}

export type ShiftTask = {
  task_no: string
  task_kind: string
  tree_code: string
  shift_date: string
  shift_name: string
  ranger: string
  successor?: string
  state: string
  close_requested: number | boolean
  related_death_no?: string
  related_final_no?: string
  district_request?: string
  remark?: string
}

export type PatrolApplication = {
  app_no: string
  tree_code: string
  tree_name?: string
  shift_date: string
  shift_name: string
  requested_ranger: string
  assigned_ranger?: string | null
  state: string
  applicant?: string
  remark?: string
  applied_at?: string
  assigned_at?: string | null
}

export type CaseEvent = {
  id?: number
  tree_code: string
  at: string
  actor: string
  action: string
  detail: string
  receipt_no?: string
}

export type DeliveryCase = {
  tree_code: string
  query_code: string
  tree: EntryRow | null
  death_receipt: DeathReceipt | null
  delivery_receipt: FinalReceipt | null
  observations: DeliveryObservation[]
  shift_tasks: ShiftTask[]
  patrol_applications: PatrolApplication[]
  neighbor_applications: PatrolApplication[]
  events: CaseEvent[]
  stage: string
  stage_hint: string
  counts: {
    observations: number
    unreturned: number
    candidates: number
    misattached: number
    pending_misattach: number
    disposed: number
  }
}

export type QueuedObservation = DeliveryObservation & { tree_code: string }

export type DeliveryTodos = {
  items: DeliveryCase[]
  total: number
  unreturned: QueuedObservation[]
  misattached: QueuedObservation[]
  death_receipts: DeathReceipt[]
  delivery_receipts: FinalReceipt[]
  shift_tasks: ShiftTask[]
  patrol_applications: PatrolApplication[]
}

export type DeliveryActionResult = {
  ok: boolean
  message: string
  duplicated?: boolean
  receipt?: DeathReceipt | FinalReceipt
  case?: DeliveryCase
  observation?: DeliveryObservation
  application?: PatrolApplication
  shift_task?: ShiftTask
  entry?: EntryRow
}
