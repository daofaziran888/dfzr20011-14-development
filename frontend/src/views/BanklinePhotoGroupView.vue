<template>
  <section class="page receipt-page" data-testid="bankline-photo-group-page">
    <header class="page-head">
      <div>
        <h2>岸线图组签收单</h2>
        <p class="page-desc">
          对着同一段冲刷边缘，多选相册里的全景、护坡近景和桩牌三张图，逐条核对它们能否用于本轮复测。
          只有同一记录、同一拍摄日的不同照片才能组成签收。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/bankline">返回岸线列表</RouterLink>
        <button class="btn" data-testid="reload-receipts" type="button" @click="loadAll">刷新台账</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">签收单总数</span>
        <strong class="stat-value">{{ receipts.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待核办件</span>
        <strong class="stat-value" :class="{ 'warn-value': pendingReviews.length }">{{ pendingReviews.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">未采用图组</span>
        <strong class="stat-value">{{ unusedGroups.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">原设备待办</span>
        <strong class="stat-value" :class="{ 'warn-value': todos.length }">{{ todos.length }}</strong>
      </article>
    </div>

    <p v-if="errorMessage" class="error-text" role="alert" data-testid="form-error">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-text" role="status" data-testid="form-notice">{{ notice }}</p>

    <div class="card">
      <h3 class="block-title">1. 选择岸线观测记录、拍摄日与提交设备</h3>
      <div class="form-grid">
        <label class="field">
          <span>岸线观测记录（同一记录）</span>
          <select v-model="observationId" data-testid="select-observation" @change="onObservationChange">
            <option value="" disabled>请选择岸线观测</option>
            <option v-for="b in banklines" :key="b.id" :value="Number(b.id)">
              #{{ b.id }} {{ b['观测点位'] }}｜{{ b['记录日期'] }}｜{{ b.status }}
            </option>
          </select>
        </label>
        <label class="field">
          <span>拍摄日（同一拍摄日）</span>
          <input v-model="shootDate" type="date" data-testid="input-shoot-date" />
        </label>
        <label class="field">
          <span>图组编号（手机/批次）</span>
          <input v-model="groupKey" data-testid="input-group-key" placeholder="如 PHONE-A-G1" />
        </label>
        <label class="field">
          <span>提交设备（待办指回）</span>
          <input v-model="deviceId" data-testid="input-device" placeholder="如 PHONE-A" />
        </label>
      </div>
      <div class="form-checks">
        <label class="check-label">
          <input v-model="ackDelayed" type="checkbox" data-testid="chk-ack-delayed" />
          压住首份回执（模拟回条迟到）
        </label>
        <label class="check-label">
          <input v-model="requireConfirm" type="checkbox" data-testid="chk-require-confirm" />
          齐套后仍需手动「确认签收」
        </label>
        <label class="check-label">
          <input v-model="uploadFailed" type="checkbox" data-testid="chk-upload-failed" />
          本次整组上传失败（留待核办）
        </label>
      </div>

      <h3 class="block-title">2. 多选相册照片（点卡片加入；同一张重复点选只对应一个照片号）</h3>
      <div class="album-grid" data-testid="album-grid">
        <button
          v-for="p in photos"
          :key="p.id"
          type="button"
          class="photo-card"
          :class="{ selected: isSelected(Number(p.id)) }"
          :data-testid="`photo-option-${p.id}`"
          @click="togglePhoto(p)"
        >
          <span class="photo-thumb">{{ photoGlyph(p) }}</span>
          <span class="photo-meta">
            <strong>照片号 {{ p.id }}</strong>
            <span>{{ p['图片描述'] || '—' }}</span>
            <span class="muted">{{ p['拍摄位置'] }}｜{{ p['拍摄时间'] }}｜{{ p['分类标签'] }}</span>
          </span>
          <span v-if="isSelected(Number(p.id))" class="pick-flag">已选</span>
        </button>
        <p v-if="!photos.length" class="empty-state">相册（现场影像）暂无照片，请先在「现场影像」模块登记。</p>
      </div>

      <h3 class="block-title">3. 逐条指定角色与上传状态，查看能否用于本轮复测</h3>
      <div class="selected-list" data-testid="selected-list">
        <div
          v-for="s in selected"
          :key="s.photo_id"
          class="selected-row"
          :data-testid="`selected-${s.photo_id}`"
        >
          <span class="sel-id">照片号 {{ s.photo_id }}</span>
          <select v-model="s.role" data-testid="role-select">
            <option v-for="r in ROLES" :key="r" :value="r">{{ r }}</option>
          </select>
          <select v-model="s.upload_state" data-testid="upload-state-select">
            <option value="已上传">已上传</option>
            <option value="上传中">上传中</option>
            <option value="未上传">未上传</option>
            <option value="上传失败">上传失败</option>
          </select>
          <span class="check-badge" :class="itemCheck(s).ok ? 'ok' : 'bad'">
            {{ itemCheck(s).ok ? '✓ ' : '✗ ' }}{{ itemCheck(s).reason }}
          </span>
          <button class="link danger" type="button" @click="removeSelected(s.photo_id)">移除</button>
        </div>
        <p v-if="!selected.length" class="empty-state">
          尚未选择照片；完整图组需要全景、近景、标识各一张互不相同的照片。
        </p>
      </div>

      <div class="page-actions">
        <button
          class="btn primary"
          type="button"
          data-testid="submit-group"
          :disabled="submitting"
          @click="submitGroup"
        >
          {{ submitting ? '提交中…' : '提交岸线图组签收' }}
        </button>
        <button class="btn" type="button" @click="clearSelection">清空选择</button>
      </div>

      <div
        v-if="lastResult"
        class="result-box"
        :class="lastResult.accepted ? 'ok' : 'warn'"
        data-testid="group-result"
      >
        <h4>提交结果：{{ lastResult.entry?.签收结果 ?? lastResult.message }}</h4>
        <p>{{ lastResult.message }}</p>
        <dl class="result-grid">
          <div><dt>签收单号</dt><dd>{{ lastResult.entry?.登记编号 ?? '—' }}</dd></div>
          <div><dt>当前状态</dt><dd>{{ lastResult.entry?.status ?? '—' }}</dd></div>
          <div><dt>进入图组照片号</dt><dd>{{ lastResult.selected_photo_ids.join('、') || '—' }}</dd></div>
          <div><dt>重复去重照片号</dt><dd>{{ lastResult.deduped_photo_ids.join('、') || '无' }}</dd></div>
          <div><dt>未进入图组</dt><dd>{{ lastResult.excluded_photo_ids.join('、') || '无' }}</dd></div>
          <div><dt>缺失角色</dt><dd>{{ lastResult.missing_roles.join('、') || '无' }}</dd></div>
        </dl>
        <div v-if="lastResult.pending_todos.length" class="todo-inline">
          <strong>已登记设备待办：</strong>
          <span v-for="t in lastResult.pending_todos" :key="String(t.id)" class="todo-chip">
            {{ t['设备编号'] }} · 照片{{ t['关联照片号'] }} · {{ t['待办类型'] }}
          </span>
        </div>
      </div>
    </div>

    <h3 class="section-title">签收单台账</h3>
    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>签收单号</th><th>观测记录</th><th>图组 / 设备</th><th>拍摄日</th>
            <th>图组照片（角色#照片号）</th><th>状态</th><th>研判结论</th><th>办理</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in receipts"
            :key="r.id"
            :data-testid="`receipt-row-${r.id}`"
            :data-status="r.status"
          >
            <td>{{ r.登记编号 }}</td>
            <td>#{{ r.观测记录ID }}<br /><span class="muted">{{ r.观测编号 }}</span></td>
            <td>{{ r.图组编号 }}<br /><span class="muted">{{ r.提交设备 }}</span></td>
            <td>{{ r.拍摄日 }}</td>
            <td>
              <span
                v-for="m in r.照片明细"
                :key="m.photo_id"
                class="photo-chip"
                :class="roleClass(m.role)"
              >{{ m.role }}#{{ m.photo_id }}<template v-if="!m.uploaded">（未传完）</template></span>
              <span v-if="!r.照片明细.length" class="muted">—</span>
            </td>
            <td><span class="status-badge" :class="statusClass(r.status)">{{ r.status }}</span></td>
            <td class="reason-cell">
              {{ r.签收结果 }}
              <span v-if="r.未采用原因"><br />原因：{{ r.未采用原因 }}</span>
              <span v-if="r.混用图组.length"><br />混用图组：{{ r.混用图组.join('、') }}</span>
            </td>
            <td class="row-actions">
              <button
                v-if="r.status === '待确认'"
                class="link"
                type="button"
                :data-testid="`confirm-${r.id}`"
                :disabled="busyId === r.id"
                @click="confirmReceiptRow(r)"
              >确认签收</button>
              <button
                class="link"
                type="button"
                :data-testid="`register-${r.id}`"
                :disabled="busyId === r.id"
                @click="registerRow(r)"
              >登记岸线</button>
              <RouterLink class="link" :to="`/bankline?observation=${r.观测记录ID}`">岸线列表打开</RouterLink>
              <button class="link" type="button" @click="toggleDetail(r.id)">
                {{ detailId === r.id ? '收起明细' : '图组明细' }}
              </button>
            </td>
          </tr>
          <tr v-if="!receipts.length">
            <td colspan="8" class="empty-state">还没有签收单，先在上方选择三张照片提交。</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="detailReceipt" class="card" :data-testid="`receipt-detail-${detailReceipt.id}`">
      <h3 class="block-title">
        {{ detailReceipt.登记编号 }} 图组明细与未采用留档
        <span class="status-badge" :class="statusClass(detailReceipt.status)">{{ detailReceipt.status }}</span>
      </h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>照片号</th><th>角色</th><th>拍摄日</th><th>上传状态</th><th>设备</th><th>说明</th><th>是否入组</th></tr></thead>
          <tbody>
            <tr v-for="m in detailReceipt.全部照片" :key="`all-${m.photo_id}`">
              <td>{{ m.photo_id }}</td>
              <td>{{ m.role }}</td>
              <td>{{ m.shot_date }}</td>
              <td>{{ m.upload_state }}</td>
              <td>{{ m.device_id }}</td>
              <td>{{ m.description || '—' }}</td>
              <td>
                <span v-if="detailReceipt.选中照片号.includes(m.photo_id)" class="ok-text">进入本次图组</span>
                <span v-else class="muted">未入组（保留记录可回查）</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="detailReceipt.排除照片.length" class="detail-excluded">
        同角色取舍：
        <span v-for="e in detailReceipt.排除照片" :key="`ex-${e.photo_id}`" class="todo-chip">
          照片#{{ e.photo_id }}（{{ e.role }}）：{{ e.原因 }}
        </span>
      </p>
    </div>

    <div class="two-col">
      <section class="card">
        <h3 class="block-title">待核办件（缺件 / 上传失败 / 两组混用）</h3>
        <ul class="review-list" data-testid="pending-reviews">
          <li v-for="r in pendingReviews" :key="r.id" :data-testid="`review-${r.id}`">
            <strong>{{ r.登记编号 }}</strong>
            <span class="muted">｜观测 #{{ r.观测记录ID }}｜设备 {{ r.提交设备 }}</span>
            <p>{{ r.签收结果 }}<span v-if="r.未采用原因">：{{ r.未采用原因 }}</span></p>
            <div class="row-actions">
              <button v-if="r.status === '待确认'" class="link" type="button" @click="confirmReceiptRow(r)">确认签收</button>
              <button class="link" type="button" @click="registerRow(r)">办理登记岸线</button>
            </div>
          </li>
          <li v-if="!pendingReviews.length" class="empty-state">没有待核办件。</li>
        </ul>
      </section>

      <section class="card">
        <h3 class="block-title">未采用图组回查</h3>
        <ul class="review-list" data-testid="unused-groups">
          <li v-for="r in unusedGroups" :key="r.id" :data-testid="`unused-${r.id}`">
            <strong>{{ r.登记编号 }}</strong>
            <span class="muted">｜{{ r.图组编号 }}｜{{ r.status }}</span>
            <p>
              全部照片：{{ r.全部照片.map((m) => `${m.role}#${m.photo_id}`).join('、') || '—' }}
            </p>
            <p v-if="r.排除照片.length">
              取舍留档：{{ r.排除照片.map((e) => `#${e.photo_id}（${e.role}）`).join('；') }}
            </p>
            <p v-if="r.未采用原因" class="muted">{{ r.未采用原因 }}</p>
          </li>
          <li v-if="!unusedGroups.length" class="empty-state">暂无未采用图组。</li>
        </ul>
      </section>
    </div>

    <section class="card">
      <h3 class="block-title">原设备待办（没传完的照片指回设备）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>待办编号</th><th>设备编号</th><th>关联照片号</th><th>待办类型</th><th>观测编号</th><th>签收单</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="t in todos" :key="String(t.id)" :data-testid="`todo-${t.id}`">
              <td>{{ t['登记编号'] }}</td>
              <td>{{ t['设备编号'] }}</td>
              <td>{{ t['关联照片号'] }}</td>
              <td>{{ t['待办类型'] }}</td>
              <td>{{ t['观测编号'] }}</td>
              <td>{{ t['签收单编号'] }}</td>
              <td>{{ t.status }}</td>
            </tr>
            <tr v-if="!todos.length">
              <td colspan="7" class="empty-state">没有设备待办。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import { listEntries } from '@/api/backend-service'
import {
  confirmReceipt,
  listDeviceTodos,
  listPendingReviews,
  listReceipts,
  listUnusedGroups,
  registerBanklineObservation,
  submitBanklineGroup,
  GROUP_ROLES,
  type DeviceTodo,
  type ReceiptRow,
  type GroupSubmitResult,
} from '@/api/bankline-group'
import type { EntryRow } from '@/data/types'

const ROLES = GROUP_ROLES
const NOT_RECEIVED_STATES = new Set(['上传中', '未上传', '上传失败'])
const route = useRoute()

const banklines = ref<EntryRow[]>([])
const photos = ref<EntryRow[]>([])
const receipts = ref<ReceiptRow[]>([])
const pendingReviews = ref<ReceiptRow[]>([])
const unusedGroups = ref<ReceiptRow[]>([])
const todos = ref<DeviceTodo[]>([])

const observationId = ref<number | ''>('')
const shootDate = ref('')
const groupKey = ref('')
const deviceId = ref('PHONE-A')
const ackDelayed = ref(false)
const requireConfirm = ref(false)
const uploadFailed = ref(false)

interface SelectedPhoto {
  photo_id: number
  role: string
  upload_state: string
}
const selected = ref<SelectedPhoto[]>([])

const submitting = ref(false)
const busyId = ref<number | null>(null)
const errorMessage = ref('')
const notice = ref('')
const lastResult = ref<GroupSubmitResult | null>(null)
const detailId = ref<number | null>(null)

const detailReceipt = computed(
  () => receipts.value.find((r) => r.id === detailId.value) ?? null,
)

function photoById(id: number): EntryRow | undefined {
  return photos.value.find((p) => Number(p.id) === id)
}

function isSelected(id: number): boolean {
  return selected.value.some((s) => s.photo_id === id)
}

function photoGlyph(p: EntryRow): string {
  const tag = String(p['分类标签'] ?? '')
  return tag.includes('岸线') ? '岸' : '图'
}

function roleClass(role: string): string {
  if (role === '全景') return 'role-pano'
  if (role === '近景') return 'role-near'
  return 'role-marker'
}

function statusClass(status: string): string {
  if (status === '已确认') return 'st-ok'
  if (status === '待核办') return 'st-bad'
  if (status === '未采用') return 'st-unused'
  if (status === '待确认') return 'st-warn'
  return 'st-draft'
}

function onObservationChange(): void {
  const b = banklines.value.find((x) => Number(x.id) === observationId.value)
  if (b) {
    const d = String(b['记录日期'] ?? '').slice(0, 10)
    if (d) shootDate.value = d
    groupKey.value = `BPG-${b.id}-${shootDate.value || 'NA'}`
  }
}

function togglePhoto(p: EntryRow): void {
  const id = Number(p.id)
  const idx = selected.value.findIndex((s) => s.photo_id === id)
  if (idx >= 0) {
    selected.value.splice(idx, 1)
    return
  }
  const usedRoles = new Set(selected.value.map((s) => s.role))
  const role = ROLES.find((r) => !usedRoles.has(r)) ?? '标识'
  selected.value.push({ photo_id: id, role, upload_state: '已上传' })
}

function removeSelected(id: number): void {
  selected.value = selected.value.filter((s) => s.photo_id !== id)
}

function clearSelection(): void {
  selected.value = []
  lastResult.value = null
  errorMessage.value = ''
}

function itemCheck(s: SelectedPhoto): { ok: boolean; reason: string } {
  const p = photoById(s.photo_id)
  if (!p) return { ok: false, reason: '相册中无此照片记录' }
  if (!s.role) return { ok: false, reason: '未指定角色' }
  if (shootDate.value) {
    const d = String(p['拍摄时间'] ?? '').slice(0, 10)
    if (d && d !== shootDate.value) {
      return { ok: false, reason: `拍摄日 ${d} 与签收日不一致` }
    }
  }
  if (NOT_RECEIVED_STATES.has(s.upload_state)) {
    return { ok: false, reason: `上传状态为「${s.upload_state}」，完整图组不能办结` }
  }
  const sameRoleCount = selected.value.filter((x) => x.role === s.role).length
  if (sameRoleCount > 1) {
    return { ok: true, reason: '同角色多张时仅一张进入图组，其余留档回查' }
  }
  return { ok: true, reason: '可用于本轮复测' }
}

async function loadBase(): Promise<void> {
  const [banklinePage, photoPage] = await Promise.all([
    listEntries('bankline'),
    listEntries('photo'),
  ])
  banklines.value = banklinePage.items
  photos.value = photoPage.items
}

async function loadReceipts(): Promise<void> {
  receipts.value = (await listReceipts()).items
}
async function loadUnused(): Promise<void> {
  unusedGroups.value = (await listUnusedGroups()).items
}
async function loadReviews(): Promise<void> {
  pendingReviews.value = (await listPendingReviews()).items
}
async function loadTodos(): Promise<void> {
  todos.value = (await listDeviceTodos()).items
}

async function loadAll(): Promise<void> {
  errorMessage.value = ''
  try {
    await Promise.all([loadBase(), loadReceipts(), loadUnused(), loadReviews(), loadTodos()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签收台账加载失败'
  }
}

async function submitGroup(): Promise<void> {
  errorMessage.value = ''
  notice.value = ''
  if (observationId.value === '') {
    errorMessage.value = '请先选择岸线观测记录'
    return
  }
  if (!selected.value.length) {
    errorMessage.value = '请从相册多选至少一张照片'
    return
  }
  if (!groupKey.value.trim()) {
    groupKey.value = `BPG-${observationId.value}-${shootDate.value || 'NA'}`
  }
  submitting.value = true
  try {
    const result = await submitBanklineGroup({
      observation_id: Number(observationId.value),
      shoot_date: shootDate.value,
      group_key: groupKey.value.trim(),
      device_id: deviceId.value.trim() || '未登记设备',
      ack_delayed: ackDelayed.value,
      require_confirmation: requireConfirm.value,
      upload_failed: uploadFailed.value,
      selections: selected.value.map((s) => ({
        photo_id: s.photo_id,
        role: s.role,
        upload_state: s.upload_state,
      })),
    })
    lastResult.value = result
    notice.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await Promise.all([loadReceipts(), loadUnused(), loadReviews(), loadTodos()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '图组提交失败'
  } finally {
    submitting.value = false
  }
}

async function confirmReceiptRow(r: ReceiptRow): Promise<void> {
  busyId.value = r.id
  errorMessage.value = ''
  notice.value = ''
  try {
    const result = await confirmReceipt(r.id)
    notice.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await Promise.all([loadReceipts(), loadReviews()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认签收失败'
  } finally {
    busyId.value = null
  }
}

async function registerRow(r: ReceiptRow): Promise<void> {
  busyId.value = r.id
  errorMessage.value = ''
  notice.value = ''
  try {
    const result = await registerBanklineObservation(r.观测记录ID)
    notice.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await Promise.all([loadReceipts(), loadReviews()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记岸线失败'
  } finally {
    busyId.value = null
  }
}

function toggleDetail(id: number): void {
  detailId.value = detailId.value === id ? null : id
}

onMounted(async () => {
  await loadAll()
  const query = route.query.observation
  const raw = Array.isArray(query) ? query[0] : query
  if (raw) {
    const id = Number(raw)
    if (!Number.isNaN(id) && banklines.value.some((b) => Number(b.id) === id)) {
      observationId.value = id
      onObservationChange()
    }
  }
})
</script>

<style scoped>
.card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px 18px;
  margin: 14px 0;
}
.block-title {
  font-size: 15px;
  margin: 14px 0 10px;
  color: #234034;
}
.block-title:first-child { margin-top: 0; }
.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}
.field { display: flex; flex-direction: column; gap: 5px; font-size: 12px; color: var(--muted); }
.field select,
.field input {
  min-height: 40px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 7px 9px;
  font: inherit;
  color: #1f2937;
  background: #fff;
}
.form-checks { display: flex; flex-wrap: wrap; gap: 16px; margin: 12px 0 4px; }
.check-label { display: flex; align-items: center; gap: 7px; font-size: 13px; color: #344e40; cursor: pointer; }
.album-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 10px;
  margin: 8px 0 12px;
}
.photo-card {
  position: relative;
  display: flex;
  gap: 10px;
  align-items: flex-start;
  text-align: left;
  background: #fbfdfb;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px;
  cursor: pointer;
  font: inherit;
  min-height: 86px;
}
.photo-card.selected { border-color: #175849; box-shadow: 0 0 0 2px rgb(23 88 73 / 18%); background: #eef5ef; }
.photo-thumb {
  flex: 0 0 46px;
  width: 46px;
  height: 46px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  background: linear-gradient(135deg, #708c70, #175849);
  color: #fff;
  font-weight: 700;
  font-size: 18px;
}
.photo-meta { display: flex; flex-direction: column; gap: 3px; font-size: 12px; line-height: 1.45; min-width: 0; }
.photo-meta strong { font-size: 13px; color: #192e27; }
.muted { color: var(--muted); }
.pick-flag {
  position: absolute;
  top: 6px;
  right: 8px;
  background: #175849;
  color: #fff;
  font-size: 11px;
  border-radius: 10px;
  padding: 1px 8px;
}
.selected-list { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
.selected-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  background: #f6f9f6;
  border: 1px dashed #b9cbbc;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
}
.sel-id { font-weight: 700; min-width: 76px; }
.selected-row select { min-height: 34px; border: 1px solid #9eafa4; border-radius: 6px; padding: 4px 6px; font: inherit; }
.check-badge { font-size: 12px; border-radius: 12px; padding: 3px 10px; }
.check-badge.ok { background: #e3f3e8; color: #166534; }
.check-badge.bad { background: #fde8e6; color: #b42318; }
.link.danger { color: #b42318; }
.result-box { border-radius: 10px; padding: 12px 16px; margin-top: 14px; border: 1px solid; }
.result-box.ok { background: #eef7f0; border-color: #b7dcc2; }
.result-box.warn { background: #fff7e8; border-color: #ecd3a3; }
.result-box h4 { margin: 0 0 6px; font-size: 15px; }
.result-box p { margin: 4px 0; font-size: 13px; }
.result-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px 16px; margin: 8px 0; }
.result-grid dt { font-size: 12px; color: var(--muted); }
.result-grid dd { margin: 2px 0 0; font-size: 13px; font-weight: 600; }
.todo-inline { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; margin-top: 6px; }
.todo-chip {
  display: inline-block;
  background: #fff;
  border: 1px solid #d9c28a;
  color: #8a5a12;
  border-radius: 12px;
  padding: 2px 10px;
  font-size: 12px;
}
.section-title { margin: 22px 0 10px; font-size: 18px; }
.photo-chip {
  display: inline-block;
  border-radius: 6px;
  padding: 2px 8px;
  margin:  2px 4px 2px 0;
  font-size: 12px;
  white-space: nowrap;
}
.role-pano { background: #e8f0fe; color: #1d4ed8; }
.role-near { background: #e6f4ea; color: #166534; }
.role-marker { background: #fef0e2; color: #b45309; }
.status-badge { display: inline-block; border-radius: 12px; padding: 3px 10px; font-size: 12px; font-weight: 700; white-space: nowrap; }
.st-ok { background: #dcf3e3; color: #166534; }
.st-bad { background: #fde2de; color: #b42318; }
.st-warn { background: #fdf0d5; color: #92600a; }
.st-unused { background: #e9edf2; color: #475569; }
.st-draft { background: #eef0f2; color: #64748b; }
.reason-cell { font-size: 12px; min-width: 180px; }
.notice-text { background: #eef7f0; border: 1px solid #b7dcc2; color: #166534; padding: 8px 12px; border-radius: 8px; font-size: 13px; }
.warn-value { color: #b45309; }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.review-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.review-list li { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; font-size: 13px; background: #fbfdfb; }
.review-list p { margin: 5px 0; line-height: 1.5; }
.ok-text { color: #166534; font-weight: 700; }
.detail-excluded { font-size: 13px; line-height: 2; }
@media (max-width: 900px) {
  .two-col { grid-template-columns: 1fr; }
}
</style>
