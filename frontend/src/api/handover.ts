import { request } from './client'

/** 跨班交班：巡逻签发交班包，通信保障导入接管、领取设备并确认架设。 */

export type HandoverTask = {
  id: number
  package_id: number
  巡逻记录ID: number
  交班单号: string
  原巡逻编号: string
  路段: string
  站点位置: string
  覆盖范围: string
  设备类型: string
  复查结论: string
  复查证据: string
  任务状态: string
  有效: boolean
  status: string
  可确认架设?: boolean
  架设时间?: string
  备注说明?: string
}

export type HandoverFile = {
  id: number
  package_id: number
  文件名: string
  文件版本: number
  文件指纹: string
  来源: string
  上传人: string
  上传时间: string
  是否有效: boolean
  status: string
  说明: string
}

export type HandoverPackage = {
  id: number
  status: string
  交班单号: string
  班次: string
  巡逻区域: string
  原巡逻编号: string
  现场复查证据: string
  指定接班队伍: string
  签发人: string
  签发时间: string
  当前记录版本: number
  文件指纹: string
  备注说明?: string
}

export type EquipmentClaim = {
  id: number
  task_id: number
  status: string
  路段: string
  站点位置: string
  设备类型: string
  任务状态: string
  有效复查: boolean
  可领取: boolean
  领机说明: string
  领取人?: string
  领取时间?: string
  交回时间?: string
}

export type HandoverReceipt = {
  id: number
  package_id: number
  status: string
  交班单号: string
  接班队伍: string
  接受人: string
  接受时间: string
  package_status: string
  班次: string
  指定接班队伍: string
  可领取数: number
  不可领取数: number
  领机说明: string
  领取记录: EquipmentClaim[]
}

export type PackageDetail = {
  package: HandoverPackage
  tasks: HandoverTask[]
  receipts: HandoverReceipt[]
  files: HandoverFile[]
  supplements: Array<Record<string, string | number>>
}

export type PackageSummary = HandoverPackage & {
  任务数: number
  待补核任务数: number
  有效待架设任务数: number
  已架设任务数: number
  文件版本数: number
}

export type ImportResult = {
  package: HandoverPackage
  file: HandoverFile
  receipt: HandoverReceipt
  tasks: HandoverTask[]
  有效任务数: number
  待补核任务数: number
  重复导入: boolean
  文件有效: boolean
  message: string
}

async function json<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) {
    let detail = fallback
    try {
      const payload = await response.json()
      if (payload && typeof payload.detail === 'string') detail = payload.detail
    } catch {
      /* 保持默认错误文案 */
    }
    throw new Error(detail)
  }
  return (await response.json()) as T
}

export async function listHandoverPackages(keyword = ''): Promise<PackageSummary[]> {
  const query = keyword ? `?keyword=${encodeURIComponent(keyword)}` : ''
  const payload = await json<{ items: PackageSummary[] }>(
    await request(`/api/handover/packages${query}`),
    '交班包读取失败',
  )
  return payload.items
}

export async function getHandoverPackage(packageId: number): Promise<PackageDetail> {
  return await json<PackageDetail>(
    await request(`/api/handover/packages/${packageId}`),
    '交班包详情读取失败',
  )
}

export async function signHandoverPackage(values: Record<string, unknown>): Promise<PackageDetail> {
  return await json<PackageDetail>(
    await request('/api/handover/packages', {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
    '交班包签发失败',
  )
}

export async function supplementPatrol(
  packageId: number,
  values: Record<string, unknown>,
): Promise<{ message: string }> {
  return await json<{ message: string }>(
    await request(`/api/handover/packages/${packageId}/supplements`, {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
    '复查补报失败',
  )
}

export async function importHandoverFile(values: Record<string, unknown>): Promise<ImportResult> {
  return await json<ImportResult>(
    await request('/api/handover/imports', {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
    '交班文件导入失败',
  )
}

export async function takeOverPackage(
  packageId: number,
  team: string,
  operator: string,
): Promise<{ message: string }> {
  return await json<{ message: string }>(
    await request(`/api/handover/packages/${packageId}/takeover`, {
      method: 'POST',
      body: JSON.stringify({ team, operator }),
    }),
    '确认接管失败',
  )
}

export async function listReceipts(params: { team?: string; packageId?: number } = {}): Promise<HandoverReceipt[]> {
  const query = new URLSearchParams()
  if (params.team) query.set('team', params.team)
  if (params.packageId) query.set('package_id', String(params.packageId))
  const suffix = query.toString() ? `?${query.toString()}` : ''
  const payload = await json<{ items: HandoverReceipt[] }>(
    await request(`/api/handover/receipts${suffix}`),
    '领取记录读取失败',
  )
  return payload.items
}

export async function claimEquipment(
  claimId: number,
  action: string,
  team: string,
  operator = '',
): Promise<{ message: string }> {
  return await json<{ message: string }>(
    await request(`/api/handover/claims/${claimId}/actions`, {
      method: 'POST',
      body: JSON.stringify({ action, team, operator }),
    }),
    '领取设备操作失败',
  )
}

export async function confirmErection(
  taskId: number,
  team: string,
  operator = '',
): Promise<{ message: string }> {
  return await json<{ message: string }>(
    await request(`/api/handover/tasks/${taskId}/erection`, {
      method: 'POST',
      body: JSON.stringify({ team, operator }),
    }),
    '确认架设失败',
  )
}

export async function recheckTask(taskId: number, values: Record<string, unknown>): Promise<{ message: string }> {
  return await json<{ message: string }>(
    await request(`/api/handover/tasks/${taskId}/recheck`, {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
    '补核失败',
  )
}

export async function listHandoverFiles(packageId?: number): Promise<HandoverFile[]> {
  const suffix = packageId ? `?package_id=${packageId}` : ''
  const payload = await json<{ items: HandoverFile[] }>(
    await request(`/api/handover/files${suffix}`),
    '交班文件读取失败',
  )
  return payload.items
}

export async function viewHandoverFile(fileId: number, viewerTeam: string): Promise<Record<string, unknown>> {
  const query = new URLSearchParams({ viewer_team: viewerTeam }).toString()
  return await json<Record<string, unknown>>(
    await request(`/api/handover/files/${fileId}?${query}`),
    '交班文件打开失败',
  )
}

export async function downloadHandoverFile(fileId: number, viewerTeam: string, fileName: string): Promise<void> {
  const query = new URLSearchParams({ viewer_team: viewerTeam }).toString()
  const response = await request(`/api/handover/files/${fileId}/download?${query}`)
  if (!response.ok) throw new Error('交班文件下载失败，请确认是否为指定接班队伍')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = fileName
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function registerHandoverExport(packageId: number, uploader: string): Promise<HandoverFile> {
  const payload = await json<{ file: HandoverFile }>(
    await request(`/api/handover/packages/${packageId}/exports`, {
      method: 'POST',
      body: JSON.stringify({ uploader }),
    }),
    '交班文件导出登记失败',
  )
  return payload.file
}

export async function downloadPackageExport(packageId: number, fileName: string): Promise<void> {
  const response = await request(`/api/handover/packages/${packageId}/export`)
  if (!response.ok) throw new Error('交班文件导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = fileName
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}
