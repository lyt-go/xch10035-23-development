/** 终测交割回执接口封装：待办、案卷恢复与全部办理动作。 */
import { request } from './client'
import type { DeliveryActionResult, DeliveryCase, DeliveryTodos } from '@/data/types'

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) {
    let detail = `接口返回 ${response.status}`
    try {
      const body = await response.json()
      if (body?.detail) detail = String(body.detail)
    } catch {
      /* 非 JSON 错误体时保留状态码说明 */
    }
    throw new Error(detail)
  }
  return (await response.json()) as T
}

async function postAction<T = DeliveryActionResult>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  // 业务失败（ok=false）也以 200 返回；网络/5xx 才在这里抛错
  if (!response.ok) throw new Error(`接口返回 ${response.status}，办理未完成`)
  return (await response.json()) as T
}

export function loadDeliveryTodos(): Promise<DeliveryTodos> {
  return getJson<DeliveryTodos>('/api/final-delivery/todos')
}

export function loadDeliveryCase(treeCode: string): Promise<DeliveryCase> {
  return getJson<DeliveryCase>(`/api/final-delivery/cases/${encodeURIComponent(treeCode)}`)
}

export function reportDeliveryObservation(obsId: number, operator: string, reportedAt?: string) {
  return postAction<DeliveryActionResult>(
    `/api/final-delivery/observations/${obsId}/report`,
    { operator, ...(reportedAt ? { reported_at: reportedAt } : {}) },
  )
}

export function disposeObservation(
  obsId: number,
  disposition: string,
  reason: string,
  operator: string,
) {
  return postAction<DeliveryActionResult>(
    `/api/final-delivery/observations/${obsId}/dispose`,
    { disposition, reason, operator },
  )
}

export function issueFinalReceipt(payload: {
  tree_code: string
  adopted_observation_id?: number | null
  decision?: string
  handler: string
  conclusion?: string
  successor?: string
}) {
  return postAction<DeliveryActionResult>('/api/final-delivery/receipts/issue', payload)
}

export function assignPatrolApplication(appNo: string, operator: string, assignedRanger?: string) {
  return postAction<DeliveryActionResult>(
    `/api/final-delivery/patrol-applications/${encodeURIComponent(appNo)}/assign`,
    { operator, ...(assignedRanger ? { assigned_ranger: assignedRanger } : {}) },
  )
}

export function registerDeath(payload: {
  tree_code?: string
  entry_id?: number
  death_time?: string
  reporter?: string
  remark?: string
  idempotency_key?: string
}) {
  return postAction<DeliveryActionResult>('/api/final-delivery/death-registrations', payload)
}
