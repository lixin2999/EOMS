<template>
  <div v-loading="loading" class="page">
    <div class="card">
      <div class="detail-hero">
        <div>
          <div class="tag-row" style="margin-bottom: 8px">
            <el-button link :icon="ArrowLeft" @click="$router.push('/customers')">返回客户列表</el-button>
            <span class="mono muted">{{ customer.code }}</span>
          </div>
          <h2>{{ customer.name }}</h2>
          <div class="sub">
            <span>负责人：{{ customer.owner_name || '未分配' }}</span>
            <span>行业：{{ customer.industry || '-' }}</span>
            <span>创建：{{ date(customer.created_at) }}</span>
            <span>最近跟进：{{ customer.last_follow_at ? datetime(customer.last_follow_at) : '-' }}</span>
          </div>
          <div class="tag-row" style="margin-top: 10px">
            <status-tag :value="customer.status" :labels="CUSTOMER_STATUS" />
            <span class="chip primary">{{ labelOf(CUSTOMER_LEVELS, customer.level) }}</span>
            <span class="chip">{{ labelOf(CUSTOMER_TYPES, customer.type) }}</span>
            <span v-for="tag in customer.tags || []" :key="tag" class="chip success">{{ tag }}</span>
            <span v-if="customer.pending_change_instance_id" class="chip warn">资料变更审批中</span>
          </div>
        </div>
        <div class="tag-row" style="justify-content: flex-end">
          <el-button v-if="canManage" :icon="Edit" @click="openEdit">编辑资料</el-button>
          <el-button v-if="canManage && customer.status !== 'BLACKLIST'" @click="openChange">发起变更</el-button>
          <el-button v-if="canManage && customer.status !== 'BLACKLIST'" @click="openHandover">客户交接</el-button>
          <el-button v-if="canBlacklist && customer.status === 'BLACKLIST'" type="success" plain @click="restore">解除黑名单</el-button>
          <el-button v-if="canBlacklist && customer.status !== 'BLACKLIST'" type="danger" plain @click="openBlacklist">加入黑名单</el-button>
          <el-button v-if="canManage && customer.status !== 'BLACKLIST' && customer.status !== 'DORMANT'" plain @click="deactivate">停用</el-button>
          <el-button v-if="canManage && customer.owner_user_id && customer.status !== 'BLACKLIST'" plain @click="release">释放公海</el-button>
        </div>
      </div>
    </div>

    <div class="stat-grid" style="margin-top: 16px">
      <div class="stat-card">
        <div class="stat-label">信用额度</div>
        <div class="stat-value small"><money-text :value="credit.credit_limit" symbol /></div>
        <div class="stat-foot">已用 <money-text :value="credit.receivable_balance" short /> · 可用 <money-text :value="credit.available" short /></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">逾期应收</div>
        <div class="stat-value small" :style="{ color: Number(credit.overdue_amount || 0) > 0 ? '#dc2626' : undefined }">
          <money-text :value="credit.overdue_amount" symbol />
        </div>
        <div class="stat-foot">最长逾期 {{ credit.overdue_days || 0 }} 天 · 风险 {{ labelOf(RISK_LABELS, credit.risk_level) }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">累计营收 / 收款</div>
        <div class="stat-value small"><money-text :value="overview.revenue_total" short /></div>
        <div class="stat-foot">累计收款 <money-text :value="overview.receipt_total" short /></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">累计合同额</div>
        <div class="stat-value small"><money-text :value="overview.contract_amount_total" symbol /></div>
        <div class="stat-foot">合同 {{ (overview.contracts || []).length }} 份 · 项目 {{ (overview.projects || []).length }} 个</div>
      </div>
    </div>

    <div class="card tabs-card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="360° 概览" name="overview">
          <div class="split-2">
            <div>
              <div class="section-title" style="margin-top: 0">跟进统计</div>
              <div class="info-grid">
                <div class="info-item"><span class="label">跟进总数</span><span class="value">{{ followStats.total || 0 }}</span></div>
                <div class="info-item"><span class="label">待跟进超期</span><span class="value">{{ followStats.overdue_next_follow || 0 }}</span></div>
                <div class="info-item">
                  <span class="label">按方式</span>
                  <span class="value">
                    <template v-if="Object.keys(followStats.by_way || {}).length">
                      <span v-for="(count, way) in followStats.by_way" :key="way" class="chip" style="margin: 0 6px 4px 0">
                        {{ labelOf(FOLLOW_WAYS, way) }} {{ count }}
                      </span>
                    </template>
                    <template v-else>-</template>
                  </span>
                </div>
                <div class="info-item"><span class="label">投诉 / 未闭环</span><span class="value">{{ (overview.complaints || []).length }} / {{ overview.open_complaints || 0 }}</span></div>
                <div class="info-item">
                  <span class="label">满意度均值</span>
                  <span class="value">{{ overview.satisfaction_avg ? Number(overview.satisfaction_avg).toFixed(2) : '-' }}</span>
                </div>
                <div class="info-item"><span class="label">联系人</span><span class="value">{{ contacts.length }} 人</span></div>
              </div>
              <div class="section-title">最近跟进</div>
              <div v-if="(overview.follows || []).length">
                <div v-for="item in overview.follows" :key="item.id" class="card" style="margin: 0 0 8px; padding: 10px 12px">
                  <div style="display: flex; justify-content: space-between; gap: 8px">
                    <strong>{{ labelOf(FOLLOW_WAYS, item.way) }} · {{ datetime(item.follow_at) }}</strong>
                    <span class="muted">{{ item.owner_name || '' }}</span>
                  </div>
                  <div style="margin-top: 6px">{{ item.content }}</div>
                  <div v-if="item.next_follow_at" class="muted" style="font-size: 12px; margin-top: 4px">
                    下次跟进：{{ datetime(item.next_follow_at) }}
                  </div>
                </div>
              </div>
              <div v-else class="empty">暂无跟进记录</div>
            </div>
            <div>
              <div class="section-title" style="margin-top: 0">关联项目</div>
              <el-table :data="overview.projects || []" size="small" border>
                <el-table-column prop="no" label="项目编号" width="140" class-name="mono" />
                <el-table-column prop="name" label="项目名称" min-width="180" show-overflow-tooltip>
                  <template #default="{ row }">
                    <el-link type="primary" :underline="false" @click="$router.push(`/projects/${row.id}`)">{{ row.name }}</el-link>
                  </template>
                </el-table-column>
                <el-table-column label="状态" width="100">
                  <template #default="{ row }"><status-tag :value="row.status" /></template>
                </el-table-column>
              </el-table>
              <div class="section-title">最近合同</div>
              <el-table :data="overview.contracts || []" size="small" border>
                <el-table-column prop="no" label="合同编号" width="140" class-name="mono" />
                <el-table-column prop="name" label="合同名称" min-width="180" show-overflow-tooltip>
                  <template #default="{ row }">
                    <el-link type="primary" :underline="false" @click="$router.push(`/contracts/${row.id}`)">{{ row.name }}</el-link>
                  </template>
                </el-table-column>
                <el-table-column label="金额" width="130" align="right">
                  <template #default="{ row }"><money-text :value="row.amount" short /></template>
                </el-table-column>
                <el-table-column label="状态" width="100">
                  <template #default="{ row }"><status-tag :value="row.status" :labels="CONTRACT_STATUS" /></template>
                </el-table-column>
              </el-table>
              <div class="section-title">应收余额</div>
              <el-table :data="overview.receivables || []" size="small" border>
                <el-table-column prop="no" label="应收单号" width="140" class-name="mono" />
                <el-table-column label="金额" width="130" align="right">
                  <template #default="{ row }"><money-text :value="row.amount" short /></template>
                </el-table-column>
                <el-table-column label="已收" width="130" align="right">
                  <template #default="{ row }"><money-text :value="row.received_amount" short /></template>
                </el-table-column>
                <el-table-column label="到期日" width="110">
                  <template #default="{ row }">{{ date(row.due_date) }}</template>
                </el-table-column>
                <el-table-column label="状态" width="100">
                  <template #default="{ row }"><status-tag :value="row.status" :labels="RECEIVABLE_STATUS" /></template>
                </el-table-column>
              </el-table>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="档案信息" name="profile">
          <div class="split-2">
            <div>
              <div class="section-title" style="margin-top: 0">基本信息</div>
              <div class="info-grid">
                <div class="info-item"><span class="label">客户编号</span><span class="value mono">{{ customer.code }}</span></div>
                <div class="info-item"><span class="label">客户名称</span><span class="value">{{ customer.name }}</span></div>
                <div class="info-item"><span class="label">客户简称</span><span class="value">{{ customer.short_name || '-' }}</span></div>
                <div class="info-item"><span class="label">客户类型</span><span class="value">{{ labelOf(CUSTOMER_TYPES, customer.type) }}</span></div>
                <div class="info-item"><span class="label">客户等级</span><span class="value">{{ labelOf(CUSTOMER_LEVELS, customer.level) }}</span></div>
                <div class="info-item"><span class="label">客户状态</span><span class="value">{{ labelOf(CUSTOMER_STATUS, customer.status) }}</span></div>
                <div class="info-item"><span class="label">行业</span><span class="value">{{ customer.industry || '-' }}</span></div>
                <div class="info-item"><span class="label">规模</span><span class="value">{{ customer.scale || '-' }}</span></div>
                <div class="info-item"><span class="label">统一信用代码</span><span class="value mono">{{ customer.tax_no || '-' }}</span></div>
                <div class="info-item"><span class="label">来源</span><span class="value">{{ customer.source || '-' }}</span></div>
                <div class="info-item"><span class="label">负责人</span><span class="value">{{ customer.owner_name || '-' }}</span></div>
                <div class="info-item"><span class="label">信用额度</span><span class="value"><money-text :value="customer.credit_limit" /></span></div>
                <div class="info-item"><span class="label">账期(天)</span><span class="value">{{ customer.payment_term_days ?? '-' }}</span></div>
                <div class="info-item"><span class="label">电话</span><span class="value">{{ customer.phone || '-' }}</span></div>
                <div class="info-item"><span class="label">邮箱</span><span class="value">{{ customer.email || '-' }}</span></div>
                <div class="info-item"><span class="label">网站</span><span class="value">{{ customer.website || '-' }}</span></div>
                <div class="info-item"><span class="label">注册地址</span><span class="value">{{ customer.reg_address || '-' }}</span></div>
                <div class="info-item"><span class="label">联系地址</span><span class="value">{{ customer.address || '-' }}</span></div>
                <div class="info-item"><span class="label">版本号</span><span class="value">{{ customer.version }}</span></div>
              </div>
              <div class="section-title">客户简介</div>
              <div class="desc-block">{{ customer.intro || '暂无简介' }}</div>
            </div>
            <div>
              <div class="section-title" style="margin-top: 0">信用与应收</div>
              <div class="card" style="margin: 0">
                <el-descriptions :column="1" border size="small">
                  <el-descriptions-item label="信用额度"><money-text :value="credit.credit_limit" /></el-descriptions-item>
                  <el-descriptions-item label="应收余额"><money-text :value="credit.receivable_balance" /></el-descriptions-item>
                  <el-descriptions-item label="可用额度"><money-text :value="credit.available" colorize /></el-descriptions-item>
                  <el-descriptions-item label="是否超额">{{ credit.over_limit ? '已超额' : '未超额' }}</el-descriptions-item>
                  <el-descriptions-item label="逾期金额"><money-text :value="credit.overdue_amount" colorize /></el-descriptions-item>
                  <el-descriptions-item label="逾期天数">{{ credit.overdue_days || 0 }} 天</el-descriptions-item>
                  <el-descriptions-item label="风险等级">
                    <status-tag :value="credit.risk_level" :labels="RISK_LABELS" />
                  </el-descriptions-item>
                </el-descriptions>
              </div>
              <div class="section-title">标签</div>
              <div class="tag-row">
                <span v-for="tag in customer.tags || []" :key="tag" class="chip primary">{{ tag }}</span>
                <span v-if="!(customer.tags || []).length" class="muted">暂无标签</span>
              </div>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane :label="`联系人（${contacts.length}）`" name="contacts">
          <div class="toolbar">
            <span class="muted">联系人手机号与邮箱默认脱敏展示，查看明文将写入审计日志。</span>
            <div class="grow" />
            <el-button v-if="canPlain" @click="togglePlain">{{ plainVisible ? '隐藏明文' : '查看明文' }}</el-button>
            <el-button v-if="canManage" type="primary" :icon="Plus" @click="openContact()">新增联系人</el-button>
          </div>
          <el-table :data="contacts" size="small" border>
            <el-table-column prop="name" label="姓名" width="120" />
            <el-table-column prop="title" label="职务" width="130" />
            <el-table-column prop="phone" label="电话" width="150">
              <template #default="{ row }">{{ plainPhone(row) }}</template>
            </el-table-column>
            <el-table-column prop="email" label="邮箱" min-width="170">
              <template #default="{ row }">{{ plainEmail(row) }}</template>
            </el-table-column>
            <el-table-column prop="wechat" label="微信" width="120" />
            <el-table-column label="主联系人" width="90" align="center">
              <template #default="{ row }">
                <el-tag v-if="row.is_primary" size="small" type="success">是</el-tag>
                <span v-else>-</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }"><status-tag :value="row.status" /></template>
            </el-table-column>
            <el-table-column prop="remark" label="备注" min-width="150" show-overflow-tooltip />
            <el-table-column v-if="canManage" label="操作" width="130" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openContact(row)">编辑</el-button>
                <el-button link type="danger" @click="removeContact(row)">停用</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`跟进记录（${follows.length}）`" name="follows">
          <div class="toolbar">
            <span class="muted">跟进统计：共 {{ followStats.total || 0 }} 条，待跟进超期 {{ followStats.overdue_next_follow || 0 }} 条</span>
            <div class="grow" />
            <el-button v-if="canManage" type="primary" :icon="Plus" @click="openFollow">新增跟进</el-button>
          </div>
          <el-table :data="follows" size="small" border>
            <el-table-column label="跟进时间" width="160">
              <template #default="{ row }">{{ datetime(row.follow_at) }}</template>
            </el-table-column>
            <el-table-column label="方式" width="90">
              <template #default="{ row }">{{ labelOf(FOLLOW_WAYS, row.way) }}</template>
            </el-table-column>
            <el-table-column prop="content" label="跟进内容" min-width="250" show-overflow-tooltip />
            <el-table-column label="联系人" width="110">
              <template #default="{ row }">{{ contactName(row.contact_id) }}</template>
            </el-table-column>
            <el-table-column label="下次跟进" width="160">
              <template #default="{ row }">{{ row.next_follow_at ? datetime(row.next_follow_at) : '-' }}</template>
            </el-table-column>
            <el-table-column prop="owner_name" label="跟进人" width="100" />
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`合同（${contracts.length}）`" name="contracts">
          <div class="toolbar">
            <el-select v-model="contractFilter.category" placeholder="全部类别" clearable style="width: 140px" @change="loadContracts">
              <el-option v-for="(label, value) in CONTRACT_CATEGORIES" :key="value" :label="label" :value="value" />
            </el-select>
            <el-select v-model="contractFilter.status" placeholder="全部状态" clearable style="width: 140px" @change="loadContracts">
              <el-option v-for="(label, value) in CONTRACT_STATUS" :key="value" :label="label" :value="value" />
            </el-select>
            <div class="grow" />
            <el-button v-if="canContract" type="primary" :icon="Plus" @click="$router.push('/contracts')">前往合同中心</el-button>
          </div>
          <el-table :data="contracts" size="small" border>
            <el-table-column prop="no" label="合同编号" width="150" class-name="mono" />
            <el-table-column prop="name" label="合同名称" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">
                <el-link type="primary" :underline="false" @click="$router.push(`/contracts/${row.id}`)">{{ row.name }}</el-link>
              </template>
            </el-table-column>
            <el-table-column label="类别" width="110">
              <template #default="{ row }">{{ labelOf(CONTRACT_CATEGORIES, row.category) }}</template>
            </el-table-column>
            <el-table-column label="合同金额" width="150" align="right">
              <template #default="{ row }"><money-text :value="row.amount" symbol /></template>
            </el-table-column>
            <el-table-column label="有效期" width="190">
              <template #default="{ row }">{{ date(row.start_date) }} ~ {{ date(row.end_date) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }"><status-tag :value="row.status" :labels="CONTRACT_STATUS" /></template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="投诉与满意度" name="service">
          <div class="split-2">
            <div>
              <div class="toolbar">
                <span class="section-title" style="margin: 0">投诉记录</span>
                <div class="grow" />
                <el-button v-if="canManage" size="small" type="primary" :icon="Plus" @click="openComplaint">登记投诉</el-button>
              </div>
              <el-table :data="complaints" size="small" border>
                <el-table-column prop="title" label="标题" min-width="160" show-overflow-tooltip />
                <el-table-column label="级别" width="80">
                  <template #default="{ row }">{{ labelOf(PRIORITIES, row.level) }}</template>
                </el-table-column>
                <el-table-column label="状态" width="90">
                  <template #default="{ row }"><status-tag :value="row.status" :labels="COMPLAINT_STATUS" /></template>
                </el-table-column>
                <el-table-column prop="owner_name" label="处理人" width="90" />
                <el-table-column label="截止日期" width="105">
                  <template #default="{ row }">{{ date(row.due_date) }}</template>
                </el-table-column>
                <el-table-column prop="content" label="内容" min-width="180" show-overflow-tooltip />
                <el-table-column prop="solution" label="处理方案" min-width="160" show-overflow-tooltip />
                <el-table-column v-if="canManage" label="操作" width="90" fixed="right">
                  <template #default="{ row }">
                    <el-button v-if="row.status !== 'CLOSED'" link type="success" @click="closeComplaint(row)">闭环</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </div>
            <div>
              <div class="toolbar">
                <span class="section-title" style="margin: 0">满意度评价（均值 {{ overview.satisfaction_avg ? Number(overview.satisfaction_avg).toFixed(2) : '-' }}）</span>
                <div class="grow" />
                <el-button v-if="canManage" size="small" type="primary" :icon="Plus" @click="openSatisfaction">登记评价</el-button>
              </div>
              <el-table :data="satisfactions" size="small" border>
                <el-table-column label="评分" width="90" align="center">
                  <template #default="{ row }">{{ row.score }} 星</template>
                </el-table-column>
                <el-table-column prop="evaluator" label="评价人" width="120">
                  <template #default="{ row }">{{ row.evaluator || '-' }}</template>
                </el-table-column>
                <el-table-column label="关联项目" width="150">
                  <template #default="{ row }">{{ projectName(row.project_id) }}</template>
                </el-table-column>
                <el-table-column label="评价日期" width="110">
                  <template #default="{ row }">{{ date(row.eval_date) }}</template>
                </el-table-column>
                <el-table-column prop="comment" label="评价内容" min-width="180" show-overflow-tooltip />
              </el-table>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane :label="`交接与变更（${handovers.length}）`" name="handover">
          <div class="toolbar">
            <span class="muted">负责人变更必须通过交接审批；关键资料变更通过客户变更审批。</span>
            <div class="grow" />
            <el-button v-if="canManage && customer.status !== 'BLACKLIST'" @click="openHandover">发起交接</el-button>
            <el-button v-if="canManage && customer.status !== 'BLACKLIST'" @click="openChange">发起资料变更</el-button>
          </div>
          <el-table :data="handovers" size="small" border>
            <el-table-column prop="from_user_name" label="原负责人" width="130" />
            <el-table-column prop="to_user_name" label="接收人" width="130" />
            <el-table-column prop="reason" label="交接原因" min-width="220" show-overflow-tooltip />
            <el-table-column label="状态" width="100">
              <template #default="{ row }"><status-tag :value="row.status" :labels="HANDOVER_STATUS" /></template>
            </el-table-column>
            <el-table-column label="提交时间" width="160">
              <template #default="{ row }">{{ datetime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 编辑资料 -->
    <el-dialog v-model="editVisible" title="编辑客户资料" width="780px" :close-on-click-modal="false">
      <el-alert
        type="info"
        :closable="false"
        style="margin-bottom: 12px"
        title="名称、信用代码、类型、等级、信用额度、账期为关键字段，修改后需填写原因并提交审批；负责人变更请走交接流程。"
      />
      <el-form :model="editForm" label-width="100px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="客户名称"><el-input v-model="editForm.name" maxlength="128" /></el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户简称"><el-input v-model="editForm.short_name" maxlength="128" /></el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="客户类型">
              <el-select v-model="editForm.type" style="width: 100%">
                <el-option v-for="(label, value) in CUSTOMER_TYPES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="客户等级">
              <el-select v-model="editForm.level" style="width: 100%">
                <el-option v-for="(label, value) in CUSTOMER_LEVELS" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="统一信用代码"><el-input v-model="editForm.tax_no" maxlength="64" /></el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="信用额度">
              <el-input-number v-model="editForm.credit_limit" :min="0" :precision="2" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="账期(天)">
              <el-input-number v-model="editForm.payment_term_days" :min="0" :max="3650" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="联系电话"><el-input v-model="editForm.phone" maxlength="32" /></el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8"><el-form-item label="行业"><el-input v-model="editForm.industry" maxlength="64" /></el-form-item></el-col>
          <el-col :span="8"><el-form-item label="规模"><el-input v-model="editForm.scale" maxlength="32" /></el-form-item></el-col>
          <el-col :span="8"><el-form-item label="来源"><el-input v-model="editForm.source" maxlength="64" /></el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="邮箱"><el-input v-model="editForm.email" maxlength="128" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="网站"><el-input v-model="editForm.website" maxlength="255" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="注册地址"><el-input v-model="editForm.reg_address" maxlength="255" /></el-form-item>
        <el-form-item label="联系地址"><el-input v-model="editForm.address" maxlength="255" /></el-form-item>
        <el-form-item label="标签">
          <el-select v-model="editForm.tags" multiple filterable allow-create default-first-option style="width: 100%">
            <el-option v-for="tag in allTags" :key="tag.id" :label="tag.name" :value="tag.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="客户简介">
          <el-input v-model="editForm.intro" type="textarea" :rows="2" maxlength="2000" show-word-limit />
        </el-form-item>
        <el-form-item v-if="keyChanges.length" label="变更原因" required>
          <el-input v-model="editForm.change_reason" type="textarea" :rows="2" maxlength="500" placeholder="关键字段发生变更，请填写变更原因后提交审批" />
          <div class="form-tip">将提交审批的字段：{{ keyChangeLabels }}</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="editVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveEdit">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 发起资料变更 -->
    <el-dialog v-model="changeVisible" title="发起客户资料变更审批" width="620px" :close-on-click-modal="false">
      <el-form :model="changeForm" label-width="100px">
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="客户名称"><el-input v-model="changeForm.name" maxlength="128" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="统一信用代码"><el-input v-model="changeForm.tax_no" maxlength="64" /></el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="客户类型">
              <el-select v-model="changeForm.type" style="width: 100%">
                <el-option v-for="(label, value) in CUSTOMER_TYPES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户等级">
              <el-select v-model="changeForm.level" style="width: 100%">
                <el-option v-for="(label, value) in CUSTOMER_LEVELS" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="信用额度">
              <el-input-number v-model="changeForm.credit_limit" :min="0" :precision="2" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="账期(天)">
              <el-input-number v-model="changeForm.payment_term_days" :min="0" :max="3650" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="变更原因" required>
          <el-input v-model="changeForm.reason" type="textarea" :rows="3" maxlength="500" placeholder="不少于 2 个字" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="changeVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveChange">提交审批</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 交接 -->
    <el-dialog v-model="handoverVisible" title="发起客户交接" width="600px" :close-on-click-modal="false">
      <el-form :model="handoverForm" label-width="100px">
        <el-form-item label="当前负责人"><span>{{ customer.owner_name || '未分配' }}</span></el-form-item>
        <el-form-item label="接收人" required>
          <el-select v-model="handoverForm.to_user_id" filterable style="width: 100%">
            <el-option
              v-for="user in meta.userOptions"
              :key="user.id"
              :label="user.real_name || user.username"
              :value="user.id"
              :disabled="user.id === customer.owner_user_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="交接原因">
          <el-input v-model="handoverForm.reason" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
        <el-form-item label="交接说明">
          <el-input v-model="handoverForm.note" type="textarea" :rows="3" maxlength="1000" placeholder="补充交接事项、客户关系说明等" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="handoverVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveHandover">提交交接审批</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 联系人 -->
    <el-dialog v-model="contactVisible" :title="contactForm.id ? '编辑联系人' : '新增联系人'" width="560px" :close-on-click-modal="false">
      <el-form :model="contactForm" label-width="90px">
        <el-form-item label="姓名" required><el-input v-model="contactForm.name" maxlength="64" /></el-form-item>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="职务"><el-input v-model="contactForm.title" maxlength="64" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="微信"><el-input v-model="contactForm.wechat" maxlength="64" /></el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="电话"><el-input v-model="contactForm.phone" maxlength="32" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="邮箱"><el-input v-model="contactForm.email" maxlength="128" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="主联系人"><el-switch v-model="contactForm.is_primary" /></el-form-item>
        <el-form-item label="状态">
          <el-select v-model="contactForm.status" style="width: 100%">
            <el-option label="有效" value="ACTIVE" />
            <el-option label="停用" value="INACTIVE" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="contactForm.remark" type="textarea" :rows="2" maxlength="500" /></el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="contactVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveContact">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 跟进 -->
    <el-dialog v-model="followVisible" title="新增跟进记录" width="620px" :close-on-click-modal="false">
      <el-form :model="followForm" label-width="96px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="跟进方式">
              <el-select v-model="followForm.way" style="width: 100%">
                <el-option v-for="(label, value) in FOLLOW_WAYS" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="联系人">
              <el-select v-model="followForm.contact_id" filterable clearable style="width: 100%">
                <el-option v-for="contact in contacts" :key="contact.id" :label="`${contact.name}（${contact.title || '-'}）`" :value="contact.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="跟进时间">
              <el-date-picker v-model="followForm.follow_at" type="datetime" value-format="YYYY-MM-DDTHH:mm:ss" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="下次跟进">
              <el-date-picker v-model="followForm.next_follow_at" type="datetime" value-format="YYYY-MM-DDTHH:mm:ss" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="跟进内容" required>
          <el-input v-model="followForm.content" type="textarea" :rows="4" maxlength="2000" show-word-limit />
        </el-form-item>
        <el-form-item label="附件">
          <file-upload v-model="followForm.attachments" multiple biz-type="CUSTOMER_FOLLOW" :biz-id="customerId" label="上传附件" placeholder="可上传会议纪要、拜访照片等" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="followVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveFollow">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 投诉 -->
    <el-dialog v-model="complaintVisible" title="登记投诉" width="560px" :close-on-click-modal="false">
      <el-form :model="complaintForm" label-width="90px">
        <el-form-item label="标题" required><el-input v-model="complaintForm.title" maxlength="255" /></el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="级别">
              <el-select v-model="complaintForm.level" style="width: 100%">
                <el-option v-for="(label, value) in PRIORITIES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="截止日期">
              <el-date-picker v-model="complaintForm.due_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="处理人">
          <el-select v-model="complaintForm.owner_user_id" filterable clearable style="width: 100%">
            <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="投诉内容"><el-input v-model="complaintForm.content" type="textarea" :rows="3" maxlength="2000" /></el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="complaintVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveComplaint">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 满意度 -->
    <el-dialog v-model="satisfactionVisible" title="登记满意度评价" width="560px" :close-on-click-modal="false">
      <el-form :model="satisfactionForm" label-width="90px">
        <el-form-item label="评分" required>
          <el-rate v-model="satisfactionForm.score" :max="5" show-score style="margin-right: 10px" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="评价人"><el-input v-model="satisfactionForm.evaluator" maxlength="128" /></el-form-item></el-col>
          <el-col :span="12">
            <el-form-item label="评价日期">
              <el-date-picker v-model="satisfactionForm.eval_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="关联项目">
          <el-select v-model="satisfactionForm.project_id" filterable clearable style="width: 100%">
            <el-option v-for="project in meta.projectOptions" :key="project.id" :label="project.name" :value="project.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="评价内容"><el-input v-model="satisfactionForm.comment" type="textarea" :rows="3" maxlength="1000" /></el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="satisfactionVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveSatisfaction">保存</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Edit, Plus } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import { customerApi } from '@/api'
