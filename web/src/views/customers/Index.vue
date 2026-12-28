<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>客户管理（CRM）</h2>
        <p>客户档案、联系人、跟进记录、信用与公海管理；线索与商机统一沉淀到销售漏斗。</p>
      </div>
      <div class="tag-row">
        <el-button :icon="Download" :loading="exporting" @click="exportCustomers">导出客户</el-button>
        <el-button :icon="Collection" @click="openPool">客户公海</el-button>
        <el-button :icon="TrendCharts" @click="openPipeline">销售管线</el-button>
        <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openCreate">新建客户</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat-card">
        <div class="stat-label">客户总数</div>
        <div class="stat-value">{{ total }}</div>
        <div class="stat-foot">当前数据域内可见客户</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">当前页活跃客户</div>
        <div class="stat-value">{{ pageActive }}</div>
        <div class="stat-foot">状态为活跃的客户数</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">当前页无负责人</div>
        <div class="stat-value">{{ pageNoOwner }}</div>
        <div class="stat-foot">可释放至公海或认领</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">标签数</div>
        <div class="stat-value">{{ tags.length }}</div>
        <div class="stat-foot">客户标签库</div>
      </div>
    </div>

    <div class="card">
      <div class="toolbar">
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 130px" @change="reload">
          <el-option v-for="(label, value) in CUSTOMER_STATUS" :key="value" :label="label" :value="value" />
        </el-select>
        <el-select v-model="filters.level" placeholder="全部等级" clearable style="width: 130px" @change="reload">
          <el-option v-for="(label, value) in CUSTOMER_LEVELS" :key="value" :label="label" :value="value" />
        </el-select>
        <el-select v-model="filters.customer_type" placeholder="全部类型" clearable style="width: 130px" @change="reload">
          <el-option v-for="(label, value) in CUSTOMER_TYPES" :key="value" :label="label" :value="value" />
        </el-select>
        <el-select v-model="filters.owner_user_id" placeholder="全部负责人" clearable filterable style="width: 150px" @change="reload">
          <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
        </el-select>
        <el-select v-model="filters.tag" placeholder="全部标签" clearable style="width: 140px" @change="reload">
          <el-option v-for="tag in tags" :key="tag.id" :label="tag.name" :value="tag.name" />
        </el-select>
        <el-input
          v-model="filters.keyword"
          placeholder="客户名称 / 编号 / 简称"
          clearable
          :prefix-icon="Search"
          style="width: 220px"
          @keyup.enter="reload"
          @clear="reload"
        />
        <el-button :icon="Search" @click="reload">查询</el-button>
        <el-button :icon="Refresh" @click="reset">重置</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" @row-click="goDetail">
        <el-table-column prop="code" label="客户编号" width="150" class-name="mono" />
        <el-table-column prop="name" label="客户名称" min-width="210" show-overflow-tooltip>
          <template #default="{ row }"><el-link type="primary" :underline="false">{{ row.name }}</el-link></template>
        </el-table-column>
        <el-table-column label="类型" width="110">
          <template #default="{ row }">{{ labelOf(CUSTOMER_TYPES, row.type) }}</template>
        </el-table-column>
        <el-table-column label="等级" width="100">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ labelOf(CUSTOMER_LEVELS, row.level) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }"><status-tag :value="row.status" :labels="CUSTOMER_STATUS" /></template>
        </el-table-column>
        <el-table-column prop="industry" label="行业" width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.industry || '-' }}</template>
        </el-table-column>
        <el-table-column label="负责人" width="110">
          <template #default="{ row }">{{ row.owner_name || '未分配' }}</template>
        </el-table-column>
        <el-table-column label="标签" min-width="180">
          <template #default="{ row }">
            <div class="tag-row">
              <span v-for="tag in row.tags || []" :key="tag" class="chip">{{ tag }}</span>
              <span v-if="!(row.tags || []).length" class="muted">-</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="信用额度" width="140" align="right">
          <template #default="{ row }"><money-text :value="row.credit_limit" short /></template>
        </el-table-column>
        <el-table-column label="账期(天)" width="90" align="right">
          <template #default="{ row }">{{ row.payment_term_days ?? '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button link type="primary" @click.stop="goDetail(row)">详情</el-button>
              <el-button v-if="canManage && !row.owner_user_id" link type="success" @click.stop="claim(row)">认领</el-button>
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

    <!-- 新建客户 -->
    <el-dialog v-model="createVisible" title="新建客户" width="860px" :close-on-click-modal="false" destroy-on-close>
      <el-form ref="createRef" :model="form" :rules="rules" label-width="100px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="客户名称" prop="name">
              <el-input v-model="form.name" maxlength="128" placeholder="请输入客户全称" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户简称">
              <el-input v-model="form.short_name" maxlength="128" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="客户类型">
              <el-select v-model="form.type" style="width: 100%">
                <el-option v-for="(label, value) in CUSTOMER_TYPES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="客户等级">
              <el-select v-model="form.level" style="width: 100%">
                <el-option v-for="(label, value) in CUSTOMER_LEVELS" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="初始状态">
              <el-select v-model="form.status" style="width: 100%">
                <el-option label="活跃" value="ACTIVE" />
                <el-option label="线索" value="LEAD" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="负责人">
              <el-select v-model="form.owner_user_id" filterable clearable style="width: 100%" placeholder="默认当前用户">
                <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="所属部门">
              <el-select v-model="form.dept_id" filterable clearable style="width: 100%" placeholder="默认负责人部门">
                <el-option v-for="dept in meta.deptOptions" :key="dept.id" :label="dept.name" :value="dept.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="统一信用代码">
              <el-input v-model="form.tax_no" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="信用额度">
              <el-input-number v-model="form.credit_limit" :min="0" :precision="2" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="账期(天)">
              <el-input-number v-model="form.payment_term_days" :min="0" :max="3650" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="行业">
              <el-input v-model="form.industry" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="规模">
              <el-input v-model="form.scale" maxlength="32" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="来源">
              <el-input v-model="form.source" maxlength="64" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="联系电话">
              <el-input v-model="form.phone" maxlength="32" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="邮箱">
              <el-input v-model="form.email" maxlength="128" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="网站">
              <el-input v-model="form.website" maxlength="255" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="注册地址">
          <el-input v-model="form.reg_address" maxlength="255" />
        </el-form-item>
        <el-form-item label="联系地址">
          <el-input v-model="form.address" maxlength="255" />
        </el-form-item>
        <el-form-item label="标签">
          <el-select
            v-model="form.tags"
            multiple
            filterable
            allow-create
            default-first-option
            style="width: 100%"
            placeholder="选择或输入标签后回车"
          >
            <el-option v-for="tag in tags" :key="tag.id" :label="tag.name" :value="tag.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="客户简介">
          <el-input v-model="form.intro" type="textarea" :rows="2" maxlength="2000" show-word-limit />
        </el-form-item>
        <el-form-item label="查重">
          <el-button :loading="checking" @click="runDuplicateCheck">建档查重</el-button>
          <span class="muted" style="margin-left: 10px">按名称、统一社会信用代码、电话检查重复客户</span>
          <el-alert
            v-if="duplicates.length"
            type="warning"
            :closable="false"
            style="margin-top: 8px; width: 100%"
            :title="`发现 ${duplicates.length} 个相似客户，请确认是否重复`"
          >
            <div v-for="item in duplicates" :key="item.id" class="risk-item" style="padding: 4px 0">
              <span>{{ item.name }}（{{ item.code || item.id }}）· {{ item.reason || '相似' }}</span>
              <el-link type="primary" :underline="false" @click="$router.push(`/customers/${item.id}`)">查看</el-link>
            </div>
          </el-alert>
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="createVisible = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveCreate">创建客户</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 客户公海 -->
    <el-drawer v-model="poolVisible" title="客户公海" size="760px">
      <div class="toolbar">
        <el-input v-model="poolKeyword" placeholder="搜索公海客户" clearable style="width: 220px" @keyup.enter="loadPool" @clear="loadPool" />
        <el-button :icon="Search" @click="loadPool">查询</el-button>
      </div>
      <el-table v-loading="poolLoading" :data="poolRows" size="small" border>
        <el-table-column prop="code" label="编号" width="130" class-name="mono" />
        <el-table-column prop="name" label="客户名称" min-width="180" show-overflow-tooltip />
        <el-table-column label="等级" width="80">
          <template #default="{ row }">{{ labelOf(CUSTOMER_LEVELS, row.level) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }"><status-tag :value="row.status" :labels="CUSTOMER_STATUS" /></template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button v-if="canManage" link type="success" @click="claim(row)">认领</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="pager">
        <el-pagination
          v-model:current-page="poolPage"
          v-model:page-size="poolPageSize"
          :total="poolTotal"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          @size-change="loadPool"
          @current-change="loadPool"
        />
      </div>
    </el-drawer>

    <!-- 销售管线 -->
    <el-drawer v-model="pipelineVisible" title="销售管线" size="86%">
      <el-tabs v-model="pipelineTab" @tab-change="onPipelineTab">
        <el-tab-pane label="线索" name="leads">
          <div class="toolbar">
            <el-select v-model="leadFilters.stage" placeholder="全部阶段" clearable style="width: 140px" @change="loadLeads">
              <el-option v-for="(label, value) in OPPORTUNITY_STAGES" :key="value" :label="label" :value="value" />
            </el-select>
            <el-input v-model="leadFilters.keyword" placeholder="线索名称" clearable style="width: 200px" @keyup.enter="loadLeads" @clear="loadLeads" />
            <el-button :icon="Search" @click="loadLeads">查询</el-button>
            <div class="grow" />
            <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openLead()">新建线索</el-button>
          </div>
          <el-table v-loading="leadLoading" :data="leadRows" size="small" border>
            <el-table-column prop="name" label="线索名称" min-width="200" show-overflow-tooltip />
            <el-table-column label="客户" min-width="150">
              <template #default="{ row }">{{ row.customer_name || '-' }}</template>
            </el-table-column>
            <el-table-column prop="source" label="来源" width="110">
              <template #default="{ row }">{{ row.source || '-' }}</template>
            </el-table-column>
            <el-table-column label="阶段" width="110">
              <template #default="{ row }"><status-tag :value="row.stage" :labels="OPPORTUNITY_STAGES" /></template>
            </el-table-column>
            <el-table-column label="预估金额" width="140" align="right">
              <template #default="{ row }"><money-text :value="row.amount_est" short /></template>
            </el-table-column>
            <el-table-column label="预计成交" width="110">
              <template #default="{ row }">{{ date(row.expect_date) }}</template>
            </el-table-column>
            <el-table-column prop="owner_name" label="负责人" width="100" />
            <el-table-column label="操作" width="120">
              <template #default="{ row }">
                <el-button v-if="canManage" link type="primary" @click="openLead(row)">编辑阶段</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div class="pager">
            <el-pagination
              v-model:current-page="leadPage"
              v-model:page-size="leadPageSize"
              :total="leadTotal"
              layout="total, prev, pager, next"
              @current-change="loadLeads"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane label="商机" name="opportunities">
          <div class="toolbar">
            <el-select v-model="oppFilters.stage" placeholder="全部阶段" clearable style="width: 140px" @change="loadOpportunities">
              <el-option v-for="(label, value) in OPPORTUNITY_STAGES" :key="value" :label="label" :value="value" />
            </el-select>
            <el-input v-model="oppFilters.keyword" placeholder="商机名称" clearable style="width: 200px" @keyup.enter="loadOpportunities" @clear="loadOpportunities" />
            <el-button :icon="Search" @click="loadOpportunities">查询</el-button>
            <div class="grow" />
            <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openOpportunity()">新建商机</el-button>
          </div>
          <el-table v-loading="oppLoading" :data="oppRows" size="small" border>
            <el-table-column prop="name" label="商机名称" min-width="200" show-overflow-tooltip />
            <el-table-column label="客户" min-width="150">
              <template #default="{ row }">
                <el-link v-if="row.customer_id" type="primary" :underline="false" @click="$router.push(`/customers/${row.customer_id}`)">
                  {{ row.customer_name || `客户 #${row.customer_id}` }}
                </el-link>
                <span v-else>-</span>
              </template>
            </el-table-column>
            <el-table-column label="阶段" width="110">
              <template #default="{ row }"><status-tag :value="row.stage" :labels="OPPORTUNITY_STAGES" /></template>
            </el-table-column>
            <el-table-column label="预估金额" width="140" align="right">
              <template #default="{ row }"><money-text :value="row.amount_est" short /></template>
            </el-table-column>
            <el-table-column label="赢率" width="80" align="right">
              <template #default="{ row }">{{ Number(row.win_rate || 0) }}%</template>
            </el-table-column>
            <el-table-column label="预计成交" width="110">
              <template #default="{ row }">{{ date(row.expect_date) }}</template>
            </el-table-column>
            <el-table-column prop="owner_name" label="负责人" width="100" />
            <el-table-column label="操作" width="180">
              <template #default="{ row }">
                <el-button v-if="canManage" link type="primary" @click="openOpportunity(row)">编辑</el-button>
                <el-button v-if="canManage && !row.project_id" link type="success" @click="openConvert(row)">转立项</el-button>
                <span v-if="row.project_id" class="muted" style="font-size: 12px">已立项 #{{ row.project_id }}</span>
              </template>
            </el-table-column>
          </el-table>
          <div class="pager">
            <el-pagination
              v-model:current-page="oppPage"
              v-model:page-size="oppPageSize"
              :total="oppTotal"
              layout="total, prev, pager, next"
              @current-change="loadOpportunities"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane label="销售漏斗" name="funnel">
          <div class="stat-grid">
            <div class="stat-card">
              <div class="stat-label">线索总数</div>
              <div class="stat-value">{{ funnel.lead_total || 0 }}</div>
              <div class="stat-foot">全部线索</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">商机总数</div>
              <div class="stat-value">{{ funnel.opportunity_total || 0 }}</div>
              <div class="stat-foot">全部商机</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">赢单数量</div>
              <div class="stat-value">{{ funnel.won_count || 0 }}</div>
              <div class="stat-foot">赢单率 {{ rawPercent(Number(funnel.win_rate || 0) * 100) }}</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">赢单金额</div>
              <div class="stat-value small"><money-text :value="funnel.won_amount" symbol /></div>
              <div class="stat-foot">平均赢单周期 {{ funnel.avg_win_days || 0 }} 天</div>
            </div>
          </div>
          <el-table :data="funnelRows" size="small" border style="margin-top: 12px">
            <el-table-column label="阶段" min-width="140">
              <template #default="{ row }">{{ labelOf(OPPORTUNITY_STAGES, row.stage) }}</template>
            </el-table-column>
            <el-table-column prop="lead_count" label="线索数" width="100" align="right" />
            <el-table-column prop="opportunity_count" label="商机数" width="100" align="right" />
            <el-table-column label="商机金额" width="180" align="right">
              <template #default="{ row }"><money-text :value="row.amount" /></template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </el-drawer>

    <!-- 线索表单 -->
    <el-dialog v-model="leadVisible" :title="leadForm.id ? '编辑线索' : '新建线索'" width="620px" :close-on-click-modal="false">
      <el-form :model="leadForm" label-width="96px">
        <el-form-item label="线索名称" required><el-input v-model="leadForm.name" maxlength="255" /></el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="关联客户">
              <el-select v-model="leadForm.customer_id" filterable clearable style="width: 100%">
                <el-option v-for="customer in customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="来源"><el-input v-model="leadForm.source" maxlength="64" /></el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="阶段">
              <el-select v-model="leadForm.stage" style="width: 100%">
                <el-option v-for="(label, value) in OPPORTUNITY_STAGES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="预估金额">
              <el-input-number v-model="leadForm.amount_est" :min="0" :precision="2" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="负责人">
              <el-select v-model="leadForm.owner_user_id" filterable clearable style="width: 100%">
                <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="预计成交">
              <el-date-picker v-model="leadForm.expect_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item v-if="leadForm.id" label="输单原因">
          <el-input v-model="leadForm.lost_reason" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="leadVisible = false">取消</el-button>
          <el-button type="primary" :loading="pipelineSaving" @click="saveLead">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 商机表单 -->
    <el-dialog v-model="oppVisible" :title="oppForm.id ? '编辑商机' : '新建商机'" width="660px" :close-on-click-modal="false">
      <el-form :model="oppForm" label-width="96px">
        <el-form-item label="商机名称" required><el-input v-model="oppForm.name" maxlength="255" /></el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="关联客户">
              <el-select v-model="oppForm.customer_id" filterable clearable style="width: 100%">
                <el-option v-for="customer in customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="阶段">
              <el-select v-model="oppForm.stage" style="width: 100%">
                <el-option v-for="(label, value) in OPPORTUNITY_STAGES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="预估金额">
              <el-input-number v-model="oppForm.amount_est" :min="0" :precision="2" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="赢率(%)">
              <el-input-number v-model="oppForm.win_rate" :min="0" :max="100" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="预计成交">
              <el-date-picker v-model="oppForm.expect_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="负责人">
              <el-select v-model="oppForm.owner_user_id" filterable clearable style="width: 100%">
                <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="竞争对手"><el-input v-model="oppForm.competitor" maxlength="255" /></el-form-item>
          </el-col>
        </el-row>
        <el-form-item v-if="oppForm.id" label="输单原因">
          <el-input v-model="oppForm.lost_reason" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="oppVisible = false">取消</el-button>
          <el-button type="primary" :loading="pipelineSaving" @click="saveOpportunity">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 商机转立项 -->
    <el-dialog v-model="convertVisible" title="商机转立项" width="760px" :close-on-click-modal="false">
      <el-alert
        v-if="convertBrief.customer_name"
        type="info"
        :closable="false"
        style="margin-bottom: 12px"
        :title="`${convertBrief.customer_name} · 历史合同 ${moneyShort(convertBrief.historical_contract_amount)} · 历史项目 ${convertBrief.historical_projects || 0} 个`"
      />
      <el-form :model="convertForm" label-width="100px">
        <el-row :gutter="12">
          <el-col :span="14">
            <el-form-item label="项目名称" required><el-input v-model="convertForm.project_name" maxlength="255" /></el-form-item>
          </el-col>
          <el-col :span="10">
            <el-form-item label="项目类型">
              <el-select v-model="convertForm.type" style="width: 100%">
                <el-option v-for="(label, value) in PROJECT_TYPES" :key="value" :label="label" :value="value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="项目经理">
              <el-select v-model="convertForm.manager_id" filterable clearable style="width: 100%">
                <el-option v-for="user in meta.userOptions" :key="user.id" :label="user.real_name || user.username" :value="user.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="所属部门">
              <el-select v-model="convertForm.dept_id" filterable clearable style="width: 100%">
                <el-option v-for="dept in meta.deptOptions" :key="dept.id" :label="dept.name" :value="dept.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="计划开始">
              <el-date-picker v-model="convertForm.plan_start" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="计划结束">
              <el-date-picker v-model="convertForm.plan_end" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="预算金额">
              <el-input-number v-model="convertForm.budget_amount" :min="0" :precision="2" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="合同金额">
              <el-input-number v-model="convertForm.contract_amount" :min="0" :precision="2" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="项目描述">
          <el-input v-model="convertForm.description" type="textarea" :rows="3" maxlength="2000" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="convertVisible = false">取消</el-button>
          <el-button type="primary" :loading="pipelineSaving" @click="saveConvert">确认转立项</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Collection, Download, Plus, Refresh, Search, TrendCharts } from '@element-plus/icons-vue'
