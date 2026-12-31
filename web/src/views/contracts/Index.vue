<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>合同中心</h2>
        <p>统一管理销售、采购、框架、租赁、劳务等合同全生命周期：相对方、项目分摊、付款计划、审批用印、变更与履约风险。</p>
      </div>
      <div class="tag-row">
        <el-button v-if="canExport" :icon="Download" :loading="exporting" @click="exportContracts">导出合同台账</el-button>
        <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openCreate">新建合同</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat-card">
        <div class="stat-label">合同总数</div>
        <div class="stat-value">{{ total }}</div>
        <div class="stat-foot">符合当前筛选条件的合同</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">当前页有效合同</div>
        <div class="stat-value">{{ activeCount }}</div>
        <div class="stat-foot">草稿 {{ draftCount }} · 审批中 {{ approvingCount }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">当前页合同额</div>
        <div class="stat-value small"><money-text :value="pageAmount" symbol /></div>
        <div class="stat-foot">按当前页合同金额汇总</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">到期 / 超付风险</div>
        <div class="stat-value" :style="{ color: risks.length ? '#f59e0b' : undefined }">{{ risks.length }}</div>
        <div class="stat-foot">45 天内到期或已超合同额</div>
      </div>
    </div>

    <el-alert
      v-if="risks.length"
      type="warning"
      :closable="false"
      style="margin-bottom: 16px"
      :title="`存在 ${risks.length} 项合同风险，请及时处理`"
    >
      <div v-for="(item, index) in risks.slice(0, 5)" :key="index" class="risk-item" style="padding: 6px 0">
        <span class="risk-dot" :class="`level-${item.level}`" />
        <div style="flex: 1; font-size: 13px">
          {{ item.message }}
          <el-link type="primary" :underline="false" style="margin-left: 8px" @click="$router.push(`/contracts/${item.contract_id}`)">
            查看合同
          </el-link>
        </div>
      </div>
    </el-alert>

    <div class="card">
      <div class="toolbar">
        <el-select v-model="filters.category" placeholder="全部类别" clearable style="width: 138px" @change="reload">
          <el-option v-for="(label, value) in CONTRACT_CATEGORIES" :key="value" :label="label" :value="value" />
        </el-select>
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 132px" @change="reload">
          <el-option v-for="(label, value) in CONTRACT_STATUS" :key="value" :label="label" :value="value" />
        </el-select>
        <el-select v-model="filters.customer_id" placeholder="全部客户" clearable filterable style="width: 190px" @change="reload">
          <el-option v-for="customer in meta.customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
        </el-select>
        <el-select v-model="filters.vendor_id" placeholder="全部供应商" clearable filterable style="width: 190px" @change="reload">
          <el-option v-for="vendor in meta.vendorOptions" :key="vendor.id" :label="vendor.name" :value="vendor.id" />
        </el-select>
        <el-select v-model="filters.project_id" placeholder="全部项目" clearable filterable style="width: 190px" @change="reload">
          <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
        </el-select>
        <el-input
          v-model="filters.keyword"
          placeholder="合同名称 / 编号 / 原编号"
          clearable
          :prefix-icon="Search"
          style="width: 220px"
          @keyup.enter="reload"
          @clear="reload"
        />
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="签订开始"
          end-placeholder="签订结束"
          clearable
          style="width: 260px"
          @change="reload"
        />
        <el-input-number
          v-model="filters.expiring_days"
          :min="0"
          :max="365"
          :step="15"
          placeholder="到期天数"
          controls-position="right"
          style="width: 135px"
          @change="reload"
        />
        <el-input v-model="filters.min_amount" placeholder="最小金额" clearable style="width: 120px" @keyup.enter="reload" />
        <el-input v-model="filters.max_amount" placeholder="最大金额" clearable style="width: 120px" @keyup.enter="reload" />
        <el-button type="primary" :icon="Search" @click="reload">查询</el-button>
        <el-button :icon="Refresh" @click="reset">重置</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" @row-click="goDetail">
        <el-table-column prop="no" label="合同编号" width="160" class-name="mono" />
        <el-table-column label="类别" width="105">
          <template #default="{ row }">
            <span class="chip primary">{{ labelOf(CONTRACT_CATEGORIES, row.category) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="合同名称" min-width="220" show-overflow-tooltip>
          <template #default="{ row }"><el-link type="primary" :underline="false">{{ row.name }}</el-link></template>
        </el-table-column>
        <el-table-column label="相对方" min-width="190" show-overflow-tooltip>
          <template #default="{ row }">{{ counterparty(row) }}</template>
        </el-table-column>
        <el-table-column label="关联项目" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">{{ projectLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="合同金额" width="150" align="right">
          <template #default="{ row }"><money-text :value="row.amount" symbol /></template>
        </el-table-column>
        <el-table-column label="签订日期" width="112">
          <template #default="{ row }">{{ date(row.sign_date) }}</template>
        </el-table-column>
        <el-table-column label="有效期" width="190">
          <template #default="{ row }">
            <span class="muted">{{ date(row.start_date || row.effective_date) }} ~ {{ date(row.end_date || row.expiry_date) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="剩余天数" width="96" align="right">
          <template #default="{ row }">
            <span :class="['money', remainingDays(row) < 0 ? 'negative' : remainingDays(row) <= 45 ? 'negative' : '']">
              {{ row.end_date || row.expiry_date ? remainingDays(row) : '-' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }"><status-tag :value="row.status" :labels="CONTRACT_STATUS" /></template>
        </el-table-column>
        <el-table-column label="用印" width="92">
          <template #default="{ row }">
            <span class="chip" :class="row.seal_status === 'SEALED' ? 'success' : row.seal_status === 'UNSEALED' ? '' : 'warn'">
              {{ labelOf(SEAL_STATUS, row.seal_status || 'UNSEALED') }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="owner_name" label="负责人" width="96">
          <template #default="{ row }">{{ row.owner_name || '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button link type="primary" @click.stop="goDetail(row)">详情</el-button>
              <el-button v-if="canCreate && row.status === 'DRAFT'" link type="success" @click.stop="submitRow(row)">提交审批</el-button>
              <el-button v-if="canManage && ['DRAFT', 'SIGNED'].includes(row.status)" link type="success" @click.stop="activate(row)">激活</el-button>
              <el-button v-if="canManage && !['TERMINATED', 'CANCELED', 'ARCHIVED'].includes(row.status)" link type="danger" @click.stop="terminate(row)">终止</el-button>
              <el-button v-if="canManage && !['TERMINATED', 'CANCELED', 'ARCHIVED'].includes(row.status)" link type="danger" @click.stop="voidContract(row)">作废</el-button>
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

    <el-dialog v-model="createVisible" title="新建合同" width="980px" :close-on-click-modal="false" destroy-on-close top="4vh">
      <el-form ref="createRef" :model="form" :rules="rules" label-width="104px">
        <div class="section-title" style="margin-top: 0">基本信息</div>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="合同类别" prop="category">
              <el-select v-model="form.category" style="width: 100%" @change="onCategoryChange">
                <el-option v-for="(label, value) in CONTRACT_CATEGORIES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="16">
            <el-form-item label="合同名称" prop="name">
              <el-input v-model="form.name" maxlength="255" placeholder="请输入合同名称" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="合同金额" prop="amount">
              <el-input-number v-model="form.amount" :min="0" :precision="2" :step="10000" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="4">
            <el-form-item label="币种">
              <el-input v-model="form.currency" maxlength="8" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="原合同编号">
              <el-input v-model="form.original_no" maxlength="64" placeholder="选填" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="负责人">
              <el-select v-model="form.owner_user_id" filterable clearable style="width: 100%" placeholder="默认本人">
                <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="不含税金额">
              <el-input-number v-model="form.amount_excl_tax" :min="0" :precision="2" controls-position="right" style="width: 100%" :value-on-clear="null" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="税率">
              <el-input-number v-model="form.tax_rate" :min="0" :max="1" :precision="4" :step="0.01" controls-position="right" style="width: 100%" :value-on-clear="null" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="签订后处理">
              <el-radio-group v-model="form.mode">
                <el-radio value="DRAFT">草稿</el-radio>
                <el-radio value="SUBMIT">提交审批</el-radio>
                <el-radio value="ACTIVATE">直接生效</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <div class="section-title">相对方</div>
        <el-row :gutter="12">
          <el-col v-if="form.category !== 'PURCHASE'" :span="12">
            <el-form-item :label="form.category === 'SALE' ? '客户（必填）' : '客户'">
              <el-select v-model="form.customer_id" filterable clearable style="width: 100%" placeholder="选择客户">
                <el-option v-for="customer in meta.customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="form.category !== 'SALE'" :span="12">
            <el-form-item :label="form.category === 'PURCHASE' ? '供应商（必填）' : '供应商'">
              <el-select v-model="form.vendor_id" filterable clearable style="width: 100%" placeholder="选择供应商">
                <el-option
                  v-for="vendor in availableVendors"
                  :key="vendor.id"
                  :label="`${vendor.name}（${vendor.code || '-'}）`"
                  :value="vendor.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="其他相对方">
          <div class="items-editor" style="width: 100%">
            <div class="toolbar" style="margin-bottom: 8px">
              <span class="muted">可补充第三方、担保方等相对方；主相对方由上方客户/供应商自动带入。</span>
              <div class="grow" />
              <el-button size="small" :icon="Plus" @click="addParty">添加相对方</el-button>
            </div>
            <el-table v-if="form.partiesExtra.length" :data="form.partiesExtra" size="small" border>
              <el-table-column label="类型" width="110">
                <template #default="{ row }">
                  <el-select v-model="row.party_type" size="small" style="width: 100%" @change="onExtraPartyType(row)">
                    <el-option v-for="(label, value) in PARTY_TYPES" :key="value" :label="label" :value="value" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="关联主体" min-width="160">
                <template #default="{ row }">
                  <el-select v-if="row.party_type === 'CUSTOMER'" v-model="row.party_id" size="small" filterable clearable style="width: 100%">
                    <el-option v-for="customer in meta.customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
                  </el-select>
                  <el-select v-else-if="row.party_type === 'VENDOR'" v-model="row.party_id" size="small" filterable clearable style="width: 100%">
                    <el-option v-for="vendor in availableVendors" :key="vendor.id" :label="vendor.name" :value="vendor.id" />
                  </el-select>
                  <el-input v-model="row.name" size="small" maxlength="255" placeholder="相对方名称" />
                </template>
              </el-table-column>
              <el-table-column label="角色" width="105">
                <template #default="{ row }">
                  <el-select v-model="row.role" size="small" style="width: 100%">
                    <el-option v-for="(label, value) in PARTY_ROLES" :key="value" :label="label" :value="value" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="联系人" width="120">
                <template #default="{ row }"><el-input v-model="row.contact_name" size="small" maxlength="64" placeholder="选填" /></template>
              </el-table-column>
              <el-table-column label="电话" width="130">
                <template #default="{ row }"><el-input v-model="row.contact_phone" size="small" maxlength="64" placeholder="选填" /></template>
              </el-table-column>
              <el-table-column label="操作" width="66">
                <template #default="{ $index }">
                  <el-button link type="danger" @click="form.partiesExtra.splice($index, 1)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
            <div v-else class="empty">暂无其他相对方，主相对方将在保存时自动登记</div>
          </div>
        </el-form-item>

        <div class="section-title">合同期限</div>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="签订日期">
              <el-date-picker v-model="form.sign_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="开始日期">
              <el-date-picker v-model="form.start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="结束日期">
              <el-date-picker v-model="form.end_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="生效日期">
              <el-date-picker v-model="form.effective_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="到期日期">
              <el-date-picker v-model="form.expiry_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="合同文本">
              <file-upload v-model="form.file_id" biz-type="CONTRACT" label="上传合同" />
            </el-form-item>
          </el-col>
        </el-row>

        <div class="section-title">项目分摊</div>
        <div class="items-editor">
          <div class="toolbar" style="margin-bottom: 8px">
            <span class="muted">关联项目及分摊金额合计不得超过合同金额；可设置一个主项目。</span>
            <div class="grow" />
            <el-button size="small" :icon="Plus" @click="addProjectAllocation">添加项目分摊</el-button>
          </div>
          <el-table v-if="form.projects.length" :data="form.projects" size="small" border>
            <el-table-column label="项目" min-width="190">
              <template #default="{ row }">
                <el-select v-model="row.project_id" filterable style="width: 100%" placeholder="选择项目">
                  <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="主项目" width="78" align="center">
              <template #default="{ row, $index }">
                <el-checkbox :model-value="row.is_main" @change="markMainProject($index)" />
              </template>
            </el-table-column>
            <el-table-column label="分摊金额" width="160">
              <template #default="{ row }">
                <el-input-number v-model="row.amount_allocated" :min="0" :precision="2" controls-position="right" style="width: 100%" />
              </template>
            </el-table-column>
            <el-table-column label="备注" min-width="150">
              <template #default="{ row }"><el-input v-model="row.remark" maxlength="255" placeholder="选填" /></template>
            </el-table-column>
            <el-table-column label="操作" width="66">
              <template #default="{ $index }">
                <el-button link type="danger" @click="removeProjectAllocation($index)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-else class="empty">暂未关联项目，可在合同生效后继续补充分摊</div>
        </div>

        <div class="section-title">付款计划</div>
        <div class="items-editor">
          <div class="toolbar" style="margin-bottom: 8px">
            <span class="muted">
              计划合计 <strong :style="{ color: Math.abs(planTotal - Number(form.amount || 0)) > 0.01 ? '#dc2626' : '#16a34a' }">{{ money(planTotal) }}</strong>
              / 合同金额 {{ money(form.amount) }}；比例按百分比填写，合计应与合同金额一致（容差 0.01）。
            </span>
            <div class="grow" />
            <el-button size="small" :icon="Plus" @click="addPlan">添加计划</el-button>
          </div>
          <el-table v-if="form.payment_plans.length" :data="form.payment_plans" size="small" border>
            <el-table-column label="期次" width="68">
              <template #default="{ $index }">{{ $index + 1 }}</template>
            </el-table-column>
            <el-table-column label="节点名称" min-width="140">
              <template #default="{ row }"><el-input v-model="row.name" maxlength="128" placeholder="如 预付款" /></template>
            </el-table-column>
            <el-table-column label="收/付方向" width="112">
              <template #default="{ row }">
                <el-select v-model="row.direction" style="width: 100%">
                  <el-option v-for="(label, value) in PAY_DIRECTIONS" :key="value" :label="label" :value="value" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="比例(%)" width="112">
              <template #default="{ row }">
                <el-input-number v-model="row.ratio_pct" :min="0" :max="100" :precision="2" controls-position="right" style="width: 100%" @change="syncPlanAmount(row)" />
              </template>
            </el-table-column>
            <el-table-column label="金额" width="150">
              <template #default="{ row }">
                <el-input-number v-model="row.amount" :min="0" :precision="2" controls-position="right" style="width: 100%" />
              </template>
            </el-table-column>
            <el-table-column label="计划日期" width="145">
              <template #default="{ row }">
                <el-date-picker v-model="row.plan_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="66">
              <template #default="{ $index }">
                <el-button link type="danger" @click="form.payment_plans.splice($index, 1)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-else class="empty">暂无付款计划，销售合同默认收款、其他合同默认付款</div>
        </div>

        <el-form-item label="合同备注" style="margin-top: 14px">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="1000" show-word-limit />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="createVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveCreate">创建合同</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Download, Plus, Refresh, Search } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import { contractApi } from '@/api'
import FileUpload from '@/components/FileUpload.vue'
import MoneyText from '@/components/MoneyText.vue'
import StatusTag from '@/components/StatusTag.vue'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'
import { date, money, today } from '@/utils/format'
import { saveBlob } from '@/utils/download'
import {
  CONTRACT_CATEGORIES,
  CONTRACT_STATUS,
  labelOf,
  PARTY_ROLES,
  PARTY_TYPES,
  PAY_DIRECTIONS,
  SEAL_STATUS
} from '@/utils/constants'

const router = useRouter()
const auth = useAuthStore()
const meta = useMetaStore()

const loading = ref(false)
const saving = ref(false)
const exporting = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const dateRange = ref([])
const filters = ref(emptyFilters())
const risks = ref([])

const createVisible = ref(false)
const createRef = ref()
const form = ref(emptyForm())

const canCreate = computed(() => auth.can(['contract:create', 'contract:manage']))
const canManage = computed(() => auth.can(['contract:manage', 'contract:create']))
const canExport = computed(() => auth.can(['contract:export', 'contract:view']))
const availableVendors = computed(() => (meta.vendorOptions || []).filter((item) => item.status !== 'BLACKLIST'))

const activeCount = computed(
  () => rows.value.filter((row) => ['SIGNED', 'ACTIVE', 'EXECUTING', 'CHANGING'].includes(row.status)).length
)
const draftCount = computed(() => rows.value.filter((row) => row.status === 'DRAFT').length)
const approvingCount = computed(() => rows.value.filter((row) => row.status === 'APPROVING').length)
const pageAmount = computed(() => rows.value.reduce((sum, row) => sum + Number(row.amount || 0), 0))
const planTotal = computed(() =>
  (form.value.payment_plans || []).reduce((sum, row) => sum + Number(row.amount || 0), 0)
)

// 填写合同金额（含税）与税率后，自动计算不含税金额：不含税 = 含税 / (1 + 税率)
watch(
  [() => form.value.amount, () => form.value.tax_rate],
  ([amount, taxRate]) => {
    if (taxRate === null || taxRate === undefined || taxRate === '') return
    const total = Number(amount || 0)
    form.value.amount_excl_tax = Number((total / (1 + Number(taxRate))).toFixed(2))
  }
)

const rules = {
  category: [{ required: true, message: '请选择合同类别', trigger: 'change' }],
  name: [{ required: true, message: '请输入合同名称', trigger: 'blur' }]
}

function emptyFilters() {
  return {
    category: '',
    status: '',
    customer_id: null,
    vendor_id: null,
    project_id: null,
    keyword: '',
    expiring_days: undefined,
    min_amount: '',
    max_amount: ''
  }
}

function defaultDirection(category = form.value?.category) {
  return category === 'SALE' ? 'RECEIVE' : 'PAY'
}

function emptyForm() {
  return {
    category: 'PURCHASE',
    name: '',
    amount: 0,
    amount_excl_tax: null,
    tax_rate: null,
    currency: 'CNY',
    original_no: '',
    customer_id: null,
    vendor_id: null,
    owner_user_id: null,
    sign_date: today(),
    start_date: today(),
    end_date: '',
    effective_date: '',
    expiry_date: '',
    file_id: null,
    remark: '',
    mode: 'DRAFT',
    partiesExtra: [],
    projects: [],
    payment_plans: []
  }
}

function counterparty(row) {
  const names = [row.customer_name, row.vendor_name].filter(Boolean)
  return names.length ? names.join(' / ') : '-'
}

function projectLabel(row) {
  if (row.project_name && row.main_project_name && row.project_name !== row.main_project_name) {
    return `${row.main_project_name} / ${row.project_name}`
  }
  return row.project_name || row.main_project_name || '-'
}

function remainingDays(row) {
  const end = row.end_date || row.expiry_date
  if (!end) return 9999
  return dayjs(end).startOf('day').diff(dayjs().startOf('day'), 'day')
}

function goDetail(row) {
  router.push(`/contracts/${row.id}`)
}

function currentFilterParams(includeAdvanced = true) {
  const params = {}
  const f = filters.value
  if (f.category) params.category = f.category
  if (f.status) params.status = f.status
  if (f.customer_id) params.customer_id = f.customer_id
  if (f.vendor_id) params.vendor_id = f.vendor_id
  if (f.project_id) params.project_id = f.project_id
  if (f.keyword) params.keyword = f.keyword.trim()
  if (includeAdvanced) {
    if (f.expiring_days !== undefined && f.expiring_days !== null && f.expiring_days !== '') {
      params.expiring_days = f.expiring_days
    }
    if (dateRange.value && dateRange.value.length === 2) {
      params.date_from = dateRange.value[0]
      params.date_to = dateRange.value[1]
    }
    if (f.min_amount !== '' && f.min_amount !== null && f.min_amount !== undefined) params.min_amount = Number(f.min_amount)
    if (f.max_amount !== '' && f.max_amount !== null && f.max_amount !== undefined) params.max_amount = Number(f.max_amount)
  }
  return params
}

async function reload() {
  page.value = 1
  await load()
}

async function load() {
  loading.value = true
  try {
    const data = await contractApi.list({ page: page.value, page_size: pageSize.value, ...currentFilterParams() })
    rows.value = data.items || []
    total.value = data.total || 0
  } finally {
    loading.value = false
  }
}

async function loadRisks() {
  try {
    risks.value = (await contractApi.risks(45)) || []
  } catch {
    risks.value = []
  }
}

function reset() {
  filters.value = emptyFilters()
  dateRange.value = []
  reload()
}

function onCategoryChange() {
  const direction = defaultDirection()
  for (const row of form.value.payment_plans) row.direction = direction
  if (form.value.category === 'SALE') form.value.vendor_id = null
  if (form.value.category === 'PURCHASE') form.value.customer_id = null
}

function openCreate() {
  form.value = emptyForm()
  meta.refreshOptions()
  if (availableVendors.value.length === 1) form.value.vendor_id = availableVendors.value[0].id
  createVisible.value = true
}

function addParty() {
  form.value.partiesExtra.push({
    party_type: 'OTHER',
    party_id: null,
    role: 'PARTY_C',
    name: '',
    contact_name: '',
    contact_phone: ''
  })
}

function onExtraPartyType(row) {
  row.party_id = null
  if (row.party_type === 'OTHER') row.name = ''
}

function addProjectAllocation() {
  form.value.projects.push({ project_id: null, is_main: form.value.projects.length === 0, amount_allocated: 0, remark: '' })
}

function markMainProject(index) {
  form.value.projects.forEach((row, idx) => {
    row.is_main = idx === index
  })
}

function removeProjectAllocation(index) {
  form.value.projects.splice(index, 1)
  if (form.value.projects.length && !form.value.projects.some((row) => row.is_main)) {
    form.value.projects[0].is_main = true
  }
}

function addPlan() {
  const amount = Number(form.value.amount || 0)
  const seq = form.value.payment_plans.length + 1
  form.value.payment_plans.push({
    seq,
    name: `第${seq}期`,
    direction: defaultDirection(),
    ratio_pct: 0,
    amount: 0,
    plan_date: ''
  })
}

function syncPlanAmount(row) {
  row.amount = Number(((Number(form.value.amount || 0) * Number(row.ratio_pct || 0)) / 100).toFixed(2))
}

function partyName(row) {
  if (row.name) return row.name
  if (row.party_type === 'CUSTOMER') {
    const item = (meta.customerOptions || []).find((customer) => customer.id === row.party_id)
    return item?.name || ''
  }
  if (row.party_type === 'VENDOR') {
    const item = (meta.vendorOptions || []).find((vendor) => vendor.id === row.party_id)
    return item?.name || ''
  }
  return ''
}

function buildParties() {
  const parties = []
  const customerId = form.value.customer_id
  const vendorId = form.value.vendor_id
  if (customerId) {
    parties.push({
      party_type: 'CUSTOMER',
      party_id: customerId,
      role: 'PARTY_A',
      is_main: true,
      name: (meta.customerOptions || []).find((item) => item.id === customerId)?.name || '',
      contact_snapshot: {}
    })
  }
  if (vendorId) {
    parties.push({
      party_type: 'VENDOR',
      party_id: vendorId,
      role: customerId ? 'PARTY_B' : 'PARTY_A',
      is_main: !customerId,
      name: (meta.vendorOptions || []).find((item) => item.id === vendorId)?.name || '',
      contact_snapshot: {}
    })
  }
  for (const row of form.value.partiesExtra) {
    const name = partyName(row)
    if (!row.party_id && !name.trim()) continue
    const contactSnapshot = {}
    if (row.contact_name) contactSnapshot.name = row.contact_name
    if (row.contact_phone) contactSnapshot.phone = row.contact_phone
    parties.push({
      party_type: row.party_type,
      party_id: row.party_id || null,
      role: row.role,
      is_main: false,
      name: name.trim(),
      contact_snapshot: contactSnapshot
    })
  }
  return parties
}

function buildPayload() {
  const customerId = form.value.category === 'PURCHASE' ? null : form.value.customer_id
  const vendorId = form.value.category === 'SALE' ? null : form.value.vendor_id
  const allocations = form.value.projects
    .filter((row) => row.project_id)
    .map((row) => ({
      project_id: row.project_id,
      is_main: Boolean(row.is_main),
      amount_allocated: Number(row.amount_allocated || 0),
      remark: row.remark || null
    }))
  if (allocations.length && !allocations.some((row) => row.is_main)) allocations[0].is_main = true
  const mainAllocation = allocations.find((row) => row.is_main) || allocations[0]
  const plans = form.value.payment_plans
    .filter((row) => row.name || Number(row.amount || 0) > 0)
    .map((row, index) => ({
      seq: index + 1,
      name: row.name || `第${index + 1}期`,
      direction: row.direction || defaultDirection(),
      ratio: row.ratio_pct === '' || row.ratio_pct === null || row.ratio_pct === undefined ? null : Number(row.ratio_pct) / 100,
      amount: Number(row.amount || 0),
      plan_date: row.plan_date || null
    }))
  return {
    category: form.value.category,
    name: form.value.name.trim(),
    amount: Number(form.value.amount || 0),
    amount_excl_tax: form.value.amount_excl_tax === null || form.value.amount_excl_tax === '' ? null : Number(form.value.amount_excl_tax),
    tax_rate: form.value.tax_rate === null || form.value.tax_rate === '' ? null : Number(form.value.tax_rate),
    currency: form.value.currency || 'CNY',
    original_no: (form.value.original_no || '').trim() || null,
    customer_id: customerId,
    vendor_id: vendorId,
    project_id: mainAllocation?.project_id || null,
    main_project_id: mainAllocation?.project_id || null,
    owner_user_id: form.value.owner_user_id || null,
    sign_date: form.value.sign_date || null,
    start_date: form.value.start_date || null,
    end_date: form.value.end_date || null,
    effective_date: form.value.effective_date || form.value.start_date || null,
    expiry_date: form.value.expiry_date || form.value.end_date || null,
    file_id: form.value.file_id || null,
    remark: form.value.remark || null,
    parties: buildParties(),
    projects: allocations,
    payment_plans: plans,
    submit: form.value.mode === 'SUBMIT',
    activate: form.value.mode === 'ACTIVATE'
  }
}

async function saveCreate() {
  try {
    await createRef.value.validate()
  } catch {
    return
  }
  const category = form.value.category
  if (category === 'SALE' && !form.value.customer_id) {
    ElMessage.warning('销售合同必须选择客户')
    return
  }
  if (category === 'PURCHASE' && !form.value.vendor_id) {
    ElMessage.warning('采购合同必须选择合格供应商')
    return
  }
  if (category === 'FRAMEWORK' && !form.value.customer_id && !form.value.vendor_id) {
    ElMessage.warning('框架协议必须至少关联一个客户或供应商')
    return
  }
  const startDate = form.value.start_date || form.value.effective_date
  const endDate = form.value.end_date || form.value.expiry_date
  if (startDate && endDate && endDate < startDate) {
    ElMessage.warning('合同结束日期不能早于开始日期')
    return
  }
  const plans = form.value.payment_plans
  if (plans.length && Math.abs(planTotal.value - Number(form.value.amount || 0)) > 0.01) {
    ElMessage.warning(`付款计划合计 ${money(planTotal.value)} 与合同金额 ${money(form.value.amount)} 不一致（容差 0.01）`)
    return
  }
  const allocationTotal = form.value.projects.reduce((sum, row) => sum + Number(row.amount_allocated || 0), 0)
  if (allocationTotal > Number(form.value.amount || 0) + 0.01) {
    ElMessage.warning('项目分摊金额合计不得超过合同金额')
    return
  }
  saving.value = true
  try {
    const data = await contractApi.create(buildPayload())
    ElMessage.success('合同已创建')
    createVisible.value = false
    await Promise.all([load(), loadRisks()])
    if (data?.id) router.push(`/contracts/${data.id}`)
  } finally {
    saving.value = false
  }
}

async function submitRow(row) {
  try {
    await ElMessageBox.confirm(`确认提交合同「${row.name}」审批吗？`, '提交审批', { type: 'warning' })
  } catch {
    return
  }
  await contractApi.submit(row.id)
  ElMessage.success('合同审批已提交')
  await Promise.all([load(), loadRisks()])
}

async function activate(row) {
  try {
    await ElMessageBox.confirm(`确认激活合同「${row.name}」进入执行中吗？`, '激活合同', { type: 'warning' })
  } catch {
    return
  }
  await contractApi.activate(row.id)
  ElMessage.success('合同已激活')
  await Promise.all([load(), loadRisks()])
}

async function terminate(row) {
  let reason = ''
  try {
    const result = await ElMessageBox.prompt('请输入终止原因（不少于 3 个字）', '终止合同', {
      type: 'warning',
      inputType: 'textarea',
      inputValidator: (value) => (value && value.trim().length >= 3 ? true : '请填写不少于 3 个字的原因')
    })
    reason = result.value
  } catch {
    return
  }
  await contractApi.status(row.id, { status: 'TERMINATED', reason: reason.trim() })
  ElMessage.success('合同已终止')
  await Promise.all([load(), loadRisks()])
}

async function voidContract(row) {
  let reason = ''
  try {
    const result = await ElMessageBox.prompt('请输入作废原因（不少于 3 个字）', '作废合同', {
      type: 'warning',
      inputType: 'textarea',
      inputValidator: (value) => (value && value.trim().length >= 3 ? true : '请填写不少于 3 个字的原因')
    })
    reason = result.value
  } catch {
    return
  }
  await contractApi.status(row.id, { status: 'CANCELED', reason: reason.trim() })
  ElMessage.success('合同已作废')
  await Promise.all([load(), loadRisks()])
}

async function exportContracts() {
  exporting.value = true
  try {
    const data = await contractApi.export(currentFilterParams(false))
    const items = data.items || []
    const header = ['合同编号', '原编号', '类别', '合同名称', '客户', '供应商', '关联项目', '合同金额', '币种', '签订日期', '开始日期', '结束日期', '状态', '用印', '负责人', '备注']
    const body = items.map((row) => [
      row.no,
      row.original_no || '',
      labelOf(CONTRACT_CATEGORIES, row.category),
      row.name,
      row.customer_name || '',
      row.vendor_name || '',
      projectLabel(row),
      row.amount ?? '',
      row.currency || '',
      row.sign_date || '',
      row.start_date || row.effective_date || '',
      row.end_date || row.expiry_date || '',
      labelOf(CONTRACT_STATUS, row.status),
      labelOf(SEAL_STATUS, row.seal_status || 'UNSEALED'),
      row.owner_name || '',
      row.remark || ''
    ])
    const esc = (value) => `"${String(value ?? '').replace(/"/g, '""')}"`
    const csv = [header.map(esc).join(','), ...body.map((row) => row.map(esc).join(','))].join('\r\n')
    saveBlob(new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8' }), `合同台账-${date(new Date())}.csv`)
    ElMessage.success(`已导出 ${items.length} 条合同记录`)
  } finally {
    exporting.value = false
  }
}

onMounted(async () => {
  await meta.ensure()
  await Promise.allSettled([load(), loadRisks()])
})
</script>