import FileUpload from '@/components/FileUpload.vue'
import MoneyText from '@/components/MoneyText.vue'
import StatusTag from '@/components/StatusTag.vue'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'
import { date, datetime, today } from '@/utils/format'
import {
  COMPLAINT_STATUS,
  CONTRACT_CATEGORIES,
  CONTRACT_STATUS,
  CUSTOMER_LEVELS,
  CUSTOMER_STATUS,
  CUSTOMER_TYPES,
  FOLLOW_WAYS,
  HANDOVER_STATUS,
  PRIORITIES,
  RECEIVABLE_STATUS,
  labelOf
} from '@/utils/constants'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const meta = useMetaStore()
const customerId = computed(() => Number(route.params.id))

const RISK_LABELS = { LOW: '低', MEDIUM: '中', HIGH: '高' }
const KEY_FIELD_LABELS = {
  name: '客户名称',
  tax_no: '统一信用代码',
  type: '客户类型',
  level: '客户等级',
  credit_limit: '信用额度',
  payment_term_days: '账期'
}

const loading = ref(false)
const saving = ref(false)
const activeTab = ref('overview')

const customer = ref({})
const overview = ref({})
const credit = ref({})
const contacts = ref([])
const follows = ref([])
const followStats = ref({})
const contracts = ref([])
const contractFilter = ref({ category: '', status: '' })
const handovers = ref([])
const complaints = ref([])
const satisfactions = ref([])
const allTags = ref([])
const plainVisible = ref(false)
const plainContacts = ref({})

