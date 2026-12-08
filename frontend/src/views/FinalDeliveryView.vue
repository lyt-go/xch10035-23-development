<template>
  <section class="page fd-page" data-testid="final-delivery-page">
    <header class="page-head">
      <div>
        <h2>终测交割回执</h2>
        <p class="page-desc">
          生长监测凭终测交割回执接办古树死亡前的最终评估：查清未归测量、区别死前实测与事后误挂、
          确认实际采用的观测编号与当班巡护任务去留；死亡回执与终测回执持久化，刷新或重开浏览器后原样恢复。
        </p>
      </div>
      <div class="page-actions fd-head-actions">
        <label class="fd-operator">
          <span>办理经办人</span>
          <input v-model="operator" data-testid="operator-input" placeholder="如：孟监测" />
        </label>
        <button class="btn primary" data-testid="fd-refresh" type="button" :disabled="loading" @click="refreshAll">
          {{ loading ? '正在恢复…' : '刷新并恢复回执' }}
        </button>
      </div>
    </header>

    <p v-if="notice" class="fd-notice" :class="notice.type" role="status" data-testid="fd-notice">
      {{ notice.text }}
    </p>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">交割案卷</span>
        <strong class="stat-value">{{ todos?.total ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">未归测量</span>
        <strong class="stat-value fd-warn">{{ todos?.unreturned.length ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">误挂待处置</span>
        <strong class="stat-value fd-danger">{{ pendingMisattachTotal }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已办结</span>
        <strong class="stat-value fd-ok">{{ closedCount }}</strong>
      </article>
    </div>

    <div class="fd-layout">
      <!-- 左：生长监测待办列表 -->
      <aside class="fd-todo-panel" data-testid="fd-todo-list">
        <h3>生长监测待办</h3>
        <p class="fd-panel-hint">按紧急程度排序，点击案卷核对死亡详情与终测接续。</p>
        <div v-if="loading && !todos" class="fd-empty">正在读取待办…</div>
        <div v-else-if="!todos?.items.length" class="fd-empty">暂无终测交割待办</div>
        <button
          v-for="item in todos?.items ?? []"
          :key="item.tree_code"
          type="button"
          class="fd-todo-card"
          :class="{ active: item.tree_code === selectedCode }"
          :data-testid="`fd-todo-${item.tree_code}`"
          @click="selectCase(item.tree_code)"
        >
          <div class="fd-todo-top">
            <strong>{{ item.tree_code }}{{ item.tree?.['别名'] ? `（${item.tree['别名']}）` : '' }}</strong>
            <span class="fd-stage-badge" :data-stage="item.stage" :data-testid="`fd-stage-${item.tree_code}`">
              {{ item.stage }}
            </span>
          </div>
          <div class="fd-todo-meta">
            <span v-if="item.death_receipt">死亡 {{ item.death_receipt.death_time.slice(5, 16) }}</span>
            <span v-if="item.counts.unreturned" class="fd-tag fd-tag-warn">未归 {{ item.counts.unreturned }}</span>
            <span v-if="item.counts.pending_misattach" class="fd-tag fd-tag-danger">误挂 {{ item.counts.pending_misattach }}</span>
            <span v-if="item.delivery_receipt" class="fd-tag fd-tag-ok">回执 {{ item.delivery_receipt.receipt_no.slice(-2) }}</span>
          </div>
          <div class="fd-todo-hint">{{ item.stage_hint }}</div>
        </button>
      </aside>

      <!-- 右：选中案卷详情 -->
      <section class="fd-case" data-testid="fd-case-detail">
        <div v-if="!caseData" class="fd-empty fd-case-empty">请从左侧选择一棵古树的终测交割案卷。</div>

        <template v-else>
          <div class="fd-case-head">
            <div>
              <h3 data-testid="fd-case-title">
                {{ caseData.tree_code }}
                <span v-if="caseData.tree?.['别名']" class="fd-alias">（{{ caseData.tree['别名'] }}）</span>
                <span v-if="caseData.tree?.['树种名称']" class="fd-species">{{ caseData.tree['树种名称'] }}</span>
              </h3>
              <p class="fd-case-stage-line">
                当前阶段：<strong :data-stage="caseData.stage">{{ caseData.stage }}</strong>
                <span class="fd-muted">— {{ caseData.stage_hint }}</span>
              </p>
            </div>
            <button class="btn" type="button" data-testid="fd-reload-case" :disabled="loading" @click="refreshCase">
              重新读取本案卷
            </button>
          </div>

          <!-- 死亡登记回执 -->
          <article class="fd-card fd-death-card" data-testid="death-receipt-card">
            <header class="fd-card-head">
              <h4>死亡登记回执</h4>
              <span v-if="caseData.death_receipt" class="fd-receipt-no">{{ caseData.death_receipt.receipt_no }}</span>
              <span v-else class="fd-tag fd-tag-muted">尚未登记死亡</span>
            </header>
            <template v-if="caseData.death_receipt">
              <dl class="fd-dl">
                <div><dt>死亡时间</dt><dd>{{ caseData.death_receipt.death_time }}</dd></div>
                <div><dt>报告人 / 当班巡护</dt><dd>{{ caseData.death_receipt.reporter }}</dd></div>
                <div><dt>报告来源</dt><dd>{{ caseData.death_receipt.source }}</dd></div>
                <div><dt>回执状态</dt><dd><span class="fd-tag fd-tag-danger">生效·唯一死亡登记</span></dd></div>
                <div v-if="caseData.death_receipt.remark" class="fd-dl-full"><dt>备注</dt><dd>{{ caseData.death_receipt.remark }}</dd></div>
              </dl>
              <p class="fd-recovery" data-testid="death-recovery-note">
                ✅ 死亡登记回执已写入持久化台账，浏览器中断或重新打开古树登记死亡详情时按古树编号原样恢复；
                重复/交错上报只合并到这一张回执。
              </p>
            </template>
            <p v-else class="fd-muted">该树还没有生效死亡登记，请先在「古树登记」模块执行「登记死亡」。</p>
          </article>

          <!-- 终测交割回执 -->
          <article class="fd-card fd-final-card" data-testid="final-receipt-card">
            <header class="fd-card-head">
              <h4>终测交割回执</h4>
              <span v-if="caseData.delivery_receipt" class="fd-receipt-no">{{ caseData.delivery_receipt.receipt_no }}</span>
              <span v-else class="fd-tag fd-tag-warn">待经办开具</span>
            </header>

            <template v-if="caseData.delivery_receipt">
              <dl class="fd-dl">
                <div>
                  <dt>实际采用死前观测</dt>
                  <dd data-testid="adopted-obs">
                    <template v-if="caseData.delivery_receipt.adopted_obs_no">
                      <strong>{{ caseData.delivery_receipt.adopted_obs_no }}</strong>
                      （{{ caseData.delivery_receipt.adopted_value }}，实测 {{ caseData.delivery_receipt.adopted_measure_at }}，
                      监测人 {{ caseData.delivery_receipt.adopted_measurer }}）
                    </template>
                    <span v-else>无采用编号 → 转接班历史补查</span>
                  </dd>
                </div>
                <div>
                  <dt>原班任务决定</dt>
                  <dd>
                    <span class="fd-decision" :class="caseData.delivery_receipt.keep_shift ? 'keep' : 'handover'"
                      data-testid="shift-decision">
                      {{ caseData.delivery_receipt.decision }}
                    </span>
                    <span v-if="caseData.delivery_receipt.successor" class="fd-muted">接班：{{ caseData.delivery_receipt.successor }}</span>
                  </dd>
                </div>
                <div><dt>监测经办人</dt><dd>{{ caseData.delivery_receipt.handler }}</dd></div>
                <div><dt>开具时间</dt><dd>{{ caseData.delivery_receipt.issued_at }}</dd></div>
                <div class="fd-dl-full"><dt>终测结论</dt><dd class="fd-conclusion" data-testid="final-conclusion">{{ caseData.delivery_receipt.conclusion }}</dd></div>
                <div class="fd-dl-full">
                  <dt>生长口径</dt>
                  <dd><span class="fd-tag fd-tag-danger" data-testid="growth-verdict">{{ caseData.delivery_receipt.growth_verdict }}</span></dd>
                </div>
              </dl>
              <p class="fd-recovery" data-testid="recovery-note">
                ✅ 终测交割回执已持久化：重新打开生长监测待办与本死亡详情，仍显示同一回执编号与同一采用观测；
                10:03 一类事后误挂不会进入本结论。
              </p>
            </template>

            <!-- 开具表单 -->
            <form v-else class="fd-issue-form" id="issue-form" data-testid="issue-receipt-form" @submit.prevent="submitIssue">
              <p class="fd-form-tip">
                选择死亡前实际验收的观测编号作为终测采用依据；晚于死亡时刻或被标记误挂的观测不可选。
              </p>
              <fieldset class="fd-candidate-list">
                <legend>① 实际采用的死前观测编号</legend>
                <label
                  v-for="obs in adoptableObservations"
                  :key="obs.obs_id"
                  class="fd-candidate"
                  :class="{ selected: issueForm.adoptedId === obs.obs_id, disabled: !obs.admissible }"
                >
                  <input
                    type="radio"
                    name="adopted"
                    :value="obs.obs_id"
                    :data-testid="`candidate-${obs.obs_id}`"
                    v-model="issueForm.adoptedId"
                    @change="onCandidatePick(obs)"
                  />
                  <span class="fd-candidate-body">
                    <strong>{{ obs.obs_no }}</strong>
                    <span>{{ obs.value_text }} · 实测 {{ obs.measure_at }} · {{ obs.measurer }}</span>
                    <span class="fd-tags-inline">
                      <span class="fd-tag" :class="kindTagClass(obs.obs_kind)">{{ obs.obs_kind }}</span>
                      <span class="fd-tag fd-tag-muted">{{ obs.report_state }} / {{ obs.delivery_state }}</span>
                    </span>
                    <span v-if="!obs.admissible" class="fd-block-reason">{{ obs.adopt_blocked_reason }}</span>
                  </span>
                  <button
                    type="button"
                    class="btn link-like"
                    :data-testid="`btn-adopt-${obs.obs_id}`"
                    @click.prevent="quickAdopt(obs)"
                  >采用此条</button>
                </label>
                <label class="fd-candidate" :class="{ selected: issueForm.adoptedId === null }">
                  <input
                    type="radio"
                    name="adopted"
                    :value="null"
                    data-testid="candidate-none"
                    v-model="issueForm.adoptedId"
                    @change="onNoCandidate"
                  />
                  <span class="fd-candidate-body">
                    <strong>不采用任何观测</strong>
                    <span>未归测量无法核验或仅有事后误挂时，由接班人员另作历史补查</span>
                  </span>
                </label>
              </fieldset>

              <fieldset class="fd-decision-list">
                <legend>② 当班巡护任务去留</legend>
                <label class="fd-radio-line">
                  <input type="radio" name="decision" value="保留当班继续交付" data-testid="decision-keep" v-model="issueForm.decision" />
                  <span><strong>保留当班巡护任务继续交付</strong>（原班完成 09:54 实测回报与交割后闭合，巡护员可转派邻树）</span>
                </label>
                <label class="fd-radio-line">
                  <input type="radio" name="decision" value="转接班历史补查" data-testid="decision-handover" v-model="issueForm.decision" />
                  <span><strong>转接班人员另作历史补查</strong>（原班释放，接班人员建立补查任务）</span>
                </label>
                <label v-if="issueForm.decision === '转接班历史补查'" class="fd-field">
                  <span>接班人员</span>
                  <input v-model="issueForm.successor" data-testid="successor-input" placeholder="如：高接班" />
                </label>
              </fieldset>

              <label class="fd-field">
                <span>终测结论（留空由系统按采用结果生成）</span>
                <textarea v-model="issueForm.conclusion" rows="3" data-testid="conclusion-input"
                  placeholder="例如：采用 GROW-T6-0954 的 72 厘米（09:54 实测，早于 10:00 死亡）作为死前最终评估；不恢复生长正常。"></textarea>
              </label>

              <div class="fd-form-actions">
                <button class="btn primary" type="submit" data-testid="btn-issue" :disabled="issuing">
                  {{ issuing ? '正在开具回执…' : '开具终测交割回执' }}
                </button>
              </div>
            </form>
          </article>

          <!-- 观测清单 -->
          <article class="fd-card">
            <header class="fd-card-head">
              <h4>观测清单（死前实测 / 事后误挂可区别）</h4>
              <span class="fd-muted">共 {{ caseData.observations.length }} 条</span>
            </header>
            <div class="table-scroll">
              <table class="data-table fd-obs-table">
                <thead>
                  <tr>
                    <th>观测编号</th><th>测量值</th><th>实测时间</th><th>报送</th><th>性质</th><th>交割状态</th><th>监测人</th><th>办理</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="obs in caseData.observations" :key="obs.obs_id" :data-testid="`obs-row-${obs.obs_id}`"
                    :class="{ 'fd-row-misattach': obs.obs_kind === '事后误挂' }">
                    <td>{{ obs.obs_no }}</td>
                    <td><strong>{{ obs.value_text || '—' }}</strong></td>
                    <td>{{ obs.measure_at || '—' }}</td>
                    <td>{{ obs.report_state }}</td>
                    <td><span class="fd-tag" :class="kindTagClass(obs.obs_kind)">{{ obs.obs_kind }}</span></td>
                    <td>
                      <span class="fd-tag" :class="deliveryTagClass(obs.delivery_state)">{{ obs.delivery_state }}</span>
                      <span v-if="obs['处置结论']" class="fd-dispose-note">（{{ obs['处置结论'] }}）</span>
                    </td>
                    <td>{{ obs.measurer || '—' }}</td>
                    <td class="row-actions">
                      <button v-if="obs.report_state === '未回报'" class="link" type="button"
                        :data-testid="`btn-report-${obs.obs_id}`" :disabled="busyId === obs.obs_id"
                        @click="reportObs(obs)">补报回报</button>
                      <button v-if="!caseData.delivery_receipt && obs.admissible" class="link" type="button"
                        :data-testid="`btn-adopt-row-${obs.obs_id}`" @click="quickAdopt(obs)">选为终测</button>
                      <button v-if="obs.delivery_state !== '已采用' && !obs.disposed" class="link fd-link-danger" type="button"
                        :data-testid="`btn-dispose-${obs.obs_id}`" @click="openDispose(obs)">处置</button>
                      <span v-if="obs.disposed" class="fd-muted">已处置</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </article>

          <!-- 班次与邻树派班 -->
          <article class="fd-card">
            <header class="fd-card-head">
              <h4>当班巡护任务与邻树派班</h4>
            </header>
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr><th>任务/申请编号</th><th>类型</th><th>古树</th><th>班次</th><th>巡护人/接班</th><th>状态</th><th>办理</th></tr>
                </thead>
                <tbody>
                  <tr v-for="task in caseData.shift_tasks" :key="task.task_no" :data-testid="`task-row-${task.task_no}`">
                    <td>{{ task.task_no }}</td>
                    <td>{{ task.task_kind }}</td>
                    <td>{{ task.tree_code }}</td>
                    <td>{{ task.shift_date }} {{ task.shift_name }}</td>
                    <td>{{ task.ranger || task.successor || '—' }}<span v-if="task.successor && task.ranger !== task.successor"> / 接班 {{ task.successor }}</span></td>
                    <td><span class="fd-tag" :class="taskStateClass(task.state)">{{ task.state }}</span></td>
                    <td class="fd-muted">
                      <span v-if="task.related_death_no">死亡回执 {{ task.related_death_no }}</span>
                      <span v-if="task.related_final_no"><br />终测回执 {{ task.related_final_no }}</span>
                    </td>
                  </tr>
                  <tr v-for="app in caseData.patrol_applications" :key="app.app_no" :data-testid="`app-row-${app.app_no}`">
                    <td>{{ app.app_no }}</td>
                    <td>邻树巡护申请</td>
                    <td>{{ app.tree_code }}<span v-if="app.tree_name">（{{ app.tree_name }}）</span></td>
                    <td>{{ app.shift_date }} {{ app.shift_name }}</td>
                    <td>{{ app.requested_ranger }}<span v-if="app.assigned_ranger"> → {{ app.assigned_ranger }}</span></td>
                    <td><span class="fd-tag" :class="app.state === '已派班' ? 'fd-tag-ok' : 'fd-tag-warn'">{{ app.state }}</span></td>
                    <td>
                      <button v-if="app.state === '待派班'" class="link" type="button"
                        :data-testid="`btn-assign-${app.app_no}`" :disabled="busyApp === app.app_no"
                        @click="assignApp(app)">批准派班</button>
                      <span v-else class="fd-muted">已派班</span>
                    </td>
                  </tr>
                  <tr v-for="app in caseData.neighbor_applications" :key="`neighbor-${app.app_no}`"
                    :data-testid="`neighbor-app-${app.app_no}`">
                    <td>{{ app.app_no }}</td>
                    <td>同班次邻树申请</td>
                    <td>{{ app.tree_code }}<span v-if="app.tree_name">（{{ app.tree_name }}）</span></td>
                    <td>{{ app.shift_date }} {{ app.shift_name }}</td>
                    <td>{{ app.requested_ranger }}</td>
                    <td><span class="fd-tag fd-tag-warn">{{ app.state }}</span></td>
                    <td>
                      <button v-if="app.state === '待派班'" class="link" type="button"
                        :data-testid="`btn-assign-neighbor-${app.app_no}`" :disabled="busyApp === app.app_no"
                        @click="assignApp(app)">批准派班</button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-if="caseData.death_receipt" class="fd-conflict-hint">
              区站要求关闭当天观察任务并把{{ caseData.death_receipt.reporter }}派往其他地点：
              终测回执选择「保留当班继续交付」并闭合任务后派班才不冲突；若仅有误挂等不可采信观测，则走「转接班历史补查」释放原班。
            </p>
          </article>

          <!-- 事件时间线 -->
          <article class="fd-card">
            <header class="fd-card-head"><h4>办理时间线</h4><span class="fd-muted">{{ caseData.events.length }} 条留痕</span></header>
            <ol class="fd-timeline" data-testid="case-timeline">
              <li v-for="event in [...caseData.events].reverse()" :key="event.id ?? `${event.at}-${event.action}`">
                <span class="fd-tl-dot"></span>
                <div class="fd-tl-body">
                  <div class="fd-tl-head">
                    <strong>{{ event.action }}</strong>
                    <time>{{ event.at }}</time>
                  </div>
                  <p>{{ event.detail }}</p>
                  <span class="fd-tl-actor">经办人：{{ event.actor }}</span>
                  <span v-if="event.receipt_no" class="fd-tl-receipt">回执：{{ event.receipt_no }}</span>
                </div>
              </li>
            </ol>
          </article>
        </template>
      </section>
    </div>

    <!-- 处置观测弹窗 -->
    <div v-if="disposeTarget" class="modal-backdrop" data-testid="dispose-modal" @click.self="closeDispose">
      <form class="modal fd-dispose-modal" @submit.prevent="submitDispose">
        <h3>处置未采用观测：{{ disposeTarget.obs_no }}</h3>
        <p class="fd-muted">
          {{ disposeTarget.value_text }} · 实测 {{ disposeTarget.measure_at }} · 当前状态 {{ disposeTarget.delivery_state }}
        </p>
        <label class="create-field">
          <span>处置方式</span>
          <select v-model="disposeForm.disposition" data-testid="dispose-option">
            <option v-for="option in dispositionOptions" :key="option" :value="option">{{ option }}</option>
          </select>
        </label>
        <label class="create-field">
          <span>处置原因</span>
          <textarea v-model="disposeForm.reason" rows="3" data-testid="dispose-reason"
            :placeholder="disposeTarget.obs_kind === '事后误挂' ? '如：晚于死亡确认时刻，疑似邻树数据串挂' : '未被本次终测采用'"></textarea>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeDispose">取消</button>
          <button class="btn primary" type="submit" data-testid="btn-confirm-dispose" :disabled="disposing">
            {{ disposing ? '提交中…' : '确认处置' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  assignPatrolApplication,
  disposeObservation,
  issueFinalReceipt,
  loadDeliveryCase,
  loadDeliveryTodos,
  reportDeliveryObservation,
} from '@/api/final-delivery'
import type {
  DeliveryCase,
  DeliveryObservation,
  DeliveryTodos,
  PatrolApplication,
} from '@/data/types'

const route = useRoute()
const router = useRouter()

const todos = ref<DeliveryTodos | null>(null)
const caseData = ref<DeliveryCase | null>(null)
const selectedCode = ref('')
const operator = ref('孟监测')
const loading = ref(false)
const issuing = ref(false)
const disposing = ref(false)
const busyId = ref<number | null>(null)
const busyApp = ref<string | null>(null)
const notice = ref<{ type: 'ok' | 'error'; text: string } | null>(null)

const issueForm = reactive<{ adoptedId: number | null; decision: string; successor: string; conclusion: string }>({
  adoptedId: null,
  decision: '保留当班继续交付',
  successor: '',
  conclusion: '',
})

const disposeTarget = ref<DeliveryObservation | null>(null)
const disposeForm = reactive({ disposition: '驳回误挂', reason: '' })
const dispositionOptions = ['驳回误挂', '作废', '隔离待核', '标记未采用']

const pendingMisattachTotal = computed(
  () => (todos.value?.misattached ?? []).filter((o) => o.delivery_state === '误挂待处置').length,
)
const closedCount = computed(() => todos.value?.items.filter((c) => c.stage === '已办结').length ?? 0)
const adoptableObservations = computed<DeliveryObservation[]>(
  () => caseData.value?.observations ?? [],
)

function showNotice(type: 'ok' | 'error', text: string) {
  notice.value = { type, text }
}

async function refreshAll() {
  loading.value = true
  // 注意：不在此处清空 notice——各办理动作会先写入成功/失败回执提示，
  // 随后调用 refreshAll 刷新数据；若在这里清空，动作反馈会被立刻抹掉。
  try {
    todos.value = await loadDeliveryTodos()
    if (!selectedCode.value) {
      const queryTree = typeof route.query.tree === 'string' ? route.query.tree : ''
      const initial =
        todos.value.items.find((c) => c.tree_code === queryTree) ??
        todos.value.items.find((c) => c.query_code === queryTree) ??
        todos.value.items[0]
      if (initial) selectedCode.value = initial.tree_code
    }
    await refreshCase()
  } catch (error) {
    showNotice('error', error instanceof Error ? error.message : '终测待办读取失败')
  } finally {
    loading.value = false
  }
}

async function refreshCase() {
  if (!selectedCode.value) return
  try {
    caseData.value = await loadDeliveryCase(selectedCode.value)
  } catch (error) {
    showNotice('error', error instanceof Error ? error.message : '案卷读取失败')
  }
}

async function selectCase(code: string) {
  selectedCode.value = code
  issueForm.adoptedId = null
  issueForm.decision = '保留当班继续交付'
  issueForm.successor = ''
  issueForm.conclusion = ''
  await router.replace({ path: '/final-delivery', query: { tree: code } })
  await refreshCase()
}

function onCandidatePick(obs: DeliveryObservation) {
  issueForm.adoptedId = obs.obs_id
  issueForm.decision = '保留当班继续交付'
}

function onNoCandidate() {
  issueForm.adoptedId = null
  issueForm.decision = '转接班历史补查'
}

function quickAdopt(obs: DeliveryObservation) {
  if (!obs.admissible) {
    showNotice('error', obs.adopt_blocked_reason || '该观测不可采用')
    return
  }
  onCandidatePick(obs)
  document.getElementById('issue-form')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
}

async function reportObs(obs: DeliveryObservation) {
  busyId.value = obs.obs_id
  notice.value = null
  try {
    const result = await reportDeliveryObservation(obs.obs_id, operator.value || '当班巡护员')
    if (!result.ok) throw new Error(result.message)
    showNotice('ok', result.message)
    await refreshAll()
  } catch (error) {
    showNotice('error', error instanceof Error ? error.message : '补报失败')
  } finally {
    busyId.value = null
  }
}

function openDispose(obs: DeliveryObservation) {
  disposeTarget.value = obs
  disposeForm.reason = ''
  disposeForm.disposition = obs.obs_kind === '事后误挂' ? '驳回误挂' : '标记未采用'
}

function closeDispose() {
  disposeTarget.value = null
}

async function submitDispose() {
  if (!disposeTarget.value) return
  disposing.value = true
  notice.value = null
  try {
    const result = await disposeObservation(
      disposeTarget.value.obs_id,
      disposeForm.disposition,
      disposeForm.reason,
      operator.value || '录入人员',
    )
    if (!result.ok) throw new Error(result.message)
    disposeTarget.value = null
    showNotice('ok', result.message)
    await refreshAll()
  } catch (error) {
    showNotice('error', error instanceof Error ? error.message : '处置失败')
  } finally {
    disposing.value = false
  }
}

async function submitIssue() {
  if (!caseData.value?.death_receipt) {
    showNotice('error', '该树尚未登记死亡，不能开具终测交割回执')
    return
  }
  if (issueForm.decision === '保留当班继续交付' && issueForm.adoptedId === null) {
    showNotice('error', '保留当班继续交付必须选择一条死亡前有效观测；无有效观测请选择转接班历史补查')
    return
  }
  issuing.value = true
  notice.value = null
  try {
    const result = await issueFinalReceipt({
      tree_code: caseData.value.tree_code,
      adopted_observation_id: issueForm.adoptedId,
      decision: issueForm.decision,
      handler: operator.value || '生长监测经办人',
      conclusion: issueForm.conclusion || undefined,
      successor: issueForm.successor || undefined,
    })
    if (!result.ok) throw new Error(result.message)
    showNotice('ok', result.message)
    issueForm.conclusion = ''
    await refreshAll()
  } catch (error) {
    showNotice('error', error instanceof Error ? error.message : '终测回执开具失败')
  } finally {
    issuing.value = false
  }
}

async function assignApp(app: PatrolApplication) {
  busyApp.value = app.app_no
  notice.value = null
  try {
    const result = await assignPatrolApplication(app.app_no, operator.value || '区站调度')
    if (!result.ok) throw new Error(result.message)
    showNotice('ok', result.message)
    await refreshAll()
  } catch (error) {
    showNotice('error', error instanceof Error ? error.message : '派班失败')
  } finally {
    busyApp.value = null
  }
}

function kindTagClass(kind: string): string {
  if (kind === '死前实测') return 'fd-tag-ok'
  if (kind === '事后误挂') return 'fd-tag-danger'
  return 'fd-tag-muted'
}

function deliveryTagClass(state: string): string {
  if (state === '已采用') return 'fd-tag-ok'
  if (state === '误挂待处置') return 'fd-tag-danger'
  if (state === '已驳回' || state === '已作废') return 'fd-tag-muted'
  if (state === '可采用') return 'fd-tag-info'
  return 'fd-tag-warn'
}

function taskStateClass(state: string): string {
  if (state === '已交付关闭' || state === '已派班') return 'fd-tag-ok'
  if (state === '已交接' || state === '待历史补查') return 'fd-tag-warn'
  if (state === '中断待交割') return 'fd-tag-danger'
  return 'fd-tag-muted'
}

onMounted(refreshAll)
</script>

<style scoped>
.fd-head-actions {
  align-items: flex-end;
  gap: 10px;
}
.fd-operator {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.fd-operator input {
  width: 150px;
  padding: 8px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  font: inherit;
}
.fd-notice {
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 13px;
  margin: 8px 0 14px;
  border: 1px solid;
}
.fd-notice.ok {
  background: #eaf6ec;
  border-color: #9cc7a3;
  color: #1d5c2b;
}
.fd-notice.error {
  background: #fdeceb;
  border-color: #f0b4ae;
  color: #a02014;
}
.fd-warn { color: #b06a00; }
.fd-danger { color: #b42318; }
.fd-ok { color: #1d7a37; }

.fd-layout {
  display: grid;
  grid-template-columns: 340px minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}
.fd-todo-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px;
  position: sticky;
  top: 16px;
  max-height: calc(100dvh - 40px);
  overflow-y: auto;
}
.fd-todo-panel h3 { margin: 0 0 4px; font-size: 17px; }
.fd-panel-hint { margin: 0 0 12px; font-size: 12px; color: var(--muted); }
.fd-todo-card {
  display: block;
  width: 100%;
  text-align: left;
  border: 1px solid var(--border);
  background: #fbfcfb;
  border-radius: 10px;
  padding: 12px;
  margin-bottom: 10px;
  cursor: pointer;
  font: inherit;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.fd-todo-card:hover { border-color: #708c70; }
.fd-todo-card.active {
  border-color: #175849;
  box-shadow: 0 0 0 2px rgb(23 88 73 / 18%);
  background: #f3f8f4;
}
.fd-todo-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 14px;
}
.fd-todo-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  margin: 8px 0 4px;
  font-size: 12px;
  color: var(--muted);
}
.fd-todo-hint { font-size: 12px; color: #466055; line-height: 1.5; }
.fd-empty { color: var(--muted); font-size: 13px; padding: 18px 8px; text-align: center; }
.fd-case-empty {
  background: #fff;
  border: 1px dashed var(--border);
  border-radius: 12px;
  min-height: 240px;
  display: grid;
  place-items: center;
}
.fd-case { min-width: 0; display: flex; flex-direction: column; gap: 16px; }
.fd-case-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}
.fd-case-head h3 { margin: 0; font-size: 22px; }
.fd-alias { color: var(--muted); font-size: 16px; font-weight: 400; }
.fd-species {
  margin-left: 8px;
  font-size: 13px;
  font-weight: 500;
  background: #e6ede7;
  color: #344e40;
  border-radius: 6px;
  padding: 2px 8px;
  vertical-align: middle;
}
.fd-case-stage-line { margin: 6px 0 0; font-size: 13px; }
.fd-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px 18px;
}
.fd-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.fd-card-head h4 { margin: 0; font-size: 16px; }
.fd-receipt-no {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  background: #173c32;
  color: #dce9cc;
  border-radius: 6px;
  padding: 3px 8px;
}
.fd-dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 18px;
  margin: 0;
}
.fd-dl > div { min-width: 0; }
.fd-dl-full { grid-column: 1 / -1; }
.fd-dl dt { font-size: 12px; color: var(--muted); margin-bottom: 2px; }
.fd-dl dd { margin: 0; font-size: 13px; line-height: 1.6; word-break: break-word; }
.fd-conclusion {
  background: #f6f8f4;
  border-left: 3px solid #708c70;
  padding: 8px 12px;
  border-radius: 0 8px 8px 0;
}
.fd-recovery {
  margin: 12px 0 0;
  font-size: 12px;
  color: #1d5c2b;
  background: #eaf6ec;
  border-radius: 8px;
  padding: 8px 12px;
  line-height: 1.6;
}
.fd-tag {
  display: inline-block;
  font-size: 12px;
  line-height: 1.5;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid transparent;
  white-space: nowrap;
}
.fd-tag-ok { background: #e7f4e9; color: #1d7a37; border-color: #b7dcc0; }
.fd-tag-warn { background: #fdf3e2; color: #9a5b00; border-color: #ecd0a0; }
.fd-tag-danger { background: #fdeceb; color: #a02014; border-color: #f0b4ae; }
.fd-tag-info { background: #e8f0fe; color: #1a56c4; border-color: #b9cff7; }
.fd-tag-muted { background: #f1f3f2; color: #5b6b63; border-color: #d8ded9; }
.fd-stage-badge {
  font-size: 12px;
  padding: 2px 10px;
  border-radius: 999px;
  background: #eef2ef;
  color: #466055;
  white-space: nowrap;
}
.fd-stage-badge[data-stage='待回报'] { background: #fdf3e2; color: #9a5b00; }
.fd-stage-badge[data-stage='待终测交割'] { background: #e8f0fe; color: #1a56c4; }
.fd-stage-badge[data-stage='待处置误挂'] { background: #fdeceb; color: #a02014; }
.fd-stage-badge[data-stage='已办结'] { background: #e7f4e9; color: #1d7a37; }
.fd-decision {
  display: inline-block;
  font-weight: 700;
  border-radius: 8px;
  padding: 4px 12px;
  font-size: 13px;
}
.fd-decision.keep { background: #e7f4e9; color: #1d7a37; border: 1px solid #b7dcc0; }
.fd-decision.handover { background: #fdf3e2; color: #9a5b00; border: 1px solid #ecd0a0; }
.fd-muted { color: var(--muted); font-size: 12px; }
.fd-form-tip { font-size: 12px; color: var(--muted); margin: 0 0 10px; line-height: 1.6; }
.fd-issue-form fieldset {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  margin: 0 0 14px;
}
.fd-issue-form legend { font-size: 13px; font-weight: 700; color: #344e40; padding: 0 6px; }
.fd-candidate {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 8px;
  cursor: pointer;
}
.fd-candidate.selected { border-color: #175849; background: #f3f8f4; }
.fd-candidate.disabled { opacity: 0.72; }
.fd-candidate input { margin-top: 4px; }
.fd-candidate-body { flex: 1; display: flex; flex-direction: column; gap: 3px; font-size: 13px; min-width: 0; }
.fd-tags-inline { display: flex; flex-wrap: wrap; gap: 6px; }
.fd-block-reason { color: #a02014; font-size: 12px; }
.link-like {
  border: 1px solid var(--border);
  background: #fff;
  border-radius: 6px;
  padding: 4px 10px;
  min-height: auto;
  font-size: 12px;
  color: var(--brand);
  cursor: pointer;
  white-space: nowrap;
}
.fd-radio-line { display: flex; gap: 8px; align-items: flex-start; font-size: 13px; margin-bottom: 8px; line-height: 1.6; }
.fd-radio-line input { margin-top: 4px; }
.fd-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); margin-bottom: 12px; }
.fd-field input, .fd-field textarea, .fd-dispose-modal select, .fd-dispose-modal textarea {
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  width: 100%;
}
.fd-form-actions { display: flex; justify-content: flex-end; }
.fd-obs-table tr.fd-row-misattach { background: #fdf6f5; }
.fd-link-danger { color: #b42318; }
.fd-dispose-note { color: #a02014; font-size: 12px; }
.fd-conflict-hint {
  margin: 12px 0 0;
  font-size: 12px;
  color: #7a5200;
  background: #fdf3e2;
  border-radius: 8px;
  padding: 8px 12px;
  line-height: 1.6;
}
.fd-timeline { list-style: none; margin: 0; padding: 0; }
.fd-timeline li { position: relative; padding: 0 0 16px 22px; border-left: 2px solid #d8e2db; margin-left: 6px; }
.fd-timeline li:last-child { padding-bottom: 0; }
.fd-tl-dot {
  position: absolute;
  left: -7px;
  top: 4px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #175849;
  border: 2px solid #fff;
  box-shadow: 0 0 0 1px #175849;
}
.fd-tl-head { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; font-size: 13px; }
.fd-tl-head time { color: var(--muted); font-size: 12px; font-family: monospace; }
.fd-tl-body p { margin: 4px 0; font-size: 13px; line-height: 1.6; }
.fd-tl-actor, .fd-tl-receipt { display: inline-block; font-size: 12px; color: var(--muted); margin-right: 10px; }
.fd-dispose-modal { width: min(520px, 100%); }
@media (max-width: 1080px) {
  .fd-layout { grid-template-columns: 1fr; }
  .fd-todo-panel { position: static; max-height: none; }
}
</style>
