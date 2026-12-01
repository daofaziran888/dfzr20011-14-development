/** 岸线图组签收单接口：相册多选提交、逐条研判、确认、登记绑定与回查。 */
import { request } from './client'

export const GROUP_ROLES = ['全景', '近景', '标识'] as const
export type GroupRole = (typeof GROUP_ROLES)[number]

export interface GroupMemberInput {
  photo_id: number
  role: string
  upload_state?: string
  uploaded?: boolean
  shot_date?: string
  device_id?: string
  group_key?: string
}

export interface GroupSubmitPayload {
  observation_id: number
  shoot_date: string
  group_key: string
  device_id: string
  ack_delayed?: boolean
  require_confirmation?: boolean
  upload_failed?: boolean
  selections: GroupMemberInput[]
}

export interface ReceiptMember {
  photo_id: number
  role: string
  shot_date: string
  upload_state: string
  uploaded: boolean
  device_id: string
  group_key: string
  description: string
}

export interface ExcludedPhoto {
  photo_id: number
  role: string
  原因: string
  拍摄日: string
  设备: string
}

export interface DeviceTodo {
  id: number
  登记编号: string
  设备编号: string
  关联照片号: string
  待办类型: string
  status: string
  [key: string]: string | number | boolean
}

export interface ReceiptRow {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  观测记录ID: number
  观测编号: string
  图组编号: string
  提交设备: string
  拍摄日: string
  照片号: string
  照片数: string
  签收结果: string
  登记编号: string
  负责人: string
  备注说明: string
  回执状态: string
  待回执: boolean
  上传失败: boolean
  待核办: boolean
  未采用图组: boolean
  未采用原因: string
  混用图组: string[]
  缺失角色: string[]
  重复照片: number[]
  日期不一致照片: number[]
  选中照片号: number[]
  照片明细: ReceiptMember[]
  全部照片: ReceiptMember[]
  排除照片: ExcludedPhoto[]
  设备待办: DeviceTodo[]
  [key: string]: unknown
}

export interface GroupSubmitResult {
  ok: boolean
  message: string
  entry: ReceiptRow | null
  receipt_id: number | null
  duplicate: boolean
  accepted: boolean
  selected_photo_ids: number[]
  excluded_photo_ids: number[]
  deduped_photo_ids: number[]
  missing_roles: string[]
  pending_todos: DeviceTodo[]
  unused_groups: ReceiptRow[]
}

export interface ListResult<T> {
  items: T[]
  total: number
}

export interface ActionResponse {
  ok: boolean
  message: string
  entry?: ReceiptRow | null
}

async function jsonPost<T>(path: string, body?: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

async function jsonGet<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export function submitBanklineGroup(payload: GroupSubmitPayload): Promise<GroupSubmitResult> {
  return jsonPost<GroupSubmitResult>('/api/bankline/receipts', payload)
}

export function listReceipts(observationId?: number): Promise<ListResult<ReceiptRow>> {
  const query = observationId ? `?observation_id=${observationId}` : ''
  return jsonGet<ListResult<ReceiptRow>>(`/api/bankline/receipts${query}`)
}

export function listUnusedGroups(observationId?: number): Promise<ListResult<ReceiptRow>> {
  const query = observationId ? `?observation_id=${observationId}` : ''
  return jsonGet<ListResult<ReceiptRow>>(`/api/bankline/unused-groups${query}`)
}

export function listPendingReviews(): Promise<ListResult<ReceiptRow>> {
  return jsonGet<ListResult<ReceiptRow>>('/api/bankline/pending-reviews')
}

export function listDeviceTodos(deviceId?: string): Promise<ListResult<DeviceTodo>> {
  const query = deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : ''
  return jsonGet<ListResult<DeviceTodo>>(`/api/bankline/device-todos${query}`)
}

export function confirmReceipt(receiptId: number): Promise<ActionResponse> {
  return jsonPost<ActionResponse>(`/api/bankline/receipts/${receiptId}/confirm`)
}

export function registerBanklineObservation(banklineId: number): Promise<ActionResponse> {
  return jsonPost<ActionResponse>(`/api/bankline/${banklineId}/register`)
}

export function listBanklinePhotos(banklineId: number): Promise<ListResult<{ id: number; 图片描述: string }>> {
  return jsonGet<ListResult<{ id: number; 图片描述: string }>>(`/api/bankline/${banklineId}/photos`)
}