const canManage = computed(() => auth.can('customer:manage') || auth.can('customer:create'))
const canBlacklist = computed(() => auth.can('customer:blacklist'))
const canPlain = computed(() => auth.can('customer:contact:view_plain'))
const canContract = computed(() => auth.can('contract:view'))

const editVisible = ref(false)
const editForm = ref({})
const keyChanges = computed(() => {
  if (!editVisible.value) return []
  const original = customer.value || {}
  const current = editForm.value || {}
  const result = {}
  const normalize = (field, value) => {
    if (field === 'credit_limit' || field === 'payment_term_days') return value === null || value === undefined || value === '' ? null : Number(value)
    return value === null || value === undefined ? '' : String(value)
  }
  for (const field of Object.keys(KEY_FIELD_LABELS)) {
    if (field === 'type') {
      if (normalize(field, current[field]) !== normalize(field, original[field])) result[field] = current[field]
      continue
    }
    if (field === 'credit_limit' || field === 'payment_term_days') {
      const before = original[field] === null || original[field] === undefined ? 0 : Number(original[field])
      const after = current[field] === null || current[field] === undefined ? 0 : Number(current[field])
      if (before !== after) result[field] = after
      continue
    }
    if (normalize(field, current[field]) !== normalize(field, original[field])) result[field] = current[field]
  }
  return Object.entries(result).map(([field, value]) => ({ field, value }))
})
const keyChangeLabels = computed(() => keyChanges.value.map((item) => KEY_FIELD_LABELS[item.field]).join('、'))

