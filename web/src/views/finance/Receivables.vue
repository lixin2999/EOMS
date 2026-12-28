<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>应收账款</h2>
        <p>计收确认自动生成应收，支持手工补录；登记收款后按指定或 FIFO 自动核销，逾期应收自动标记。</p>
      </div>
      <div class="tag-row">
        <el-button v-if="canReceipt" :icon="Wallet" @click="$router.push('/finance/receipts')">收款管理</el-button>
        <el-button v-if="canManage" type="primary" :icon="Plus" @click="openCreate">新增应收</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat-card">
        <div class="stat-label">当前页应收金额</div>
        <div class="stat-value small"><money-text :value="pageAmount" symbol /></div>
        <div class="stat-foot">当前页应收单金额合计</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">已核销金额</div>
        <div class="stat-value small"><money-text :value="receivedAmount" symbol /></div>
        <div class="stat-foot">收款核销累计金额</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">未核销余额</div>
        <div class="stat-value small"><money-text :value="openAmount" symbol /></div>
        <div class="stat-foot">当前页应收未收余额</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">逾期 / 未结清</div>
        <div class="stat-value" :style="{ color: overdueCount ? '#dc2626' : undefined }">{{ overdueCount }}</div>
        <div class="stat-foot">共 {{ total }} 笔应收单</div>
      </div>
    </div>

    <el-alert
      v-if="overdueCount"
      type="warning"
      :closable="false"
      style="margin-bottom: 16px"
      :title="`当前页存在 ${overdueCount} 笔逾期应收，请及时跟进催收`"
    />

    <div class="card">
      <div class="toolbar">
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 136px" @change="reload">
          <el-option v-for="(label, value) in RECEIVABLE_STATUS" :key="value" :label="label" :value="value" />
        </el-select>
        <el-select v-model="filters.customer_id" placeholder="全部客户" clearable filterable style="width: 200px" @change="reload">
          <el-option v-for="customer in customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
        </el-select>
        <el-select v-model="filters.contract_id" placeholder="全部合同" clearable filterable style="width: 220px" @change="reload">
          <el-option v-for="contract in contractOptions" :key="contract.id" :label="`${contract.no} ${contract.name}`" :value="contract.id" />
        </el-select>
        <el-select v-model="filters.project_id" placeholder="全部项目" clearable filterable style="width: 200px" @change="reload">
          <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
        </el-select>
        <el-button type="primary" :icon="Search" @click="reload">查询</el-button>
        <el-button :icon="Refresh" @click="reset">重置</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" @row-click="openDetail">
        <el-table-column prop="no" label="应收单号" width="175" class-name="mono" />
        <el-table-column prop="customer_name" label="客户" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">{{ row.customer_name || '-' }}</template>
        </el-table-column>
        <el-table-column prop="contract_no" label="关联合同" width="160" class-name="mono">
          <template #default="{ row }">{{ row.contract_no || '-' }}</template>
        </el-table-column>
        <el-table-column prop="project_name" label="项目" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">{{ row.project_name || '-' }}</template>
        </el-table-column>
        <el-table-column label="应收金额" width="145" align="right">
          <template #default="{ row }"><money-text :value="row.amount" /></template>
        </el-table-column>
        <el-table-column label="已核销" width="145" align="right">
          <template #default="{ row }"><money-text :value="row.received_amount" /></template>
        </el-table-column>
        <el-table-column label="未核销" width="145" align="right">
          <template #default="{ row }"><money-text :value="row.open_amount" colorize /></template>
        </el-table-column>
        <el-table-column label="到期日" width="116">
          <template #default="{ row }">
            <span :style="{ color: isOverdue(row) ? '#dc2626' : undefined }">{{ row.due_date ? date(row.due_date) : '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="104">
          <template #default="{ row }"><status-tag :value="row.status" :labels="RECEIVABLE_STATUS" /></template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button link type="primary" @click.stop="openDetail(row)">详情</el-button>
              <el-button
                v-if="canReceipt && isActive(row) && Number(row.open_amount || 0) > 0"
                link
                type="success"
                @click.stop="goReceipt(row)"
              >登记收款</el-button>
            </div>
          </template>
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

    <el-dialog v-model="createVisible" title="新增应收单" width="620px" :close-on-click-modal="false" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item label="客户" prop="customer_id">
          <el-select v-model="form.customer_id" filterable style="width: 100%" placeholder="选择客户" @change="onCustomerChange">
            <el-option v-for="customer in customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
          </el-select>
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="关联合同">
              <el-select v-model="form.contract_id" filterable clearable style="width: 100%" placeholder="可不关联" @change="onContractChange">
                <el-option v-for="contract in createContracts" :key="contract.id" :label="`${contract.no} ${contract.name}`" :value="contract.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="关联项目">
              <el-select v-model="form.project_id" filterable clearable style="width: 100%" placeholder="可不关联">
                <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="应收金额" prop="amount">
              <el-input-number v-model="form.amount" :min="0" :precision="2" :step="10000" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="到期日期">
              <el-date-picker v-model="form.due_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" placeholder="默认按客户账期" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="币种">
          <el-input v-model="form.currency" maxlength="8" style="width: 140px" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="3" maxlength="1000" show-word-limit />
        </el-form-item>
        <el-alert type="info" :closable="false" title="未填写到期日时，默认按客户信用账期（payment_term_days）计算；登记收款时可选择该应收单精准核销。" />
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="createVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveCreate">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" title="应收单详情" size="480px">
      <div v-loading="detailLoading">
        <div class="detail-hero" style="padding: 0 0 16px; border: none">
          <h2 style="font-size: 20px">{{ detail.no }}</h2>
          <div class="sub">
            <span>{{ detail.customer_name || '-' }}</span>
            <span>{{ detail.project_name || '-' }}</span>
          </div>
          <div class="tag-row" style="margin-top: 10px">
            <status-tag :value="detail.status" :labels="RECEIVABLE_STATUS" />
            <span class="chip"><money-text :value="detail.amount" symbol /></span>
            <span class="chip success">已核销 <money-text :value="detail.received_amount" short /></span>
            <span class="chip warn">未核销 <money-text :value="detail.open_amount" short /></span>
          </div>
        </div>
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="应收单号"><span class="mono">{{ detail.no }}</span></el-descriptions-item>
          <el-descriptions-item label="客户">{{ detail.customer_name || '-' }}</el-descriptions-item>
          <el-descriptions-item label="关联合同"><span class="mono">{{ detail.contract_no || '-' }}</span></el-descriptions-item>
          <el-descriptions-item label="项目">{{ detail.project_name || '-' }}</el-descriptions-item>
          <el-descriptions-item label="应收金额"><money-text :value="detail.amount" /></el-descriptions-item>
          <el-descriptions-item label="已核销金额"><money-text :value="detail.received_amount" /></el-descriptions-item>
          <el-descriptions-item label="未核销余额"><money-text :value="detail.open_amount" colorize /></el-descriptions-item>
          <el-descriptions-item label="到期日期">
            <span :style="{ color: isOverdue(detail) ? '#dc2626' : undefined }">{{ detail.due_date ? date(detail.due_date) : '-' }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="来源">
            {{ detail.source_type === 'MANUAL' ? '手工创建' : detail.source_type === 'REVENUE' ? `计收确认 #${detail.source_id || ''}` : detail.source_type }}
          </el-descriptions-item>
          <el-descriptions-item label="币种">{{ detail.currency }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ datetime(detail.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="备注">{{ detail.remark || '-' }}</el-descriptions-item>
        </el-descriptions>
        <div v-if="canReceipt && isActive(detail) && Number(detail.open_amount || 0) > 0" class="tag-row" style="margin-top: 18px">
          <el-button type="primary" @click="goReceipt(detail)">登记收款核销</el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Plus, Refresh, Search, Wallet } from '@element-plus/icons-vue'
import { contractApi, financeApi } from '@/api'
import MoneyText from '@/components/MoneyText.vue'
import StatusTag from '@/components/StatusTag.vue'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'
import { date, datetime, today } from '@/utils/format'
import { RECEIVABLE_STATUS } from '@/utils/constants'

const router = useRouter()
const auth = useAuthStore()
const meta = useMetaStore()

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const filters = ref({ status: '', customer_id: null, contract_id: null, project_id: null })
const fetchedContracts = ref([])

const createVisible = ref(false)
const formRef = ref()
const form = ref(emptyForm())

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref({})

const canManage = computed(() => auth.can('finance:receivable:manage'))
const canReceipt = computed(() => auth.can('finance:receipt'))
const customerOptions = computed(() => meta.customerOptions || [])
const contractOptions = computed(() => (fetchedContracts.value.length ? fetchedContracts.value : meta.contractOptions || []))
const createContracts = computed(() => {
  const list = contractOptions.value.filter((item) => !item.category || item.category === 'SALE' || item.category === 'FRAMEWORK' || item.customer_id)
  if (!form.value.customer_id) return list
  return list.filter((item) => !item.customer_id || item.customer_id === form.value.customer_id)
})

const pageAmount = computed(() => rows.value.reduce((sum, row) => sum + Number(row.amount || 0), 0))
const receivedAmount = computed(() => rows.value.reduce((sum, row) => sum + Number(row.received_amount || 0), 0))
const openAmount = computed(() => rows.value.reduce((sum, row) => sum + Number(row.open_amount || 0), 0))
const overdueCount = computed(() => rows.value.filter((row) => isOverdue(row) || row.status === 'OVERDUE').length)

const rules = {
  customer_id: [{ required: true, message: '请选择客户', trigger: 'change' }],
  amount: [{ required: true, message: '请输入应收金额', trigger: 'blur' }]
}

function emptyForm() {
  return {
    customer_id: null,
    contract_id: null,
    project_id: null,
    amount: 0,
    due_date: '',
    currency: 'CNY',
    remark: ''
  }
}

function isActive(row) {
  return ['OPEN', 'PARTIAL', 'OVERDUE'].includes(row?.status)
}

function isOverdue(row) {
  if (!row || !row.due_date) return false
  if (['SETTLED', 'CANCELED'].includes(row.status)) return false
  return row.due_date < today() && Number(row.open_amount ?? Number(row.amount || 0) - Number(row.received_amount || 0)) > 0
}

async function loadContracts() {
  try {
    const data = await contractApi.list({ page: 1, page_size: 200 })
    fetchedContracts.value = data.items || []
  } catch {
    fetchedContracts.value = []
  }
}

async function reload() {
  page.value = 1
  await load()
}

async function load() {
  loading.value = true
  try {
    const params = { page: page.value, page_size: pageSize.value }
    Object.entries(filters.value).forEach(([key, value]) => {
      if (value !== '' && value !== null && value !== undefined) params[key] = value
    })
    const data = await financeApi.receivables(params)
    rows.value = data.items || []
    total.value = data.total || 0
  } finally {
    loading.value = false
  }
}

function reset() {
  filters.value = { status: '', customer_id: null, contract_id: null, project_id: null }
  reload()
}

function openCreate() {
  form.value = emptyForm()
  createVisible.value = true
}

function onCustomerChange(customerId) {
  if (!form.value.contract_id) return
  const contract = contractOptions.value.find((item) => item.id === form.value.contract_id)
  if (contract && contract.customer_id && contract.customer_id !== customerId) form.value.contract_id = null
}

function onContractChange(contractId) {
  const contract = contractOptions.value.find((item) => item.id === contractId)
  if (!contract) return
  if (contract.customer_id) form.value.customer_id = contract.customer_id
  if (contract.project_id) form.value.project_id = contract.project_id
}

async function saveCreate() {
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  if (!form.value.amount || Number(form.value.amount) <= 0) {
    ElMessage.warning('应收金额必须大于 0')
    return
  }
  saving.value = true
  try {
    await financeApi.createReceivable({
      project_id: form.value.project_id || null,
      customer_id: form.value.customer_id,
      contract_id: form.value.contract_id || null,
      amount: Number(form.value.amount),
      due_date: form.value.due_date || null,
      currency: form.value.currency || 'CNY',
      remark: form.value.remark || null
    })
    ElMessage.success('应收单已创建')
    createVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function openDetail(row) {
  detailVisible.value = true
  detailLoading.value = true
  try {
    detail.value = await financeApi.receivable(row.id)
  } finally {
    detailLoading.value = false
  }
}

function goReceipt(row) {
  router.push({ path: '/finance/receipts', query: { receivable_id: row.id } })
}

onMounted(async () => {
  await meta.ensure()
  await Promise.allSettled([load(), loadContracts()])
})
</script>