import { customerApi, iamApi } from '@/api'
import MoneyText from '@/components/MoneyText.vue'
import StatusTag from '@/components/StatusTag.vue'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'
import { date, moneyShort, rawPercent } from '@/utils/format'
import {
  CUSTOMER_LEVELS,
  CUSTOMER_STATUS,
  CUSTOMER_TYPES,
  OPPORTUNITY_STAGES,
  PROJECT_TYPES,
  labelOf
} from '@/utils/constants'
import { saveBlob } from '@/utils/download'

const router = useRouter()
const auth = useAuthStore()
const meta = useMetaStore()

const canCreate = computed(() => auth.can('customer:create'))
const canManage = computed(() => auth.can('customer:manage') || auth.can('customer:create'))

const loading = ref(false)
const exporting = ref(false)
const saving = ref(false)
const checking = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const filters = ref({
  status: '',
  level: '',
  customer_type: '',
  owner_user_id: null,
  tag: '',
  keyword: ''
})
const tags = ref([])

const createVisible = ref(false)
const createRef = ref()
const duplicates = ref([])
const form = ref(emptyForm())

const poolVisible = ref(false)
const poolLoading = ref(false)
const poolRows = ref([])
const poolTotal = ref(0)
const poolPage = ref(1)
const poolPageSize = ref(20)
const poolKeyword = ref('')