const changeVisible = ref(false)
const changeForm = ref({})

const handoverVisible = ref(false)
const handoverForm = ref({})

const contactVisible = ref(false)
const contactForm = ref({})

const followVisible = ref(false)
const followForm = ref({})

const complaintVisible = ref(false)
const complaintForm = ref({})

const satisfactionVisible = ref(false)
const satisfactionForm = ref({})

function projectName(id) {
  if (!id) return '-'
  const project = (meta.projectOptions || []).find((item) => item.id === id)
  return project ? project.name : `项目 #${id}`
}

function contactName(id) {
  if (!id) return '-'
  const item = contacts.value.find((row) => row.id === id)
  return item ? item.name : `联系人 #${id}`
}

function plainPhone(row) {
  if (plainVisible.value && plainContacts.value[row.id]) return plainContacts.value[row.id].phone || '-'
  return row.phone || '-'
}

function plainEmail(row) {
  if (plainVisible.value && plainContacts.value[row.id]) return plainContacts.value[row.id].email || '-'
  return row.email || '-'
}

async function load() {
  loading.value = true
  try {
    const [detailRes, overviewRes, contactsRes, followsRes, statsRes, contractsRes, handoversRes, complaintsRes, satRes, tagsRes] =
      await Promise.allSettled([
        customerApi.detail(customerId.value),
        customerApi.overview(customerId.value),
        customerApi.contacts(customerId.value),
        customerApi.follows(customerId.value),
        customerApi.followStats({ customer_id: customerId.value }),
        customerApi.contracts(customerId.value, {
          page: 1,
          page_size: 100,
          ...(contractFilter.value.category ? { category: contractFilter.value.category } : {}),
          ...(contractFilter.value.status ? { status: contractFilter.value.status } : {})
        }),
        customerApi.handovers(customerId.value),
        customerApi.complaints(customerId.value),
        customerApi.satisfactions(customerId.value),
        customerApi.tags()
      ])
    if (detailRes.status === 'fulfilled') {
      customer.value = detailRes.value || {}
      credit.value = detailRes.value?.credit || {}
    }
    if (overviewRes.status === 'fulfilled') {
      const value = overviewRes.value || {}
      overview.value = value
      if (value.credit) credit.value = value.credit
      if (value.follow_stats) followStats.value = value.follow_stats
    }
    if (contactsRes.status === 'fulfilled') contacts.value = contactsRes.value || []
    if (followsRes.status === 'fulfilled') follows.value = followsRes.value || []
    if (statsRes.status === 'fulfilled' && statsRes.value) followStats.value = statsRes.value
    if (contractsRes.status === 'fulfilled') contracts.value = contractsRes.value?.items || []
    if (handoversRes.status === 'fulfilled') handovers.value = handoversRes.value || []
    if (complaintsRes.status === 'fulfilled') complaints.value = complaintsRes.value || []
    if (satRes.status === 'fulfilled') satisfactions.value = satRes.value || []
    if (tagsRes.status === 'fulfilled') allTags.value = tagsRes.value || []
  } finally {
    loading.value = false
  }
}

