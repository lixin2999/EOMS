<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>核销记录</h2>
        <p>收款登记与付款执行时自动生成核销明细，记录收款/付款单与应收/应付单的对应关系，作为账龄与合同执行率依据。</p>
      </div>
      <div class="tag-row">
        <el-button v-if="auth.can('finance:receipt')" :icon="Plus" @click="$router.push('/finance/receipts')">去登记收款</el-button>
        <el-button v-if="auth.can('finance:payment')" :icon="Plus" @click="$router.push('/finance/payments')">去发起付款</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat-card">
        <div class="stat-label">当前页核销金额</div>
        <div class="stat-value small"><money-text :value="pageAmount" symbol /></div>
        <div class="stat-foot">核销记录金额合计</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">收款核销</div>
        <div class="stat-value">{{ receiptCount }}</div>
        <div class="stat-foot">金额 <money-text :value="receiptAmount" short /></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">付款核销</div>
        <div class="stat-value">{{ paymentCount }}</div>
        <div class="stat-foot">金额 <money-text :value="paymentAmount" short /></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">核销记录总数</div>
        <div class="stat-value">{{ total }}</div>
        <div class="stat-foot">当前数据域内全部核销明细</div>
      </div>
    </div>

    <div class="card">
      <div class="toolbar">
        <el-select v-model="filters.biz_type" placeholder="全部类型" clearable style="width: 150px" @change="reload">
          <el-option v-for="(label, value) in SETTLEMENT_BIZ_TYPES" :key="value" :label="label" :value="value" />
        </el-select>
        <el-input-number
          v-model="filters.source_id"
          :min="1"
          :controls="false"
          placeholder="来源单ID"
          style="width: 130px"
          @keyup.enter="reload"
        />
        <el-input-number
          v-model="filters.target_id"
          :min="1"
          :controls="false"
          placeholder="目标单ID"
          style="width: 130px"
          @keyup.enter="reload"
        />
        <el-button type="primary" :icon="Search" @click="reload">查询</el-button>
        <el-button :icon="Refresh" @click="reset">重置</el-button>
        <div class="grow" />
        <span class="muted">核销记录由收款/付款自动生成，不支持手工新增或删除</span>
      </div>

      <el-table v-loading="loading" :data="rows">
        <el-table-column label="核销类型" width="120">
          <template #default="{ row }">
            <span class="chip" :class="row.biz_type === 'RECEIPT' ? 'success' : 'primary'">
              {{ labelOf(SETTLEMENT_BIZ_TYPES, row.biz_type) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="来源单据" min-width="200">
          <template #default="{ row }">
            <span class="mono">{{ sourceNo(row) }}</span>
            <span class="muted" style="margin-left: 6px">#{{ row.source_id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="核销目标" min-width="200">
          <template #default="{ row }">
            <span class="mono">{{ targetNo(row) }}</span>
            <span class="muted" style="margin-left: 6px">#{{ row.target_id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="核销金额" width="160" align="right">
          <template #default="{ row }"><money-text :value="row.amount" symbol /></template>
        </el-table-column>
        <el-table-column label="核销日期" width="120">
          <template #default="{ row }">{{ date(row.settle_date) }}</template>
        </el-table-column>
        <el-table-column prop="operator_name" label="操作人" width="110">
          <template #default="{ row }">{{ row.operator_name || '-' }}</template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.remark || '-' }}</template>
        </el-table-column>
        <el-table-column label="生成时间" width="170">
          <template #default="{ row }">{{ row.created_at ? datetime(row.created_at) : '-' }}</template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next, jumper"
          @size-change="reload"
          @current-change="load"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { Plus, Refresh, Search } from '@element-plus/icons-vue'
import { financeApi } from '@/api'
import MoneyText from '@/components/MoneyText.vue'
import { useAuthStore } from '@/stores/auth'
import { date, datetime } from '@/utils/format'
import { labelOf, SETTLEMENT_BIZ_TYPES } from '@/utils/constants'

const auth = useAuthStore()

const loading = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const filters = ref({ biz_type: '', source_id: undefined, target_id: undefined })

const sources = ref({ RECEIPT: {}, PAYMENT: {} })
const targets = ref({ RECEIPT: {}, PAYMENT: {} })

const pageAmount = computed(() => rows.value.reduce((sum, row) => sum + Number(row.amount || 0), 0))
const receiptRows = computed(() => rows.value.filter((row) => row.biz_type === 'RECEIPT'))
const paymentRows = computed(() => rows.value.filter((row) => row.biz_type === 'PAYMENT'))
const receiptCount = computed(() => receiptRows.value.length)
const paymentCount = computed(() => paymentRows.value.length)
const receiptAmount = computed(() => receiptRows.value.reduce((sum, row) => sum + Number(row.amount || 0), 0))
const paymentAmount = computed(() => paymentRows.value.reduce((sum, row) => sum + Number(row.amount || 0), 0))

function normalizeFilter(value) {
  return value === '' || value === null || value === undefined || Number.isNaN(Number(value)) ? undefined : value
}

function sourceNo(row) {
  const map = sources.value[row.biz_type] || {}
  return map[row.source_id] || (row.biz_type === 'RECEIPT' ? '收款单' : '付款单')
}

function targetNo(row) {
  const map = targets.value[row.biz_type] || {}
  return map[row.target_id] || (row.biz_type === 'RECEIPT' ? '应收单' : '应付单')
}

async function loadReferences() {
  const [receipts, payments, receivables, payables] = await Promise.allSettled([
    financeApi.receipts({ page: 1, page_size: 200 }),
    financeApi.payments({ page: 1, page_size: 200 }),
    financeApi.receivables({ page: 1, page_size: 200 }),
    financeApi.payables({ page: 1, page_size: 200 })
  ])
  const receiptMap = {}
  if (receipts.status === 'fulfilled') {
    for (const item of receipts.value.items || []) receiptMap[item.id] = item.no
  }
  const paymentMap = {}
  if (payments.status === 'fulfilled') {
    for (const item of payments.value.items || []) paymentMap[item.id] = item.no
  }
  const receivableMap = {}
  if (receivables.status === 'fulfilled') {
    for (const item of receivables.value.items || []) receivableMap[item.id] = item.no
  }
  const payableMap = {}
  if (payables.status === 'fulfilled') {
    for (const item of payables.value.items || []) payableMap[item.id] = item.no
  }
  sources.value = { RECEIPT: receiptMap, PAYMENT: paymentMap }
  targets.value = { RECEIPT: receivableMap, PAYMENT: payableMap }
}

async function reload() {
  page.value = 1
  await load()
}

async function load() {
  loading.value = true
  try {
    const params = { page: page.value, page_size: pageSize.value }
    if (filters.value.biz_type) params.biz_type = filters.value.biz_type
    const sourceId = normalizeFilter(filters.value.source_id)
    const targetId = normalizeFilter(filters.value.target_id)
    if (sourceId) params.source_id = sourceId
    if (targetId) params.target_id = targetId
    const data = await financeApi.settlements(params)
    rows.value = data.items || []
    total.value = data.total || 0
  } finally {
    loading.value = false
  }
}

function reset() {
  filters.value = { biz_type: '', source_id: undefined, target_id: undefined }
  reload()
}

onMounted(async () => {
  await Promise.allSettled([load(), loadReferences()])
})
</script>