const pipelineVisible = ref(false)
const pipelineTab = ref('leads')
const pipelineSaving = ref(false)

const leadLoading = ref(false)
const leadRows = ref([])
const leadTotal = ref(0)
const leadPage = ref(1)
const leadPageSize = ref(10)
const leadFilters = ref({ stage: '', keyword: '' })
const leadVisible = ref(false)
const leadForm = ref({})

const oppLoading = ref(false)
const oppRows = ref([])
const oppTotal = ref(0)
const oppPage = ref(1)
const oppPageSize = ref(10)
const oppFilters = ref({ stage: '', keyword: '' })
const oppVisible = ref(false)
const oppForm = ref({})

const convertVisible = ref(false)
const convertForm = ref({})
const convertBrief = ref({})
const convertTarget = ref(null)

const funnel = ref({})

const customerOptions = computed(() => rows.value.map((item) => ({ id: item.id, name: item.name })))

const pageActive = computed(() => rows.value.filter((row) => row.status === 'ACTIVE').length)
const pageNoOwner = computed(() => rows.value.filter((row) => !row.owner_user_id).length)

const funnelRows = computed(() => {
  const result = []
  for (const stage of Object.keys(OPPORTUNITY_STAGES)) {
    result.push({
      stage,
      lead_count: Number((funnel.value.lead_by_stage || {})[stage] || 0),
      opportunity_count: Number((funnel.value.opportunity_by_stage || {})[stage]?.count || 0),
      amount: Number((funnel.value.opportunity_by_stage || {})[stage]?.amount || 0)
    })
  }
  return result
})