async function loadContracts() {
  try {
    const data = await customerApi.contracts(customerId.value, {
      page: 1,
      page_size: 100,
      ...(contractFilter.value.category ? { category: contractFilter.value.category } : {}),
      ...(contractFilter.value.status ? { status: contractFilter.value.status } : {})
    })
    contracts.value = data.items || []
  } catch {
    contracts.value = []
  }
}

/* ---------------------------------------------------------------- 编辑 */
function openEdit() {
  const value = customer.value || {}
  editForm.value = {
    name: value.name || '',
    short_name: value.short_name || '',
    type: value.type || 'ENTERPRISE',
    level: value.level || 'B',
    industry: value.industry || '',
    scale: value.scale || '',
    tax_no: value.tax_no || '',
    reg_address: value.reg_address || '',
    website: value.website || '',
    source: value.source || '',
    credit_limit: value.credit_limit === null || value.credit_limit === undefined ? 0 : Number(value.credit_limit),
    payment_term_days: value.payment_term_days === null || value.payment_term_days === undefined ? 0 : Number(value.payment_term_days),
    intro: value.intro || '',
    contact: value.contact || '',
    phone: value.phone || '',
    email: value.email || '',
    address: value.address || '',
    tags: [...(value.tags || [])],
    change_reason: ''
  }
  editVisible.value = true
}

