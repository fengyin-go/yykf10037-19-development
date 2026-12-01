<template>
  <section class="handover-panel" data-testid="handover-panel">
    <header class="panel-head">
      <div>
        <h3>{{ mode === 'patrol' ? '跨班交班' : '跨班交班接管' }}</h3>
        <p class="panel-desc">
          {{ mode === 'patrol'
            ? '从巡逻发现签发交班包；补报复查更正不会改写已发送的附件。'
            : '导入跨班交班单办理接管、领取设备并确认实际架设。' }}
        </p>
      </div>
      <div class="panel-actions">
        <button v-if="mode === 'patrol'" class="btn primary" data-testid="open-sign" type="button" @click="openSign">
          签发交班包
        </button>
        <button v-else class="btn primary" data-testid="open-import" type="button" @click="openImport">
          导入交班单
        </button>
        <button class="btn ghost" data-testid="refresh-handover" type="button" @click="reload">刷新</button>
      </div>
    </header>

    <p v-if="message" class="panel-message" data-testid="handover-message">{{ message }}</p>
    <p v-if="error" class="error-text" data-testid="handover-error">{{ error }}</p>

    <!-- 通信保障：已接受的领取记录列表 -->
    <div v-if="mode === 'comm'" class="sub-block">
      <h4>我的交班接管与领取记录</h4>
      <p v-if="!receipts.length" class="empty-state">暂无接管记录，请先导入交班单。</p>
      <article v-for="receipt in receipts" :key="receipt.id" class="receipt-card" data-testid="`receipt-${receipt.id}`">
        <div class="receipt-head">
          <strong>{{ receipt.交班单号 }}</strong>
          <span>{{ receipt.班次 || '—' }}</span>
          <span class="chip">{{ receipt.package_status }}</span>
          <span>{{ receipt.接班队伍 }}</span>
        </div>
        <p :class="receipt.不可领取数 ? 'warn-text' : 'hint-text'" data-testid="`receipt-hint-${receipt.id}`">
          {{ receipt.领机说明 }}
        </p>
        <table class="data-table compact">
          <thead>
            <tr><th>路段</th><th>站点位置</th><th>任务状态</th><th>有效复查</th><th>领取状态</th><th>可否领机</th><th>说明</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="claim in receipt.领取记录" :key="claim.id" :data-testid="'claim-' + claim.id">
              <td>{{ claim.路段 }}</td>
              <td>{{ claim.站点位置 }}</td>
              <td>{{ claim.任务状态 }}</td>
              <td>{{ claim.有效复查 ? '有效' : '已失效' }}</td>
              <td>{{ claim.status }}</td>
              <td>{{ claim.可领取 ? '可领取' : '不可领取' }}</td>
              <td class="claim-hint">{{ claim.领机说明 }}</td>
              <td class="row-actions">
                <button
                  v-if="claim.可领取"
                  class="link"
                  type="button"
                  :data-testid="'claim-' + claim.id + '-确认领取'"
                  @click="doClaim(claim, '确认领取', receipt.接班队伍)"
                >确认领取</button>
                <button
                  v-if="claim.status !== '已交回'"
                  class="link"
                  type="button"
                  :data-testid="'claim-' + claim.id + '-交回'"
                  @click="doClaim(claim, '交回任务', receipt.接班队伍)"
                >交回任务</button>
              </td>
            </tr>
            <tr v-if="!receipt.领取记录.length">
              <td colspan="8" class="empty-state">尚未登记领取记录</td>
            </tr>
          </tbody>
        </table>
      </article>
    </div>

    <!-- 交班包列表 -->
    <div class="sub-block">
      <h4>{{ mode === 'patrol' ? '交班包与文件' : '待接管交班包' }}</h4>
      <table class="data-table compact">
        <thead>
          <tr>
            <th>交班单号</th><th>班次</th><th>原巡逻编号</th><th>指定接班队伍</th>
            <th>状态</th><th>任务（待架设/待补核/已架设）</th><th>文件版本</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="pkg in packages" :key="pkg.id" :data-testid="'package-' + pkg.id">
            <td>{{ pkg.交班单号 }}</td>
            <td>{{ pkg.班次 }}</td>
            <td>{{ pkg.原巡逻编号 }}</td>
            <td>{{ pkg.指定接班队伍 }}</td>
            <td>{{ pkg.status }}</td>
            <td>{{ pkg.有效待架设任务数 }} / {{ pkg.待补核任务数 }} / {{ pkg.已架设任务数 }}</td>
            <td>{{ pkg.文件版本数 }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="'select-' + pkg.id" @click="selectPackage(pkg.id)">
                查看
              </button>
              <button
                v-if="mode === 'comm' && pkg.status !== '已完成'"
                class="link"
                type="button"
                :data-testid="'takeover-' + pkg.id"
                @click="doTakeover(pkg)"
              >确认接管</button>
              <button
                v-if="mode === 'patrol'"
                class="link"
                type="button"
                :data-testid="'export-' + pkg.id"
                @click="doExport(pkg)"
              >导出交班文件</button>
            </td>
          </tr>
          <tr v-if="!packages.length">
            <td colspan="8" class="empty-state">暂无交班包</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 选中交班包详情 -->
    <div v-if="detail" class="sub-block" data-testid="package-detail">
      <h4>交班包 {{ detail.package.交班单号 }}</h4>
      <p class="hint-text">
        班次：{{ detail.package.班次 }}　原巡逻编号：{{ detail.package.原巡逻编号 }}
        现场复查证据：{{ detail.package.现场复查证据 }}
      </p>

      <table class="data-table compact">
        <thead>
          <tr>
            <th>路段</th><th>站点位置</th><th>复查结论</th><th>任务状态</th><th>有效</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="task in detail.tasks" :key="task.id" :data-testid="'task-' + task.id">
            <td>{{ task.路段 }}</td>
            <td>{{ task.站点位置 }}</td>
            <td>{{ task.复查结论 }}</td>
            <td>{{ task.任务状态 }}</td>
            <td>{{ task.有效 ? '有效' : '失效' }}</td>
            <td class="row-actions">
              <button
                v-if="mode === 'patrol' && task.任务状态 === '待补核'"
                class="link"
                type="button"
                :data-testid="'supplement-' + task.id"
                @click="openSupplement(task)"
              >补报复查</button>
              <button
                v-if="mode === 'comm' && task.任务状态 === '待补核'"
                class="link"
                type="button"
                :data-testid="'recheck-' + task.id"
                @click="openRecheck(task)"
              >补核</button>
              <button
                v-if="mode === 'comm' && task.可确认架设"
                class="link"
                type="button"
                :data-testid="'erect-' + task.id"
                @click="doErect(task)"
              >确认架设</button>
            </td>
          </tr>
        </tbody>
      </table>

      <h4>交班文件（历史版本各自可查）</h4>
      <label class="viewer-field">
        <span>以哪支队伍身份打开</span>
        <input v-model="viewerTeam" data-testid="viewer-team" :placeholder="detail.package.指定接班队伍" />
      </label>
      <table class="data-table compact">
        <thead>
          <tr><th>文件名</th><th>版本</th><th>来源</th><th>上传人</th><th>上传时间</th><th>是否有效</th><th>说明</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="file in detail.files" :key="file.id" :data-testid="'file-' + file.id">
            <td>{{ file.文件名 }}</td>
            <td>{{ file.文件版本 }}</td>
            <td>{{ file.来源 }}</td>
            <td>{{ file.上传人 }}</td>
            <td>{{ file.上传时间 }}</td>
            <td>{{ file.是否有效 ? '有效' : '历史失效' }}</td>
            <td>{{ file.说明 }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="'file-' + file.id + '-open'" @click="openFile(file)">
                打开
              </button>
              <button class="link" type="button" :data-testid="'file-' + file.id + '-download'" @click="doDownload(file)">
                下载原件
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 签发交班包 -->
    <div v-if="showSign" class="modal-backdrop" data-testid="sign-modal">
      <form class="modal" @submit.prevent="submitSign">
        <h3>签发跨班交班包</h3>
        <label class="create-field">
          <span>巡逻记录ID（可多选，逗号分隔）</span>
          <input v-model="signValues.巡逻记录ID" data-testid="sign-patrol-ids" required />
        </label>
        <label class="create-field">
          <span>班次</span>
          <input v-model="signValues.班次" data-testid="sign-shift" required placeholder="如 2026-08-18 白班" />
        </label>
        <label class="create-field">
          <span>指定接班队伍</span>
          <input v-model="signValues.指定接班队伍" data-testid="sign-team" required />
        </label>
        <label class="create-field">
          <span>签发人</span>
          <input v-model="signValues.签发人" data-testid="sign-issuer" required />
        </label>
        <label class="create-field">
          <span>现场复查证据</span>
          <input v-model="signValues.现场复查证据" data-testid="sign-evidence" placeholder="留空则取巡逻复查结论" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showSign = false">取消</button>
          <button class="btn primary" data-testid="submit-sign" type="submit">确认签发</button>
        </div>
      </form>
    </div>

    <!-- 补报复查 -->
    <div v-if="supplementTask" class="modal-backdrop" data-testid="supplement-modal">
      <form class="modal" @submit.prevent="submitSupplement">
        <h3>补报复查更正 · {{ supplementTask.路段 }}</h3>
        <p class="hint-text">补报只更新巡逻记录与任务，不会改写已经发送的交班附件。</p>
        <label class="create-field">
          <span>复查结论</span>
          <input v-model="supplementValues.复查结论" data-testid="supplement-conclusion" required />
        </label>
        <label class="create-field">
          <span>复查证据</span>
          <input v-model="supplementValues.复查证据" data-testid="supplement-evidence" required />
        </label>
        <label class="create-field">
          <span>补报人</span>
          <input v-model="supplementValues.补报人" data-testid="supplement-operator" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="supplementTask = null">取消</button>
          <button class="btn primary" data-testid="submit-supplement" type="submit">提交补报</button>
        </div>
      </form>
    </div>

    <!-- 补核（通信保障） -->
    <div v-if="recheckTarget" class="modal-backdrop" data-testid="recheck-modal">
      <form class="modal" @submit.prevent="submitRecheck">
        <h3>补核失效复查 · {{ recheckTarget.路段 }}</h3>
        <p class="hint-text">必须提交新的复查结论与证据；旧文件中的失效复查不能直接用于确认架设。</p>
        <label class="create-field">
          <span>最新复查结论</span>
          <input v-model="recheckValues.复查结论" data-testid="recheck-conclusion" required />
        </label>
        <label class="create-field">
          <span>复查证据</span>
          <input v-model="recheckValues.复查证据" data-testid="recheck-evidence" required />
        </label>
        <label class="create-field">
          <span>是否仍需架设</span>
          <select v-model="recheckValues.架设必要" data-testid="recheck-needed">
            <option value="是">仍需架设</option>
            <option value="否">盲区已消除，无需架设</option>
          </select>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="recheckTarget = null">取消</button>
          <button class="btn primary" data-testid="submit-recheck" type="submit">提交补核</button>
        </div>
      </form>
    </div>

    <!-- 导入交班单 -->
    <div v-if="showImport" class="modal-backdrop" data-testid="import-modal">
      <form class="modal" @submit.prevent="submitImport">
        <h3>通信保障导入交班单</h3>
        <label class="create-field">
          <span>交班单号</span>
          <input v-model="importValues.交班单号" data-testid="import-number" required />
        </label>
        <label class="create-field">
          <span>文件指纹（留空取最新版本）</span>
          <input v-model="importValues.文件指纹" data-testid="import-fingerprint" />
        </label>
        <label class="create-field">
          <span>接班队伍</span>
          <input v-model="importValues.接班队伍" data-testid="import-team" required />
        </label>
        <label class="create-field">
          <span>操作人</span>
          <input v-model="importValues.操作人" data-testid="import-operator" />
        </label>
        <label class="create-field">
          <span>文件内容（粘贴勾选交班单导出的文本，可留空）</span>
          <textarea v-model="importValues.文件内容" data-testid="import-content" rows="4" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showImport = false">取消</button>
          <button class="btn primary" data-testid="submit-import" type="submit">确认导入</button>
        </div>
      </form>
    </div>

    <!-- 打开文件（权限视图） -->
    <div v-if="fileView" class="modal-backdrop" data-testid="file-modal">
      <div class="modal">
        <h3>交班文件 {{ fileView.fileName }}</h3>
        <p v-if="fileView.limited" class="warn-text" data-testid="file-limited">
          未由指定接班队伍打开，仅可查看已有隐患。
        </p>
        <template v-if="fileView.limited">
          <ul class="hazard-list">
            <li v-for="(hazard, index) in fileView.hazards" :key="index">
              {{ hazard.巡逻编号 }} · {{ hazard.巡逻区域 }}：{{ hazard.发现隐患 }}
            </li>
          </ul>
        </template>
        <pre v-else class="file-content" data-testid="file-content">{{ fileView.content }}</pre>
        <div class="page-actions">
          <button class="btn" type="button" @click="fileView = null">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  claimEquipment,
  confirmErection,
  downloadHandoverFile,
  downloadPackageExport,
  getHandoverPackage,
  importHandoverFile,
  listHandoverPackages,
  listReceipts,
  recheckTask,
  registerHandoverExport,
  signHandoverPackage,
  supplementPatrol,
  takeOverPackage,
  viewHandoverFile,
  type HandoverFile,
  type HandoverReceipt,
  type HandoverTask,
  type PackageDetail,
  type PackageSummary,
} from '@/api/handover'

const props = defineProps<{ mode: 'patrol' | 'comm' }>()

const packages = ref<PackageSummary[]>([])
const receipts = ref<HandoverReceipt[]>([])
const detail = ref<PackageDetail | null>(null)
const message = ref('')
const error = ref('')
const showSign = ref(false)
const showImport = ref(false)
const signValues = ref({ 巡逻记录ID: '', 班次: '', 指定接班队伍: '', 签发人: '', 现场复查证据: '' })
const supplementTask = ref<HandoverTask | null>(null)
const supplementValues = ref({ 复查结论: '', 复查证据: '', 补报人: '' })
const recheckTarget = ref<HandoverTask | null>(null)
const recheckValues = ref({ 复查结论: '', 复查证据: '', 架设必要: '是' })
const importValues = ref({ 交班单号: '', 文件指纹: '', 接班队伍: '', 操作人: '', 文件内容: '' })
const viewerTeam = ref('')
const fileView = ref<{
  fileName: string
  limited: boolean
  hazards: { 巡逻编号: string; 巡逻区域: string; 发现隐患: string }[]
  content: string
} | null>(null)

const teamForActions = computed(() => {
  if (props.mode === 'comm') return importValues.value.接班队伍 || detail.value?.package.指定接班队伍 || ''
  return detail.value?.package.指定接班队伍 || ''
})

async function reload() {
  error.value = ''
  try {
    packages.value = await listHandoverPackages()
    if (props.mode === 'comm') receipts.value = await listReceipts()
    if (detail.value) detail.value = await getHandoverPackage(detail.value.package.id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '交班数据读取失败'
  }
}

function openSign() {
  signValues.value = { 巡逻记录ID: '', 班次: '', 指定接班队伍: '', 签发人: '', 现场复查证据: '' }
  showSign.value = true
}

async function submitSign() {
  error.value = ''
  message.value = ''
  try {
    const ids = signValues.value.巡逻记录ID
      .split(/[,，\s]+/)
      .filter(Boolean)
      .map((item) => (Number.isNaN(Number(item)) ? item : Number(item)))
    const result = await signHandoverPackage({ ...signValues.value, 巡逻记录ID: ids })
    showSign.value = false
    detail.value = result
    message.value = `交班包 ${result.package.交班单号} 已签发，文件版本 ${result.files[0]?.文件版本 ?? 1}`
    await reload()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '签发失败'
  }
}

async function selectPackage(packageId: number) {
  error.value = ''
  try {
    detail.value = await getHandoverPackage(packageId)
    viewerTeam.value = ''
  } catch (err) {
    error.value = err instanceof Error ? err.message : '交班包详情读取失败'
  }
}

async function doExport(pkg: PackageSummary) {
  error.value = ''
  try {
    const file = await registerHandoverExport(pkg.id, '当班值班员')
    await downloadPackageExport(pkg.id, file.文件名)
    message.value = `已导出 ${file.文件名}（版本 ${file.文件版本}）`
    await reload()
    await selectPackage(pkg.id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '导出失败'
  }
}

function openSupplement(task: HandoverTask) {
  supplementTask.value = task
  supplementValues.value = { 复查结论: '', 复查证据: '', 补报人: '' }
}

async function submitSupplement() {
  if (!supplementTask.value || !detail.value) return
  error.value = ''
  try {
    const result = await supplementPatrol(detail.value.package.id, {
      ...supplementValues.value,
      巡逻记录ID: supplementTask.value.巡逻记录ID,
      路段: supplementTask.value.路段,
    })
    message.value = result.message
    supplementTask.value = null
    await reload()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '补报失败'
  }
}

function openRecheck(task: HandoverTask) {
  recheckTarget.value = task
  recheckValues.value = { 复查结论: '', 复查证据: '', 架设必要: '是' }
}

async function submitRecheck() {
  if (!recheckTarget.value) return
  error.value = ''
  try {
    const result = await recheckTask(recheckTarget.value.id, {
      复查结论: recheckValues.value.复查结论,
      复查证据: recheckValues.value.复查证据,
      架设必要: recheckValues.value.架设必要 === '是',
    })
    message.value = result.message
    recheckTarget.value = null
    await reload()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '补核失败'
  }
}

function openImport() {
  importValues.value = { 交班单号: '', 文件指纹: '', 接班队伍: '', 操作人: '', 文件内容: '' }
  showImport.value = true
}

async function submitImport() {
  error.value = ''
  try {
    const result = await importHandoverFile({ ...importValues.value })
    showImport.value = false
    message.value = result.message
    await reload()
    await selectPackage(result.package.id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '导入失败'
  }
}

async function doTakeover(pkg: PackageSummary) {
  error.value = ''
  try {
    const team = props.mode === 'comm'
      ? (importValues.value.接班队伍 || pkg.指定接班队伍)
      : pkg.指定接班队伍
    const result = await takeOverPackage(pkg.id, team, '当班值班员')
    message.value = result.message
    await reload()
    await selectPackage(pkg.id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '确认接管失败'
  }
}

async function doClaim(claim: { id: number }, action: string, teamHint = '') {
  error.value = ''
  try {
    const team = teamHint || detail.value?.package.指定接班队伍 || teamForActions.value
    const result = await claimEquipment(claim.id, action, team, '当班值班员')
    message.value = result.message
    await reload()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '领取操作失败'
  }
}

async function doErect(task: HandoverTask) {
  error.value = ''
  try {
    const team = detail.value?.package.指定接班队伍 || teamForActions.value
    const result = await confirmErection(task.id, team, '当班值班员')
    message.value = result.message
    await reload()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '确认架设失败'
  }
}

function currentViewerTeam(): string {
  return viewerTeam.value || (props.mode === 'comm' ? (detail.value?.package.指定接班队伍 ?? '') : '')
}

async function openFile(file: HandoverFile) {
  error.value = ''
  try {
    const viewer = currentViewerTeam()
    const payload = await viewHandoverFile(file.id, viewer)
    if (payload.limited_view) {
      fileView.value = {
        fileName: file.文件名,
        limited: true,
        hazards: (payload['已有隐患'] as { 巡逻编号: string; 巡逻区域: string; 发现隐患: string }[]) ?? [],
        content: '',
      }
    } else {
      fileView.value = {
        fileName: file.文件名,
        limited: false,
        hazards: [],
        content: String((payload['文件'] as { 快照?: string })?.快照 ?? ''),
      }
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '打开文件失败'
  }
}

async function doDownload(file: HandoverFile) {
  error.value = ''
  try {
    await downloadHandoverFile(file.id, currentViewerTeam(), file.文件名)
    message.value = `已下载 ${file.文件名}`
  } catch (err) {
    error.value = err instanceof Error ? err.message : '下载文件失败'
  }
}

watch(() => props.mode, () => {
  detail.value = null
  message.value = ''
  error.value = ''
  void reload()
})

onMounted(reload)
</script>