const rules = {
  name: [{ required: true, message: '请输入客户名称', trigger: 'blur' }]
}

function emptyForm() {
  return {
    name: '',
    short_name: '',
    type: 'ENTERPRISE',
    industry: '',
    scale: '',
    tax_no: '',
    reg_address: '',
    website: '',
    source: '',
    level: 'B',
    status: 'ACTIVE',
    owner_user_id: null,
    dept_id: null,
    credit_limit: null,
    payment_term_days: null,
    intro: '',
    contact: '',
    phone: '',
    email: '',
    address: '',
    tags: []
  }
}

function cleanParams(source) {
  const params = {}
  Object.entries(source).forEach(([key, value]) => {
    if (value !== '' && value !== null && value !== undefined) params[key] = value
  })
  return params
}

async function reload() {
  page.value = 1
  await load()
}

async function load() {
  loading.value = true
  try {
    const data = await customerApi.list({ page: page.value, page_size: pageSize.value, ...cleanParams(filters.value) })
    rows.value = data.items || []
    total.value = data.total || 0
  } finally {
    loading.value = false
  }
}

function reset() {
  filters.value = { status: '', level: '', customer_type: '', owner_user_id: null, tag: '', keyword: '' }
  reload()
}

async function loadTags() {
  try {
    tags.value = (await customerApi.tags()) || []
  } catch {
    tags.value = []
  }
}