async function saveEdit() {
  if (!editForm.value.name) {
    ElMessage.warning('请输入客户名称')
    return
  }
  const changes = keyChanges.value
  if (changes.length && (!editForm.value.change_reason || editForm.value.change_reason.trim().length < 2)) {
    ElMessage.warning('关键字段变更需填写不少于 2 个字的变更原因')
    return
  }
  saving.value = true
  try {
    const current = editForm.value
    const original = customer.value || {}
    const nonKeyKeys = [
      'short_name', 'industry', 'scale', 'reg_address', 'website', 'source',
      'intro', 'contact', 'phone', 'email', 'address'
    ]
    const nonKeyPayload = {}
    let nonKeyChanged = false
    for (const field of nonKeyKeys) {
      const before = original[field] === null || original[field] === undefined ? '' : String(original[field])
      const after = current[field] === null || current[field] === undefined ? '' : String(current[field])
      if (before !== after) {
        nonKeyPayload[field] = current[field] || null
        nonKeyChanged = true
      }
    }
    const oldTags = (original.tags || []).slice().sort().join('|')
    const newTags = (current.tags || []).slice().sort().join('|')
    if (oldTags !== newTags) {
      nonKeyPayload.tags = current.tags || []
      nonKeyChanged = true
    }
    if (nonKeyChanged) {
      nonKeyPayload.version = original.version
      await customerApi.update(customerId.value, nonKeyPayload)
      ElMessage.success('客户资料已更新')
    }
    if (changes.length) {
      const changePayload = {}
      for (const item of changes) changePayload[item.field] = item.value
      await customerApi.submitChange(customerId.value, {
        changes: changePayload,
        reason: current.change_reason.trim()
      })
      ElMessage.success('关键资料变更已提交审批')
    }
    editVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 变更 */
function openChange() {
  const value = customer.value || {}
  changeForm.value = {
    name: value.name || '',
    tax_no: value.tax_no || '',
    type: value.type || 'ENTERPRISE',
    level: value.level || 'B',
    credit_limit: value.credit_limit === null || value.credit_limit === undefined ? 0 : Number(value.credit_limit),
    payment_term_days: value.payment_term_days === null || value.payment_term_days === undefined ? 0 : Number(value.payment_term_days),
    reason: ''
  }
  changeVisible.value = true
}

async function saveChange() {
  if (!changeForm.value.reason || changeForm.value.reason.trim().length < 2) {
    ElMessage.warning('请填写不少于 2 个字的变更原因')
    return
  }
  const original = customer.value || {}
  const form = changeForm.value
  const changes = {}
  if (form.name !== (original.name || '')) changes.name = form.name
  if ((form.tax_no || '') !== (original.tax_no || '')) changes.tax_no = form.tax_no || null
  if (form.type !== (original.type || '')) changes.type = form.type
  if (form.level !== (original.level || '')) changes.level = form.level
  if (Number(form.credit_limit || 0) !== Number(original.credit_limit || 0)) changes.credit_limit = Number(form.credit_limit || 0)
  if (Number(form.payment_term_days || 0) !== Number(original.payment_term_days || 0)) changes.payment_term_days = Number(form.payment_term_days || 0)
  if (!Object.keys(changes).length) {
    ElMessage.warning('请至少修改一个关键字段')
    return
  }
  saving.value = true
  try {
    await customerApi.submitChange(customerId.value, { changes, reason: form.reason.trim() })
    ElMessage.success('变更审批已提交')
    changeVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 状态 */
async function deactivate() {
  try {
    await ElMessageBox.confirm('确认将该客户置为休眠（停用）吗？客户存在有效合同或在途项目时不允许停用。', '停用客户', { type: 'warning' })
  } catch {
    return
  }
  await customerApi.deactivate(customerId.value)
  ElMessage.success('客户已停用')
  await load()
}

async function release() {
  try {
    await ElMessageBox.confirm('确认将该客户释放到公海吗？释放后负责人将清空。', '释放客户', { type: 'warning' })
  } catch {
    return
  }
  await customerApi.release(customerId.value)
  ElMessage.success('客户已释放到公海')
  await load()
}

function openBlacklist() {
  ElMessageBox.prompt('请输入加入黑名单的原因（不少于 3 个字），提交后需审批。', '申请加入黑名单', {
    type: 'warning',
    inputType: 'textarea',
    inputValidator: (value) => (value && value.trim().length >= 3 ? true : '请填写不少于 3 个字的原因')
  })
    .then(async ({ value }) => {
      await customerApi.blacklist(customerId.value, { reason: value.trim() })
      ElMessage.success('拉黑审批已提交')
      await load()
    })
    .catch(() => {})
}

async function restore() {
  try {
    await ElMessageBox.confirm('确认解除该客户的黑名单吗？', '解除黑名单', { type: 'warning' })
  } catch {
    return
  }
  await customerApi.restore(customerId.value)
  ElMessage.success('黑名单已解除')
  await load()
}

/* ---------------------------------------------------------------- 交接 */
function openHandover() {
  handoverForm.value = { to_user_id: null, reason: '', note: '' }
  handoverVisible.value = true
}

async function saveHandover() {
  if (!handoverForm.value.to_user_id) {
    ElMessage.warning('请选择接收人')
    return
  }
  saving.value = true
  try {
    await customerApi.handover(customerId.value, {
      to_user_id: handoverForm.value.to_user_id,
      reason: handoverForm.value.reason || '',
      handover: { note: handoverForm.value.note || '' }
    })
    ElMessage.success('交接审批已提交')
    handoverVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 联系人 */
function openContact(row) {
  if (row) {
    contactForm.value = {
      id: row.id,
      name: row.name || '',
      title: row.title || '',
      phone: '',
      email: '',
      wechat: row.wechat || '',
      is_primary: !!row.is_primary,
      status: row.status || 'ACTIVE',
      remark: row.remark || ''
    }
  } else {
    contactForm.value = {
      id: null,
      name: '',
      title: '',
      phone: '',
      email: '',
      wechat: '',
      is_primary: false,
      status: 'ACTIVE',
      remark: ''
    }
  }
  contactVisible.value = true
}

async function saveContact() {
  if (!contactForm.value.name) {
    ElMessage.warning('请输入联系人姓名')
    return
  }
  saving.value = true
  try {
    const form = contactForm.value
    const payload = {
      name: form.name,
      title: form.title || null,
      wechat: form.wechat || null,
      is_primary: !!form.is_primary,
      status: form.status,
      remark: form.remark || null
    }
    if (form.phone) payload.phone = form.phone
    if (form.email) payload.email = form.email
    if (form.id) {
      await customerApi.updateContact(form.id, payload)
    } else {
      payload.phone = payload.phone || ''
      payload.email = payload.email || ''
      await customerApi.addContact(customerId.value, payload)
    }
    ElMessage.success('联系人已保存')
    contactVisible.value = false
    plainContacts.value = {}
    plainVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function removeContact(row) {
  try {
    await ElMessageBox.confirm(`确认停用联系人「${row.name}」吗？`, '停用联系人', { type: 'warning' })
  } catch {
    return
  }
  await customerApi.deleteContact(row.id)
  ElMessage.success('联系人已停用')
  await load()
}

async function togglePlain() {
  if (plainVisible.value) {
    plainVisible.value = false
    return
  }
  try {
    const rows = (await customerApi.plainContacts(customerId.value)) || []
    const map = {}
    for (const row of rows) map[row.id] = row
    plainContacts.value = map
    plainVisible.value = true
  } catch {
    plainVisible.value = false
  }
}

/* ---------------------------------------------------------------- 跟进 */
function openFollow() {
  followForm.value = {
    contact_id: null,
    way: 'VISIT',
    content: '',
    follow_at: dayjs().format('YYYY-MM-DDTHH:mm:ss'),
    next_follow_at: '',
    attachments: []
  }
  followVisible.value = true
}

async function saveFollow() {
  if (!followForm.value.content || !followForm.value.content.trim()) {
    ElMessage.warning('请输入跟进内容')
    return
  }
  saving.value = true
  try {
    await customerApi.addFollow(customerId.value, {
      contact_id: followForm.value.contact_id || null,
      way: followForm.value.way,
      content: followForm.value.content.trim(),
      follow_at: followForm.value.follow_at || null,
      next_follow_at: followForm.value.next_follow_at || null,
      attachments: followForm.value.attachments || []
    })
    ElMessage.success('跟进记录已添加')
    followVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

/* ---------------------------------------------------------------- 投诉 / 满意度 */
function openComplaint() {
  complaintForm.value = {
    title: '',
    level: 'NORMAL',
    content: '',
    owner_user_id: auth.user?.id || null,
    due_date: ''
  }
  complaintVisible.value = true
}

async function saveComplaint() {
  if (!complaintForm.value.title) {
    ElMessage.warning('请输入投诉标题')
    return
  }
  saving.value = true
  try {
    await customerApi.addComplaint(customerId.value, {
      title: complaintForm.value.title,
      level: complaintForm.value.level,
      content: complaintForm.value.content || '',
      owner_user_id: complaintForm.value.owner_user_id || null,
      due_date: complaintForm.value.due_date || null
    })
    ElMessage.success('投诉已登记')
    complaintVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function closeComplaint(row) {
  let solution = ''
  try {
    const result = await ElMessageBox.prompt('请输入投诉处理方案（不少于 2 个字）', `投诉闭环：${row.title}`, {
      type: 'warning',
      inputType: 'textarea',
      inputValidator: (value) => (value && value.trim().length >= 2 ? true : '请填写不少于 2 个字的处理方案')
    })
    solution = result.value
  } catch {
    return
  }
  await customerApi.closeComplaint(row.id, { solution: solution.trim() })
  ElMessage.success('投诉已闭环')
  await load()
}

function openSatisfaction() {
  satisfactionForm.value = {
    score: 5,
    evaluator: '',
    project_id: null,
    eval_date: today(),
    comment: ''
  }
  satisfactionVisible.value = true
}

async function saveSatisfaction() {
  if (!satisfactionForm.value.score || satisfactionForm.value.score < 1) {
    ElMessage.warning('请选择评分')
    return
  }
  saving.value = true
  try {
    await customerApi.addSatisfaction(customerId.value, {
      score: Number(satisfactionForm.value.score),
      evaluator: satisfactionForm.value.evaluator || '',
      project_id: satisfactionForm.value.project_id || null,
      eval_date: satisfactionForm.value.eval_date || null,
      comment: satisfactionForm.value.comment || ''
    })
    ElMessage.success('满意度评价已登记')
    satisfactionVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await meta.ensure()
  await load()
})
</script>
