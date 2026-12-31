<template>
  <div v-loading="loading" class="page">
    <div class="card">
      <div class="detail-hero">
        <div>
          <div class="tag-row" style="margin-bottom: 8px">
            <el-button link :icon="ArrowLeft" @click="$router.push('/contracts')">返回合同中心</el-button>
            <span class="mono muted">{{ contract.no }}</span>
          </div>
          <h2>{{ contract.name }}</h2>
          <div class="sub">
            <span>类别：{{ labelOf(CONTRACT_CATEGORIES, contract.category) }}</span>
            <span>相对方：{{ counterpartyLabel }}</span>
            <span>项目：{{ contract.project_name || contract.main_project_name || '未关联项目' }}</span>
            <span>签订：{{ date(contract.sign_date) }}</span>
            <span>有效期：{{ date(contract.start_date || contract.effective_date) }} ~ {{ date(contract.end_date || contract.expiry_date) }}</span>
          </div>
          <div class="tag-row" style="margin-top: 10px">
            <status-tag :value="contract.status" :labels="CONTRACT_STATUS" />
            <span class="chip" :class="contract.seal_status === 'SEALED' ? 'success' : contract.seal_status === 'UNSEALED' ? '' : 'warn'">
              用印：{{ labelOf(SEAL_STATUS, contract.seal_status || 'UNSEALED') }}
            </span>
            <span class="chip">合同额 <money-text :value="contract.amount" short /></span>
            <span v-if="contract.vendor_id" class="chip success">已付比例 {{ rawPercent(contract.payment_ratio) }}</span>
            <span v-if="remainingDays < 0 && activeStatus" class="chip danger">已过期 {{ Math.abs(remainingDays) }} 天</span>
            <span v-else-if="remainingDays <= 45 && activeStatus" class="chip warn">剩余 {{ remainingDays }} 天到期</span>
            <span v-if="contract.instance_id" class="chip primary">审批实例 #{{ contract.instance_id }}</span>
          </div>
        </div>
        <div class="tag-row" style="justify-content: flex-end">
          <el-button v-if="canCreate && contract.status === 'DRAFT'" type="success" @click="submitContract">提交审批</el-button>
          <el-button v-if="canSeal && !terminal && contract.seal_status !== 'SEALED'" type="primary" plain @click="openSeal">用印登记</el-button>
          <el-button v-if="canManage && ['DRAFT', 'SIGNED'].includes(contract.status)" type="success" plain @click="activateContract">激活执行</el-button>
          <el-button v-if="canChange && ['SIGNED', 'EXECUTING'].includes(contract.status)" type="warning" @click="openChange">发起变更</el-button>
          <el-button v-if="canManage && ['ACTIVE', 'EXECUTING'].includes(contract.status)" type="warning" plain @click="changeStatus('EXPIRED')">标记到期</el-button>
          <el-button v-if="canManage && !terminal" type="danger" plain @click="terminate">终止合同</el-button>
          <el-button v-if="canManage && !terminal" type="danger" @click="voidContract">作废合同</el-button>
          <el-button v-if="canManage && !terminal" :icon="Edit" @click="openEdit">编辑</el-button>
          <el-button v-if="auth.can('finance:payment') && contract.vendor_id && !terminal" type="primary" :icon="Wallet" @click="openPayment">发起付款</el-button>
        </div>
      </div>
    </div>

    <div class="stat-grid" style="margin-top: 16px">
      <div class="stat-card">
        <div class="stat-label">合同金额</div>
        <div class="stat-value small"><money-text :value="contract.amount" symbol /></div>
        <div class="stat-foot">币种 {{ contract.currency || 'CNY' }} · 税率 {{ contract.tax_rate !== null && contract.tax_rate !== undefined ? rawPercent(Number(contract.tax_rate) * 100) : '-' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">已付款</div>
        <div class="stat-value small"><money-text :value="contract.paid_amount" symbol /></div>
        <div class="stat-foot">已付款比例 {{ rawPercent(contract.payment_ratio) }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">未付款</div>
        <div class="stat-value small"><money-text :value="contract.unpaid_amount" symbol /></div>
        <div class="stat-foot" :style="{ color: Number(contract.unpaid_amount || 0) < 0 ? '#dc2626' : undefined }">
          {{ Number(contract.unpaid_amount || 0) < 0 ? '已超合同金额' : '剩余可付款额度' }}
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-label">项目分摊</div>
        <div class="stat-value small"><money-text :value="contract.allocated_amount" symbol /></div>
        <div class="stat-foot">未分摊 <money-text :value="contract.unallocated_amount" short /> · 分摊项目 {{ (contract.projects || []).length }} 个</div>
      </div>
    </div>

    <div class="card tabs-card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="合同信息" name="info">
          <div class="split-2">
            <div>
              <div class="section-title" style="margin-top: 0">基本信息</div>
              <div class="info-grid">
                <div class="info-item"><span class="label">合同编号</span><span class="value mono">{{ contract.no }}</span></div>
                <div class="info-item"><span class="label">原合同编号</span><span class="value mono">{{ contract.original_no || '-' }}</span></div>
                <div class="info-item"><span class="label">合同类别</span><span class="value">{{ labelOf(CONTRACT_CATEGORIES, contract.category) }}</span></div>
                <div class="info-item"><span class="label">合同名称</span><span class="value">{{ contract.name }}</span></div>
                <div class="info-item"><span class="label">客户</span><span class="value">{{ contract.customer_name || '-' }}</span></div>
                <div class="info-item"><span class="label">供应商</span><span class="value">{{ contract.vendor_name || '-' }}</span></div>
                <div class="info-item"><span class="label">主项目</span><span class="value">{{ contract.main_project_name || '-' }}</span></div>
                <div class="info-item"><span class="label">关联项目</span><span class="value">{{ contract.project_name || '-' }}</span></div>
                <div class="info-item"><span class="label">合同金额</span><span class="value"><money-text :value="contract.amount" /></span></div>
                <div class="info-item"><span class="label">不含税金额</span><span class="value"><money-text :value="contract.amount_excl_tax" /></span></div>
                <div class="info-item"><span class="label">币种</span><span class="value">{{ contract.currency }}</span></div>
                <div class="info-item"><span class="label">税率</span><span class="value">{{ contract.tax_rate !== null && contract.tax_rate !== undefined ? rawPercent(Number(contract.tax_rate) * 100) : '-' }}</span></div>
                <div class="info-item"><span class="label">签订日期</span><span class="value">{{ date(contract.sign_date) }}</span></div>
                <div class="info-item"><span class="label">生效日期</span><span class="value">{{ date(contract.effective_date || contract.start_date) }}</span></div>
                <div class="info-item"><span class="label">到期日期</span><span class="value">{{ date(contract.expiry_date || contract.end_date) }}</span></div>
                <div class="info-item"><span class="label">开始日期</span><span class="value">{{ date(contract.start_date) }}</span></div>
                <div class="info-item"><span class="label">结束日期</span><span class="value">{{ date(contract.end_date) }}</span></div>
                <div class="info-item"><span class="label">合同状态</span><span class="value">{{ labelOf(CONTRACT_STATUS, contract.status) }}</span></div>
                <div class="info-item"><span class="label">用印状态</span><span class="value">{{ labelOf(SEAL_STATUS, contract.seal_status || 'UNSEALED') }}</span></div>
                <div class="info-item"><span class="label">用印时间</span><span class="value">{{ contract.sealed_at ? datetime(contract.sealed_at) : '-' }}</span></div>
                <div class="info-item"><span class="label">负责人</span><span class="value">{{ contract.owner_name || '-' }}</span></div>
                <div class="info-item"><span class="label">创建时间</span><span class="value">{{ datetime(contract.created_at) }}</span></div>
                <div class="info-item"><span class="label">版本号</span><span class="value">{{ contract.version }}</span></div>
              </div>
              <div class="section-title">合同备注</div>
              <div class="desc-block">{{ contract.remark || '暂无备注' }}</div>

              <div class="section-title">合同相对方</div>
              <el-table :data="partyRows" size="small" border>
                <el-table-column label="类型" width="90">
                  <template #default="{ row }">{{ labelOf(PARTY_TYPES, row.party_type) }}</template>
                </el-table-column>
                <el-table-column label="名称" min-width="180" show-overflow-tooltip>
                  <template #default="{ row }">{{ partyName(row) }}</template>
                </el-table-column>
                <el-table-column label="角色" width="80">
                  <template #default="{ row }">{{ labelOf(PARTY_ROLES, row.role) }}</template>
                </el-table-column>
                <el-table-column label="主相对方" width="86" align="center">
                  <template #default="{ row }">
                    <span v-if="row.is_main" class="chip success">是</span>
                    <span v-else class="muted">-</span>
                  </template>
                </el-table-column>
                <el-table-column label="联系人快照" min-width="170">
                  <template #default="{ row }">{{ contactText(row.contact_snapshot) }}</template>
                </el-table-column>
              </el-table>
            </div>
            <div>
              <div class="section-title" style="margin-top: 0">合同文本</div>
              <div class="card" style="margin: 0">
                <div v-if="contract.file?.id" class="tag-row">
                  <el-link type="primary" :underline="false" @click="downloadFile(contract.file)">{{ contract.file.name }}</el-link>
                  <span class="muted">{{ fileSize(contract.file.size) }}</span>
                </div>
                <div v-else class="empty">未上传合同文本</div>
              </div>
              <div class="section-title">付款进度</div>
              <div class="card" style="margin: 0">
                <div style="display: flex; justify-content: space-between; margin-bottom: 8px">
                  <strong>已付 / 合同额</strong>
                  <span>{{ rawPercent(contract.payment_ratio) }}</span>
                </div>
                <el-progress
                  :percentage="Math.min(Number(contract.payment_ratio || 0), 100)"
                  :stroke-width="10"
                  :status="Number(contract.payment_ratio || 0) > 100 ? 'exception' : undefined"
                />
                <el-descriptions :column="1" border size="small" style="margin-top: 16px">
                  <el-descriptions-item label="合同金额"><money-text :value="contract.amount" /></el-descriptions-item>
                  <el-descriptions-item label="累计已付"><money-text :value="contract.paid_amount" /></el-descriptions-item>
                  <el-descriptions-item label="未付金额"><money-text :value="contract.unpaid_amount" colorize /></el-descriptions-item>
                  <el-descriptions-item label="付款条款">{{ (contract.pay_terms_json || []).length }} 个节点</el-descriptions-item>
                  <el-descriptions-item label="付款计划">{{ (contract.payment_plans || []).length }} 期</el-descriptions-item>
                </el-descriptions>
              </div>
              <div class="section-title">待办提醒（{{ todos.length }}）</div>
              <div class="card" style="margin: 0">
                <div v-if="todos.length">
                  <div v-for="item in todos.slice(0, 5)" :key="item.id" class="risk-item" style="padding: 5px 0">
                    <span class="risk-dot" :class="item.status === 'DONE' ? 'level-LOW' : 'level-MEDIUM'" />
                    <div style="flex: 1; font-size: 13px">
                      {{ item.title }}
                      <div class="muted" style="font-size: 12px">到期 {{ date(item.due_date) }} · {{ item.status }}</div>
                    </div>
                  </div>
                </div>
                <div v-else class="empty">暂无待办提醒</div>
              </div>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane :label="`付款计划（${(contract.payment_plans || []).length}）`" name="plans">
          <el-table :data="contract.payment_plans || []" size="small" border>
            <el-table-column prop="seq" label="期次" width="70" align="center" />
            <el-table-column prop="name" label="节点名称" min-width="160" />
            <el-table-column label="方向" width="90">
              <template #default="{ row }">{{ labelOf(PAY_DIRECTIONS, row.direction) }}</template>
            </el-table-column>
            <el-table-column label="比例" width="110" align="right">
              <template #default="{ row }">{{ row.ratio !== null && row.ratio !== undefined ? rawPercent(Number(row.ratio) * 100) : '-' }}</template>
            </el-table-column>
            <el-table-column label="计划金额" width="160" align="right">
              <template #default="{ row }"><money-text :value="row.amount" /></template>
            </el-table-column>
            <el-table-column label="计划日期" width="120">
              <template #default="{ row }">{{ date(row.plan_date) }}</template>
            </el-table-column>
            <el-table-column label="已核销金额" width="150" align="right">
              <template #default="{ row }"><money-text :value="row.settled_amount" /></template>
            </el-table-column>
            <el-table-column label="实际日期" width="120">
              <template #default="{ row }">{{ date(row.actual_date) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="110">
              <template #default="{ row }"><status-tag :value="row.status" :labels="PLAN_STATUS" /></template>
            </el-table-column>
            <el-table-column label="里程碑" width="90" align="right">
              <template #default="{ row }">{{ row.milestone_id || '-' }}</template>
            </el-table-column>
          </el-table>
          <div v-if="!(contract.payment_plans || []).length" class="empty" style="padding: 30px 0">暂无付款计划</div>
        </el-tab-pane>

        <el-tab-pane :label="`项目分摊（${(contract.projects || []).length}）`" name="projects">
          <div class="toolbar">
            <span class="muted">
              已分摊 <strong>{{ money(contract.allocated_amount) }}</strong>，未分摊 <strong>{{ money(contract.unallocated_amount) }}</strong>。
            </span>
            <div class="grow" />
            <el-button v-if="canManage && !terminal" type="primary" size="small" :icon="Plus" @click="openProjectDialog">新增/调整分摊</el-button>
          </div>
          <el-table :data="contract.projects || []" size="small" border>
            <el-table-column prop="project_name" label="项目" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">{{ row.project_name || projectName(row.project_id) }}</template>
            </el-table-column>
            <el-table-column label="主项目" width="86" align="center">
              <template #default="{ row }">
                <span v-if="row.is_main" class="chip success">是</span>
                <span v-else class="muted">-</span>
              </template>
            </el-table-column>
            <el-table-column label="分摊金额" width="170" align="right">
              <template #default="{ row }"><money-text :value="row.amount_allocated" symbol /></template>
            </el-table-column>
            <el-table-column prop="remark" label="备注" min-width="200" show-overflow-tooltip />
          </el-table>
          <div v-if="!(contract.projects || []).length" class="empty" style="padding: 30px 0">暂无项目分摊</div>
        </el-tab-pane>

        <el-tab-pane :label="`附件（${(contract.attachments || []).length}）`" name="attachments">
          <div class="toolbar">
            <span class="muted">支持正本、副本、补充协议等版本化附件归档。</span>
            <div class="grow" />
            <el-button v-if="canManage && !terminal" type="primary" size="small" :icon="Plus" @click="openAttachmentDialog">上传附件</el-button>
          </div>
          <el-table :data="contract.attachments || []" size="small" border>
            <el-table-column prop="type" label="附件类型" width="120" />
            <el-table-column label="文件" min-width="240" show-overflow-tooltip>
              <template #default="{ row }">
                <el-link v-if="row.file?.id" type="primary" :underline="false" @click="downloadFile(row.file)">
                  {{ row.file.name }}
                </el-link>
                <span v-else class="muted">文件 #{{ row.file_id }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="version" label="版本" width="80" align="center" />
            <el-table-column prop="uploader_name" label="上传人" width="110" />
            <el-table-column label="上传时间" width="170">
              <template #default="{ row }">{{ datetime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
          <div v-if="!(contract.attachments || []).length" class="empty" style="padding: 30px 0">暂无附件</div>
        </el-tab-pane>

        <el-tab-pane :label="`变更记录（${(contract.changes || []).length}）`" name="changes">
          <div class="toolbar">
            <span class="muted">仅已签署或执行中的合同可发起变更；变更审批期间合同状态为「变更中」。</span>
            <div class="grow" />
            <el-button v-if="canChange && ['SIGNED', 'EXECUTING'].includes(contract.status)" type="warning" size="small" @click="openChange">发起变更</el-button>
          </div>
          <el-table :data="contract.changes || []" size="small" border>
            <el-table-column type="expand">
              <template #default="{ row }">
                <div class="split-2" style="padding: 4px 12px 10px">
                  <div>
                    <div class="section-title" style="margin-top: 0">变更前</div>
                    <pre class="desc-block mono" style="white-space: pre-wrap; margin: 0">{{ jsonText(row.before_json) }}</pre>
                  </div>
                  <div>
                    <div class="section-title" style="margin-top: 0">变更后</div>
                    <pre class="desc-block mono" style="white-space: pre-wrap; margin: 0">{{ jsonText(row.after_json) }}</pre>
                  </div>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="version_no" label="版本" width="74" align="center" />
            <el-table-column label="变更类型" width="110">
              <template #default="{ row }">{{ labelOf(CONTRACT_CHANGE_TYPES, row.type) }}</template>
            </el-table-column>
            <el-table-column prop="reason" label="变更原因" min-width="220" show-overflow-tooltip />
            <el-table-column label="状态" width="100">
              <template #default="{ row }"><status-tag :value="row.status" /></template>
            </el-table-column>
            <el-table-column label="生效日期" width="120">
              <template #default="{ row }">{{ date(row.effective_date) }}</template>
            </el-table-column>
            <el-table-column prop="applicant_name" label="申请人" width="100" />
            <el-table-column label="提交时间" width="170">
              <template #default="{ row }">{{ datetime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
          <div v-if="!(contract.changes || []).length" class="empty" style="padding: 30px 0">暂无变更记录</div>
        </el-tab-pane>

        <el-tab-pane :label="`付款记录（${(contract.payments || []).length}）`" name="payments">
          <div class="toolbar">
            <span class="muted">仅「已付款」记录计入合同已付金额与项目成本。</span>
            <div class="grow" />
            <el-button v-if="auth.can('finance:payment') && contract.vendor_id && !terminal" type="primary" :icon="Plus" @click="openPayment">发起付款</el-button>
          </div>
          <el-table :data="contract.payments || []" size="small" border>
            <el-table-column prop="no" label="付款单号" width="170" class-name="mono" />
            <el-table-column label="付款金额" width="150" align="right">
              <template #default="{ row }"><money-text :value="row.amount" /></template>
            </el-table-column>
            <el-table-column label="付款日期" width="120">
              <template #default="{ row }">{{ date(row.pay_date) }}</template>
            </el-table-column>
            <el-table-column label="付款方式" width="110">
              <template #default="{ row }">{{ labelOf(PAYMENT_METHODS, row.method) }}</template>
            </el-table-column>
            <el-table-column prop="account_code" label="成本科目" width="110" class-name="mono" />
            <el-table-column label="状态" width="100">
              <template #default="{ row }"><status-tag :value="row.status" /></template>
            </el-table-column>
            <el-table-column prop="remark" label="备注" min-width="180" show-overflow-tooltip />
            <el-table-column label="操作" width="130">
              <template #default="{ row }">
                <el-button v-if="row.status === 'PENDING' && auth.can('finance:payment')" link type="success" @click="payNow(row)">执行付款</el-button>
                <el-button v-if="row.status === 'PENDING' && auth.can('finance:payment')" link type="danger" @click="cancelPayment(row)">取消</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`付款条款（${(contract.pay_terms_json || []).length}）`" name="terms">
          <el-alert
            type="info"
            :closable="false"
            style="margin-bottom: 12px"
            title="付款条款为 V1.6 兼容数据；新合同统一使用付款计划（含款项方向、核销与计划状态）。"
          />
          <el-table :data="contract.pay_terms_json || []" size="small" border>
            <el-table-column label="节点名称" min-width="180">
              <template #default="{ row }">{{ row.name || row.phase || '-' }}</template>
            </el-table-column>
            <el-table-column label="比例" width="110" align="right">
              <template #default="{ row }">{{ row.ratio !== undefined ? `${Number(row.ratio || 0).toFixed(2)}%` : '-' }}</template>
            </el-table-column>
            <el-table-column label="节点金额" width="160" align="right">
              <template #default="{ row }"><money-text :value="row.amount" /></template>
            </el-table-column>
            <el-table-column label="约定付款日" width="130">
              <template #default="{ row }">{{ row.due_date ? date(row.due_date) : row.days ? `${row.days} 天内` : '-' }}</template>
            </el-table-column>
            <el-table-column prop="remark" label="备注" min-width="180" show-overflow-tooltip />
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`待办事项（${todos.length}）`" name="todos">
          <el-table :data="todos" size="small" border>
            <el-table-column label="类型" width="130">
              <template #default="{ row }">{{ TODO_TYPES[row.type] || row.type }}</template>
            </el-table-column>
            <el-table-column prop="title" label="待办内容" min-width="280" show-overflow-tooltip />
            <el-table-column label="到期日期" width="120">
              <template #default="{ row }">{{ date(row.due_date) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }"><status-tag :value="row.status" /></template>
            </el-table-column>
            <el-table-column label="已通知" width="90" align="center">
              <template #default="{ row }">{{ row.notified ? '是' : '否' }}</template>
            </el-table-column>
            <el-table-column label="创建时间" width="170">
              <template #default="{ row }">{{ datetime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
          <div v-if="!todos.length" class="empty" style="padding: 30px 0">暂无待办事项</div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 编辑合同 -->
    <el-dialog v-model="editVisible" title="编辑合同" width="800px" :close-on-click-modal="false">
      <el-alert
        v-if="!isDraft"
        type="info"
        :closable="false"
        style="margin-bottom: 12px"
        title="非草稿合同仅可编辑名称、原编号、负责人、合同文本、备注等非关键字段；金额、日期、相对方、项目分摊、付款计划等请通过合同变更流程处理。"
      />
      <el-form :model="editForm" label-width="104px">
        <el-row :gutter="12">
          <el-col :span="16">
            <el-form-item label="合同名称" required><el-input v-model="editForm.name" maxlength="255" /></el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="合同金额" required>
              <el-input-number v-model="editForm.amount" :min="0" :precision="2" controls-position="right" style="width: 100%" :disabled="!isDraft" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="原合同编号">
              <el-input v-model="editForm.original_no" maxlength="64" placeholder="旧系统合同编号（选填）" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="负责人">
              <el-select v-model="editForm.owner_user_id" filterable clearable style="width: 100%">
                <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="币种">
              <el-input v-model="editForm.currency" maxlength="8" :disabled="!isDraft" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row v-if="isDraft" :gutter="12">
          <el-col :span="12">
            <el-form-item label="关联项目">
              <el-select v-model="editForm.project_id" filterable clearable style="width: 100%">
                <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="合同文本">
              <file-upload v-model="editForm.file_id" biz-type="CONTRACT" :biz-id="contractId" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row v-else :gutter="12">
          <el-col :span="12">
            <el-form-item label="合同文本">
              <file-upload v-model="editForm.file_id" biz-type="CONTRACT" :biz-id="contractId" />
            </el-form-item>
          </el-col>
        </el-row>
        <template v-if="isDraft">
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="签订日期"><el-date-picker v-model="editForm.sign_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="开始日期"><el-date-picker v-model="editForm.start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="结束日期"><el-date-picker v-model="editForm.end_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="生效日期"><el-date-picker v-model="editForm.effective_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="到期日期"><el-date-picker v-model="editForm.expiry_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
          </el-row>
          <el-form-item label="付款条款">
            <div class="items-editor" style="width: 100%">
              <div class="toolbar" style="margin-bottom: 8px">
                <div class="grow" />
                <el-button size="small" :icon="Plus" @click="addEditTerm">添加条款</el-button>
              </div>
              <el-table v-if="editForm.pay_terms.length" :data="editForm.pay_terms" size="small" border>
                <el-table-column label="节点名称" min-width="150">
                  <template #default="{ row }"><el-input v-model="row.name" maxlength="64" /></template>
                </el-table-column>
                <el-table-column label="比例(%)" width="120">
                  <template #default="{ row }"><el-input-number v-model="row.ratio" :min="0" :max="100" :precision="2" controls-position="right" style="width: 100%" /></template>
                </el-table-column>
                <el-table-column label="节点金额" width="150">
                  <template #default="{ row }"><el-input-number v-model="row.amount" :min="0" :precision="2" controls-position="right" style="width: 100%" /></template>
                </el-table-column>
                <el-table-column label="约定付款日" width="150">
                  <template #default="{ row }"><el-date-picker v-model="row.due_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></template>
                </el-table-column>
                <el-table-column label="操作" width="66">
                  <template #default="{ $index }">
                    <el-button link type="danger" @click="editForm.pay_terms.splice($index, 1)">删除</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </el-form-item>
        </template>
        <el-form-item label="合同备注"><el-input v-model="editForm.remark" type="textarea" :rows="3" maxlength="1000" show-word-limit /></el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="editVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveEdit">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 用印登记 -->
    <el-dialog v-model="sealVisible" title="用印登记" width="520px" :close-on-click-modal="false">
      <el-form :model="sealForm" label-width="96px">
        <el-form-item label="用印状态" required>
          <el-select v-model="sealForm.seal_status" style="width: 100%">
            <el-option v-for="(label, value) in SEAL_STATUS" :key="value" :label="label" :value="value" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="sealForm.remark" type="textarea" :rows="3" maxlength="300" show-word-limit placeholder="如用印编号、份数等" />
        </el-form-item>
        <el-alert
          v-if="contract.status === 'SIGNED' && sealForm.seal_status === 'SEALED'"
          type="success"
          :closable="false"
          title="登记用印后合同将进入「执行中」，采购合同将自动生成应付账款。"
        />
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="sealVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveSeal">确认登记</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 发起合同变更 -->
    <el-dialog v-model="changeVisible" title="发起合同变更" width="700px" :close-on-click-modal="false" destroy-on-close>
      <el-form :model="changeForm" label-width="104px">
        <el-form-item label="变更类型" required>
          <el-radio-group v-model="changeForm.type">
            <el-radio v-for="(label, value) in CONTRACT_CHANGE_TYPES" :key="value" :value="value">{{ label }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <template v-if="changeForm.type === 'AMOUNT'">
          <el-form-item label="变更后金额" required>
            <el-input-number v-model="changeForm.amount" :min="0" :precision="2" :step="10000" controls-position="right" style="width: 100%" />
          </el-form-item>
        </template>
        <template v-else-if="changeForm.type === 'SCHEDULE'">
          <el-row :gutter="12">
            <el-col :span="12">
              <el-form-item label="开始日期"><el-date-picker v-model="changeForm.start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="结束日期"><el-date-picker v-model="changeForm.end_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="12">
              <el-form-item label="生效日期"><el-date-picker v-model="changeForm.effective_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="到期日期"><el-date-picker v-model="changeForm.expiry_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
            </el-col>
          </el-row>
          <div class="form-tip" style="margin: -6px 0 12px 104px">提交时以上日期字段将作为变更后内容；空白字段不会覆盖原值。</div>
        </template>
        <template v-else-if="changeForm.type === 'CLAUSE'">
          <el-form-item label="变更后名称">
            <el-input v-model="changeForm.name" maxlength="255" placeholder="留空则不修改名称" />
          </el-form-item>
          <el-form-item label="变更后备注">
            <el-input v-model="changeForm.remark" type="textarea" :rows="3" maxlength="1000" placeholder="填写条款变更内容或备注" />
          </el-form-item>
        </template>
        <el-alert v-else type="warning" :closable="false" style="margin-bottom: 12px" title="终止变更审批通过后，合同状态将变为「已终止」。" />
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="变更生效日">
              <el-date-picker v-model="changeForm.apply_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="处理方式">
              <el-radio-group v-model="changeForm.submit">
                <el-radio :value="true">提交审批</el-radio>
                <el-radio :value="false">立即生效</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="变更原因" required>
          <el-input v-model="changeForm.reason" type="textarea" :rows="3" maxlength="1000" show-word-limit placeholder="请填写变更原因（不少于 2 个字）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="changeVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveChange">提交变更</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 新增/调整项目分摊 -->
    <el-dialog v-model="projectVisible" title="新增/调整项目分摊" width="540px" :close-on-click-modal="false">
      <el-form :model="projectForm" label-width="100px">
        <el-form-item label="项目" required>
          <el-select v-model="projectForm.project_id" filterable style="width: 100%" placeholder="选择项目">
            <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="分摊金额" required>
          <el-input-number v-model="projectForm.amount_allocated" :min="0" :precision="2" :step="10000" controls-position="right" style="width: 100%" />
          <div class="form-tip">当前未分摊金额为 {{ money(contract.unallocated_amount) }}；分摊合计不得超过合同金额（容差 0.01）。</div>
        </el-form-item>
        <el-form-item label="设为主项目">
          <el-switch v-model="projectForm.is_main" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="projectForm.remark" maxlength="255" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="projectVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveProject">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 上传合同附件 -->
    <el-dialog v-model="attachmentVisible" title="上传合同附件" width="560px" :close-on-click-modal="false">
      <el-form :model="attachmentForm" label-width="96px">
        <el-form-item label="附件类型" required>
          <el-select v-model="attachmentForm.type" filterable allow-create style="width: 100%">
            <el-option label="正本" value="正本" />
            <el-option label="副本" value="副本" />
            <el-option label="补充协议" value="补充协议" />
            <el-option label="其他" value="其他" />
          </el-select>
        </el-form-item>
        <el-form-item label="附件文件" required>
          <file-upload v-model="attachmentForm.file_id" biz-type="CONTRACT_ATTACHMENT" :biz-id="contractId" label="上传附件" />
        </el-form-item>
        <el-form-item label="版本">
          <el-input-number v-model="attachmentForm.version" :min="1" :max="999" controls-position="right" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="attachmentVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveAttachment">保存附件</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- V1.6 兼容：发起付款 -->
    <el-dialog v-model="paymentVisible" title="发起合同付款" width="560px">
      <el-form :model="paymentForm" label-width="98px">
        <el-form-item label="关联项目" required>
          <el-select v-model="paymentForm.project_id" filterable style="width: 100%">
            <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="付款金额" required>
          <el-input-number v-model="paymentForm.amount" :min="0" :precision="2" :step="10000" controls-position="right" style="width: 100%" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="付款日期"><el-date-picker v-model="paymentForm.pay_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="付款方式">
              <el-select v-model="paymentForm.method" style="width: 100%">
                <el-option v-for="(label, value) in PAYMENT_METHODS" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="成本科目">
          <el-select v-model="paymentForm.account_code" clearable placeholder="按供应商分类自动匹配" style="width: 100%">
            <el-option v-for="account in meta.accountOptions" :key="account.code" :label="`${account.code} ${account.name}`" :value="account.code" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="paymentForm.remark" type="textarea" :rows="2" maxlength="1000" /></el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="paymentVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="savePayment">创建付款单</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Edit, Plus, Wallet } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import { contractApi, fileApi, financeApi } from '@/api'
import FileUpload from '@/components/FileUpload.vue'
import MoneyText from '@/components/MoneyText.vue'
import StatusTag from '@/components/StatusTag.vue'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'
import { date, datetime, money, rawPercent, today } from '@/utils/format'
import {
  CONTRACT_CATEGORIES,
  CONTRACT_CHANGE_TYPES,
  CONTRACT_STATUS,
  labelOf,
  PARTY_ROLES,
  PARTY_TYPES,
  PAY_DIRECTIONS,
  PAYMENT_METHODS,
  PLAN_STATUS,
  SEAL_STATUS
} from '@/utils/constants'
import { saveBlob } from '@/utils/download'

const TODO_TYPES = {
  EXPIRY: '合同到期',
  PAYMENT_PLAN: '付款计划'
}

const route = useRoute()
const auth = useAuthStore()
const meta = useMetaStore()
const contractId = computed(() => Number(route.params.id))

const loading = ref(false)
const saving = ref(false)
const activeTab = ref('info')
const contract = ref({})
const todos = ref([])

const canCreate = computed(() => auth.can(['contract:create', 'contract:manage']))
const canManage = computed(() => auth.can(['contract:manage', 'contract:create']))
const canSeal = computed(() => auth.can(['contract:seal', 'contract:manage']))
const canChange = computed(() => auth.can(['contract:change', 'contract:manage']))
const terminal = computed(() => ['TERMINATED', 'CANCELED', 'ARCHIVED'].includes(contract.value.status))
const activeStatus = computed(() => ['SIGNED', 'ACTIVE', 'EXECUTING'].includes(contract.value.status))

const counterpartyLabel = computed(() => {
  const names = [contract.value.customer_name, contract.value.vendor_name].filter(Boolean)
  return names.length ? names.join(' / ') : '-'
})

const partyRows = computed(() => {
  if ((contract.value.parties || []).length) return contract.value.parties
  const fallback = []
  if (contract.value.customer_name) {
    fallback.push({ party_type: 'CUSTOMER', name: contract.value.customer_name, role: 'PARTY_A', is_main: true, contact_snapshot: {} })
  }
  if (contract.value.vendor_name) {
    fallback.push({
      party_type: 'VENDOR',
      name: contract.value.vendor_name,
      role: contract.value.customer_name ? 'PARTY_B' : 'PARTY_A',
      is_main: !contract.value.customer_name,
      contact_snapshot: {}
    })
  }
  return fallback
})

const pendingPayments = computed(() => (contract.value.payments || []).filter((item) => item.status === 'PENDING').length)
const paidPayments = computed(() => (contract.value.payments || []).filter((item) => item.status === 'PAID').length)
const isDraft = computed(() => contract.value.status === 'DRAFT')
const remainingDays = computed(() => {
  const end = contract.value.end_date || contract.value.expiry_date
  if (!end) return 9999
  return dayjs(end).startOf('day').diff(dayjs().startOf('day'), 'day')
})

function partyName(row) {
  if (row.name) return row.name
  if (row.party_type === 'CUSTOMER') return contract.value.customer_name || '-'
  if (row.party_type === 'VENDOR') return contract.value.vendor_name || '-'
  return '-'
}

function contactText(contact) {
  if (!contact || typeof contact !== 'object') return '-'
  const values = Object.values(contact).filter((item) => item !== null && item !== undefined && item !== '')
  return values.length ? values.join(' / ') : '-'
}

function projectName(id) {
  if (!id) return '-'
  const project = (meta.projectOptions || []).find((item) => item.id === id)
  return project ? project.name : `项目 #${id}`
}

function jsonText(value) {
  if (!value || (typeof value === 'object' && !Object.keys(value).length)) return '-'
  return JSON.stringify(value, null, 2)
}

function fileSize(size) {
  const value = Number(size || 0)
  if (!value) return ''
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(2)} MB`
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${value} B`
}

async function load() {
  loading.value = true
  try {
    contract.value = await contractApi.detail(contractId.value)
  } finally {
    loading.value = false
  }
}

async function loadTodos() {
  try {
    todos.value = (await contractApi.todos(contractId.value, 100)) || []
  } catch {
    todos.value = []
  }
}

async function refreshAll() {
  await Promise.all([load(), loadTodos()])
}

/* ---------------------------------------------------------------- 状态流转 */
async function submitContract() {
  try {
    await ElMessageBox.confirm(`确认提交合同「${contract.value.name}」审批吗？`, '提交审批', { type: 'warning' })
  } catch {
    return
  }
  await contractApi.submit(contractId.value)
  ElMessage.success('合同审批已提交')
  await refreshAll()
}

async function activateContract() {
  try {
    await ElMessageBox.confirm('确认激活合同并进入执行中吗？采购合同将自动生成应付账款。', '激活合同', { type: 'warning' })
  } catch {
    return
  }
  await contractApi.activate(contractId.value)
  ElMessage.success('合同已激活')
  await refreshAll()
}

async function changeStatus(status) {
  const labels = { EXPIRED: '将合同标记为已到期' }
  try {
    await ElMessageBox.confirm(`确认${labels[status] || '更新合同状态'}吗？`, '合同状态', { type: 'warning' })
  } catch {
    return
  }
  await contractApi.status(contractId.value, { status })
  ElMessage.success('合同状态已更新')
  await refreshAll()
}

async function terminate() {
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
  await contractApi.status(contractId.value, { status: 'TERMINATED', reason: reason.trim() })
  ElMessage.success('合同已终止')
  await refreshAll()
}

async function voidContract() {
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
  await contractApi.status(contractId.value, { status: 'CANCELED', reason: reason.trim() })
  ElMessage.success('合同已作废')
  await refreshAll()
}

/* ---------------------------------------------------------------- 用印 */
const sealVisible = ref(false)
const sealForm = ref({ seal_status: 'SEALED', remark: '' })

function openSeal() {
  sealForm.value = { seal_status: 'SEALED', remark: '' }
  sealVisible.value = true
}

async function saveSeal() {
  if (!sealForm.value.seal_status) {
    ElMessage.warning('请选择用印状态')
    return
  }
  saving.value = true
  try {
    await contractApi.seal(contractId.value, {
      seal_status: sealForm.value.seal_status,
      remark: sealForm.value.remark || null
    })
    ElMessage.success('用印已登记')
    sealVisible.value = false
    await refreshAll()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 变更 */
const changeVisible = ref(false)
const changeForm = ref({})

function openChange() {
  changeForm.value = {
    type: 'CLAUSE',
    reason: '',
    apply_date: today(),
    submit: true,
    amount: Number(contract.value.amount || 0),
    name: contract.value.name || '',
    remark: contract.value.remark || '',
    start_date: contract.value.start_date || '',
    end_date: contract.value.end_date || '',
    effective_date: contract.value.effective_date || '',
    expiry_date: contract.value.expiry_date || ''
  }
  changeVisible.value = true
}

function buildChangeAfter() {
  const f = changeForm.value
  if (f.type === 'TERMINATE') return {}
  if (f.type === 'AMOUNT') return { amount: Number(f.amount || 0) }
  if (f.type === 'SCHEDULE') {
    const after = {}
    if (f.start_date) after.start_date = f.start_date
    if (f.end_date) after.end_date = f.end_date
    if (f.effective_date) after.effective_date = f.effective_date
    if (f.expiry_date) after.expiry_date = f.expiry_date
    return after
  }
  const after = {}
  if (f.name && f.name.trim() && f.name.trim() !== contract.value.name) after.name = f.name.trim()
  if ((f.remark || '') !== (contract.value.remark || '')) after.remark = f.remark || ''
  return after
}

async function saveChange() {
  const f = changeForm.value
  if (!f.reason || f.reason.trim().length < 2) {
    ElMessage.warning('请填写不少于 2 个字的变更原因')
    return
  }
  const after = buildChangeAfter()
  if (f.type !== 'TERMINATE' && !Object.keys(after).length) {
    ElMessage.warning('请填写需要变更的合同内容')
    return
  }
  const startDate = f.type === 'SCHEDULE' ? f.start_date : null
  const endDate = f.type === 'SCHEDULE' ? f.end_date : null
  if (startDate && endDate && endDate < startDate) {
    ElMessage.warning('结束日期不能早于开始日期')
    return
  }
  saving.value = true
  try {
    await contractApi.createChange(contractId.value, {
      type: f.type,
      after,
      reason: f.reason.trim(),
      effective_date: f.apply_date || null,
      submit: Boolean(f.submit)
    })
    ElMessage.success(f.submit ? '合同变更已提交审批' : '合同变更已生效')
    changeVisible.value = false
    await refreshAll()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 编辑 */
const editVisible = ref(false)
const editForm = ref({})

function openEdit() {
  editForm.value = {
    project_id: contract.value.project_id || null,
    name: contract.value.name || '',
    original_no: contract.value.original_no || '',
    amount: Number(contract.value.amount || 0),
    currency: contract.value.currency || 'CNY',
    owner_user_id: contract.value.owner_user_id || null,
    sign_date: contract.value.sign_date || '',
    start_date: contract.value.start_date || '',
    end_date: contract.value.end_date || '',
    effective_date: contract.value.effective_date || '',
    expiry_date: contract.value.expiry_date || '',
    file_id: contract.value.file_id || null,
    remark: contract.value.remark || '',
    version: contract.value.version,
    pay_terms: (contract.value.pay_terms_json || []).map((item) => ({
      name: item.name || item.phase || '',
      ratio: Number(item.ratio || 0),
      amount: Number(item.amount || 0),
      due_date: item.due_date || '',
      remark: item.remark || ''
    }))
  }
  editVisible.value = true
}

function addEditTerm() {
  editForm.value.pay_terms.push({ name: '', ratio: 0, amount: 0, due_date: '', remark: '' })
}

async function saveEdit() {
  const f = editForm.value
  if (!f.name || !f.name.trim()) {
    ElMessage.warning('请输入合同名称')
    return
  }
  const payload = {
    version: f.version,
    name: f.name.trim(),
    original_no: (f.original_no || '').trim() || null,
    owner_user_id: f.owner_user_id || null,
    file_id: f.file_id || null,
    remark: f.remark || ''
  }
  if (isDraft.value) {
    if (f.start_date && f.end_date && f.end_date < f.start_date) {
      ElMessage.warning('合同结束日期不能早于开始日期')
      return
    }
    Object.assign(payload, {
      amount: Number(f.amount || 0),
      currency: f.currency || 'CNY',
      sign_date: f.sign_date || null,
      start_date: f.start_date || null,
      end_date: f.end_date || null,
      effective_date: f.effective_date || null,
      expiry_date: f.expiry_date || null,
      project_id: f.project_id || null,
      pay_terms: f.pay_terms.map((item) => ({
        name: item.name || '付款节点',
        ratio: Number(item.ratio || 0),
        amount: Number(item.amount || 0),
        due_date: item.due_date || '',
        remark: item.remark || ''
      }))
    })
  }
  saving.value = true
  try {
    await contractApi.update(contractId.value, payload)
    ElMessage.success('合同已更新')
    editVisible.value = false
    await refreshAll()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 项目分摊 */
const projectVisible = ref(false)
const projectForm = ref({ project_id: null, amount_allocated: 0, is_main: false, remark: '' })

function openProjectDialog() {
  projectForm.value = { project_id: null, amount_allocated: 0, is_main: false, remark: '' }
  projectVisible.value = true
}

async function saveProject() {
  if (!projectForm.value.project_id) {
    ElMessage.warning('请选择项目')
    return
  }
  if (Number(projectForm.value.amount_allocated || 0) < 0) {
    ElMessage.warning('分摊金额不能为负数')
    return
  }
  saving.value = true
  try {
    await contractApi.addProject(contractId.value, {
      project_id: projectForm.value.project_id,
      amount_allocated: Number(projectForm.value.amount_allocated || 0),
      is_main: Boolean(projectForm.value.is_main),
      remark: projectForm.value.remark || null
    })
    ElMessage.success('项目分摊已保存')
    projectVisible.value = false
    await refreshAll()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 附件 */
const attachmentVisible = ref(false)
const attachmentForm = ref({ type: '正本', file_id: null, version: 1 })

function openAttachmentDialog() {
  attachmentForm.value = { type: '正本', file_id: null, version: 1 }
  attachmentVisible.value = true
}

async function saveAttachment() {
  if (!attachmentForm.value.file_id) {
    ElMessage.warning('请上传附件文件')
    return
  }
  saving.value = true
  try {
    await contractApi.addAttachment(contractId.value, {
      type: attachmentForm.value.type || '正本',
      file_id: attachmentForm.value.file_id,
      version: Number(attachmentForm.value.version || 1)
    })
    ElMessage.success('附件已上传')
    attachmentVisible.value = false
    await refreshAll()
  } finally {
    saving.value = false
  }
}

async function downloadFile(file) {
  const response = await fileApi.download(file.id)
  saveBlob(response, file.name || `contract-${contractId.value}`)
}

/* ---------------------------------------------------------------- V1.6 兼容付款 */
const paymentVisible = ref(false)
const paymentForm = ref({})

function openPayment() {
  paymentForm.value = {
    project_id: contract.value.project_id || contract.value.main_project_id || null,
    vendor_id: contract.value.vendor_id,
    contract_id: contractId.value,
    amount: Math.max(Number(contract.value.unpaid_amount || 0), 0),
    currency: contract.value.currency || 'CNY',
    pay_date: today(),
    method: 'BANK',
    account_code: '5401',
    remark: ''
  }
  paymentVisible.value = true
}

async function savePayment() {
  if (!paymentForm.value.project_id) {
    ElMessage.warning('请选择关联项目')
    return
  }
  if (!paymentForm.value.amount || Number(paymentForm.value.amount) <= 0) {
    ElMessage.warning('付款金额必须大于 0')
    return
  }
  saving.value = true
  try {
    await financeApi.createPayment(paymentForm.value)
    ElMessage.success('付款单已创建，请前往付款管理执行付款')
    paymentVisible.value = false
    await refreshAll()
  } finally {
    saving.value = false
  }
}

async function payNow(row) {
  try {
    await ElMessageBox.confirm(`确认执行付款「${row.no}」吗？执行后将写入项目成本。`, '执行付款', { type: 'warning' })
  } catch {
    return
  }
  await financeApi.payPayment(row.id, { pay_date: today() })
  ElMessage.success('付款已完成')
  await refreshAll()
}

async function cancelPayment(row) {
  try {
    await ElMessageBox.confirm(`确认取消付款单「${row.no}」吗？`, '取消付款', { type: 'warning' })
  } catch {
    return
  }
  await financeApi.cancelPayment(row.id)
  ElMessage.success('付款单已取消')
  await refreshAll()
}

onMounted(async () => {
  await meta.ensure()
  await refreshAll()
})
</script>