function goDetail(row) {
  router.push(`/customers/${row.id}`)
}

function openCreate() {
  form.value = emptyForm()
  duplicates.value = []
  createVisible.value = true
}

async function runDuplicateCheck() {
  if (!form.value.name && !form.value.tax_no && !form.value.phone) {
    ElMessage.warning('请先填写客户名称、信用代码或电话')
    return
  }
  checking.value = true
  try {
    duplicates.value =
      (await customerApi.duplicateCheck({
        name: form.value.name || '',
        tax_no: form.value.tax_no || undefined,
        phone: form.value.phone || undefined,
        customer_type: form.value.type
      })) || []
  } finally {
    checking.value = false
  }
}

async function saveCreate() {
  try {
    await createRef.value.validate()
  } catch {
    return
  }
  if (!duplicates.value.length) {
    try {
      await runDuplicateCheck()
    } catch {
      /* 查重失败不阻塞创建 */
    }
  }
  if (duplicates.value.length) {
    try {
      await ElMessageBox.confirm(`发现 ${duplicates.value.length} 个相似客户，确认仍要创建吗？`, '客户查重', { type: 'warning' })
    } catch {
      return
    }
  }
  saving.value = true
  try {
    const payload = {
      ...form.value,
      short_name: form.value.short_name || null,
      industry: form.value.industry || null,
      scale: form.value.scale || null,
      tax_no: form.value.tax_no || null,
      reg_address: form.value.reg_address || null,
      website: form.value.website || null,
      source: form.value.source || null,
      owner_user_id: form.value.owner_user_id || null,
      dept_id: form.value.dept_id || null,
      credit_limit: form.value.credit_limit === null ? null : Number(form.value.credit_limit),
      payment_term_days: form.value.payment_term_days === null ? null : Number(form.value.payment_term_days),
      intro: form.value.intro || null,
      contact: form.value.contact || null,
      phone: form.value.phone || null,
      email: form.value.email || null,
      address: form.value.address || null,
      tags: form.value.tags || []
    }
    const data = await customerApi.create(payload)
    ElMessage.success('客户已创建')
    createVisible.value = false
    await Promise.all([load(), loadTags()])
    if (data?.id) router.push(`/customers/${data.id}`)
  } finally {
    saving.value = false
  }
}

async function exportCustomers() {
  exporting.value = true
  try {
    const params = cleanParams({
      status: filters.value.status,
      level: filters.value.level,
      tag: filters.value.tag,
      keyword: filters.value.keyword
    })
    const data = await customerApi.export(params)
    const items = data.items || []
    const header = ['客户编号', '客户名称', '类型', '等级', '状态', '行业', '负责人', '信用额度', '账期(天)', '联系电话', '标签']
    const body = items.map((row) => [
      row.code,
      row.name,
      labelOf(CUSTOMER_TYPES, row.type),
      labelOf(CUSTOMER_LEVELS, row.level),
      labelOf(CUSTOMER_STATUS, row.status),
      row.industry || '',
      row.owner_name || '',
      row.credit_limit ?? '',
      row.payment_term_days ?? '',
      row.phone || '',
      (row.tags || []).join(' / ')
    ])
    const esc = (value) => `"${String(value ?? '').replace(/"/g, '""')}"`
    const csv = [header.map(esc).join(','), ...body.map((row) => row.map(esc).join(','))].join('\r\n')
    saveBlob(new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8' }), `客户台账-${date(new Date())}.csv`)
    ElMessage.success(`已导出 ${items.length} 条客户记录`)
  } finally {
    exporting.value = false
  }
}

/* ---------------------------------------------------------------- 公海 */
async function openPool() {
  poolVisible.value = true
  poolPage.value = 1
  await loadPool()
}

async function loadPool() {
  poolLoading.value = true
  try {
    const data = await customerApi.pool({
      page: poolPage.value,
      page_size: poolPageSize.value,
      ...(poolKeyword.value ? { keyword: poolKeyword.value } : {})
    })
    poolRows.value = data.items || []
    poolTotal.value = data.total || 0
  } finally {
    poolLoading.value = false
  }
}

async function claim(row) {
  try {
    await ElMessageBox.confirm(`确认认领客户「${row.name}」吗？认领后您将成为该客户负责人。`, '客户认领', { type: 'warning' })
  } catch {
    return
  }
  await customerApi.claim(row.id)
  ElMessage.success('客户已认领')
  if (poolVisible.value) await loadPool()
  await load()
}

/* ---------------------------------------------------------------- 管线 */
async function openPipeline() {
  pipelineVisible.value = true
  await onPipelineTab(pipelineTab.value)
}

async function onPipelineTab(tab) {
  if (tab === 'leads') await loadLeads()
  if (tab === 'opportunities') await loadOpportunities()
  if (tab === 'funnel') await loadFunnel()
}

async function ensureCustomerOptions() {
  if (rows.value.length) return
  try {
    const data = await customerApi.list({ page: 1, page_size: 100 })
    rows.value = data.items || []
    total.value = data.total || 0
  } catch {
    /* ignore */
  }
}

async function loadLeads() {
  leadLoading.value = true
  try {
    const data = await customerApi.leads({
      page: leadPage.value,
      page_size: leadPageSize.value,
      ...cleanParams(leadFilters.value)
    })
    leadRows.value = data.items || []
    leadTotal.value = data.total || 0
  } finally {
    leadLoading.value = false
  }
}

async function loadOpportunities() {
  oppLoading.value = true
  try {
    const data = await customerApi.opportunities({
      page: oppPage.value,
      page_size: oppPageSize.value,
      ...cleanParams(oppFilters.value)
    })
    oppRows.value = data.items || []
    oppTotal.value = data.total || 0
  } finally {
    oppLoading.value = false
  }
}

async function loadFunnel() {
  funnel.value = (await customerApi.funnel()) || {}
}

function openLead(row) {
  if (row) {
    leadForm.value = {
      id: row.id,
      name: row.name,
      customer_id: row.customer_id || null,
      source: row.source || '',
      stage: row.stage,
      amount_est: Number(row.amount_est || 0),
      owner_user_id: row.owner_user_id || null,
      expect_date: row.expect_date || '',
      lost_reason: row.lost_reason || '',
      version: row.version
    }
  } else {
    leadForm.value = {
      id: null,
      name: '',
      customer_id: null,
      source: '',
      stage: 'NEW',
      amount_est: 0,
      owner_user_id: null,
      expect_date: '',
      lost_reason: '',
      version: undefined
    }
  }
  leadVisible.value = true
}

async function saveLead() {
  if (!leadForm.value.name) {
    ElMessage.warning('请输入线索名称')
    return
  }
  pipelineSaving.value = true
  try {
    if (leadForm.value.id) {
      await customerApi.updateLead(leadForm.value.id, {
        name: leadForm.value.name,
        customer_id: leadForm.value.customer_id || null,
        source: leadForm.value.source || null,
        stage: leadForm.value.stage,
        amount_est: Number(leadForm.value.amount_est || 0),
        owner_user_id: leadForm.value.owner_user_id || null,
        expect_date: leadForm.value.expect_date || null,
        lost_reason: leadForm.value.lost_reason || null,
        version: leadForm.value.version
      })
    } else {
      await customerApi.createLead({
        name: leadForm.value.name,
        customer_id: leadForm.value.customer_id || null,
        source: leadForm.value.source || null,
        owner_user_id: leadForm.value.owner_user_id || null,
        stage: leadForm.value.stage,
        amount_est: Number(leadForm.value.amount_est || 0),
        expect_date: leadForm.value.expect_date || null
      })
    }
    ElMessage.success('线索已保存')
    leadVisible.value = false
    await loadLeads()
  } finally {
    pipelineSaving.value = false
  }
}

function openOpportunity(row) {
  if (row) {
    oppForm.value = {
      id: row.id,
      name: row.name,
      customer_id: row.customer_id || null,
      stage: row.stage,
      amount_est: Number(row.amount_est || 0),
      win_rate: Number(row.win_rate || 0),
      expect_date: row.expect_date || '',
      owner_user_id: row.owner_user_id || null,
      competitor: row.competitor || '',
      lost_reason: row.lost_reason || '',
      version: row.version
    }
  } else {
    oppForm.value = {
      id: null,
      name: '',
      customer_id: null,
      stage: 'NEW',
      amount_est: 0,
      win_rate: 0,
      expect_date: '',
      owner_user_id: null,
      competitor: '',
      lost_reason: '',
      version: undefined
    }
  }
  oppVisible.value = true
}

async function saveOpportunity() {
  if (!oppForm.value.name) {
    ElMessage.warning('请输入商机名称')
    return
  }
  pipelineSaving.value = true
  try {
    const payload = {
      name: oppForm.value.name,
      customer_id: oppForm.value.customer_id || null,
      stage: oppForm.value.stage,
      amount_est: Number(oppForm.value.amount_est || 0),
      win_rate: Number(oppForm.value.win_rate || 0),
      expect_date: oppForm.value.expect_date || null,
      owner_user_id: oppForm.value.owner_user_id || null,
      competitor: oppForm.value.competitor || null
    }
    if (oppForm.value.id) {
      await customerApi.updateOpportunity(oppForm.value.id, {
        ...payload,
        lost_reason: oppForm.value.lost_reason || null,
        version: oppForm.value.version
      })
    } else {
      await customerApi.createOpportunity(payload)
    }
    ElMessage.success('商机已保存')
    oppVisible.value = false
    await loadOpportunities()
  } finally {
    pipelineSaving.value = false
  }
}

async function openConvert(row) {
  convertTarget.value = row
  convertBrief.value = {}
  convertForm.value = {
    project_name: `${row.name}项目`,
    manager_id: row.owner_user_id || auth.user?.id || null,
    dept_id: auth.user?.dept_id || null,
    type: 'SERVICE',
    plan_start: '',
    plan_end: '',
    budget_amount: Number(row.amount_est || 0),
    contract_amount: Number(row.amount_est || 0),
    description: ''
  }
  convertVisible.value = true
  try {
    convertBrief.value = (await customerApi.convertBrief(row.id)) || {}
  } catch {
    convertBrief.value = {}
  }
}

async function saveConvert() {
  if (!convertForm.value.project_name) {
    ElMessage.warning('请输入项目名称')
    return
  }
  pipelineSaving.value = true
  try {
    const result = await customerApi.convertOpportunity(convertTarget.value.id, {
      project_name: convertForm.value.project_name,
      manager_id: convertForm.value.manager_id || null,
      dept_id: convertForm.value.dept_id || null,
      type: convertForm.value.type,
      plan_start: convertForm.value.plan_start || null,
      plan_end: convertForm.value.plan_end || null,
      budget_amount: Number(convertForm.value.budget_amount || 0),
      contract_amount: Number(convertForm.value.contract_amount || 0),
      description: convertForm.value.description || null
    })
    ElMessage.success('商机已转立项并提交审批')
    convertVisible.value = false
    await loadOpportunities()
    if (result?.project?.id) router.push(`/projects/${result.project.id}`)
  } finally {
    pipelineSaving.value = false
  }
}

onMounted(async () => {
  await meta.ensure()
  await Promise.allSettled([load(), loadTags()])
  try {
    await ensureCustomerOptions()
  } catch {
    /* ignore */
  }
})
</script>
