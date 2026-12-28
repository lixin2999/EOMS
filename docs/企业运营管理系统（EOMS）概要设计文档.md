# 企业运营管理系统（EOMS）概要设计文档

**版本**：V1.6.0  **日期**：2026-12-25  **状态**：发布基线
**技术基线**：Python 3.12 / FastAPI / PostgreSQL 16 / Redis 7 / Docker Compose / 单工程（Monorepo）

---

## 1. 项目概述

### 1.1 建设目标
构建一套面向中小型企业的一体化运营管理系统，把「日常审批 — 客户管理 — 统一合同 — 项目全生命周期 — 供应商 — 应收应付与成本核算 — 经营报表」串成一条数据闭环：审批单据与客户、合同、项目、供应商强关联，费用自动归集到项目，应收应付与核销统一口径，项目损益自动汇总为公司经营报表，消除 Excel 台账与数据孤岛。

### 1.2 业务范围
| 域 | 核心能力 |
|---|---|
| 日常审批 | 报销、请假、文件（用印/发文/制度）、合同、客户资料变更、客户交接审批，四级流程：发起人→负责人→经理→董事（按金额/条款等条件升级） |
| 客户管理（CRM） | 客户档案与查重、联系人加密脱敏、跟进、线索/商机/销售漏斗与转立项、公海与认领/释放、交接、黑名单、信用与应收、投诉与满意度、360° 视图、休眠扫描 |
| 项目管理 | 立项、策划、计划、执行、收尾五阶段全过程管理 |
| 统一合同中心 | 销售/采购/框架/租赁/劳务/其他六类合同，相对方、项目分摊、收付款计划、附件、用印、变更、状态流、风险与待办 |
| 供应商管理 | 供应商档案、资质（多文件）、参与项目、评价与分级 |
| 应收应付与成本 | 应收/应付台账、收款/付款核销、计收/收款/付款/报销四类单据的项目费用核算、预算对比、期间关账 |
| 企业运营 | 12 类经营报表（含客户营收、应收账龄、合同执行、客户集中度、销售漏斗）及多维分析与快照 |
| 平台能力 | 组织、用户、角色权限、数据域、审计、文件、通知、字典、菜单与流程种子 |

### 1.3 设计约束
- 单工程部署，不拆微服务；模块化分层，保证后期可拆分。
- 所有业务数据必须带数据域（公司/部门/项目），实现行级隔离。
- 敏感数据（银行账号、身份证、报价）加密存储 + 权限脱敏。
- 审批流四级可配置（可裁剪为二级/三级），不硬编码在业务代码中。

### 1.4 角色（预置）
系统内置 14 个角色：
- 管理与职能：系统管理员（ADMIN）、董事（DIRECTOR）、经理（MANAGER）、部门负责人（DEPT_LEADER）、财务专员（FINANCE）、项目经理（PM）、采购专员（PURCHASE）、审计员（AUDITOR）、员工（EMPLOYEE）；
- 客户与合同：销售（SALES，数据域仅本人创建客户）、销售经理（SALES_MANAGER，部门及下级）、合同管理员（CONTRACT_ADMIN，公司级）；
- 应收应付：应收会计（AR_ACCOUNTANT，公司级）、应付会计（AP_ACCOUNTANT，公司级）。

---

## 2. 总体架构

### 2.1 架构分层
```
接入层  Nginx（反向代理/TLS/限流）
        │
应用层  FastAPI（REST API + 统一中间件：鉴权/数据域/日志/异常/幂等）
        │  ├─ 领域服务层（approval / customer / contract / project / vendor / cost / report / iam）
        │  ├─ 工作流引擎（自研轻量状态机 + 任务队列）
        │  └─ 定时任务（Celery Beat：预算预警、报表快照、超时催办）
数据层  PostgreSQL 16（业务数据） | Redis 7（缓存/分布式锁/任务队列）
        │  MinIO（附件、合同、发票影像）
运维层  Prometheus + Grafana（指标）｜Loki（日志）｜pg_dump 定时备份
```

### 2.2 技术选型
| 层次 | 选型 | 说明 |
|---|---|---|
| 语言/运行时 | Python 3.12 | 全栈统一 |
| Web 框架 | FastAPI + Uvicorn | 异步、自动 OpenAPI |
| ORM/迁移 | SQLAlchemy 2.0 + Alembic | 版本化 DDL |
| 校验/序列化 | Pydantic v2 | 出入参契约 |
| 任务队列 | Celery + Redis | 审批通知、报表计算、文件解析 |
| 数据库 | PostgreSQL 16 | 事务、JSONB、行级安全 |
| 缓存/锁 | Redis 7 | 权限缓存、流程并发锁 |
| 对象存储 | MinIO（可切 OSS） | 附件与影像 |
| 前端 | Vue3 + Element Plus（或 Jinja2 服务端渲染） | 单工程内 `web/` 目录 |
| 部署 | Docker + Docker Compose | 单机/小集群 |

### 2.3 单工程目录结构
```
eoms/
├─ app/
│  ├─ main.py            # 应用入口、路由挂载、中间件
│  ├─ core/              # 配置、安全、日志、异常、依赖注入
│  ├─ db/                # engine、session、base、pg 扩展
│  ├─ models/            # SQLAlchemy 实体（按域分包）
│  ├─ schemas/           # Pydantic DTO
│  ├─ repositories/      # 数据访问（含数据域过滤）
│  ├─ services/          # 领域服务：iam/approval/customer/contract/project/vendor/cost/report
│  ├─ workflow/          # 流程定义、状态机、任务分派、事件钩子
│  ├─ api/v1/            # 路由（auth/iam/approval/customers/contracts/project/vendor/finance/report/file）
│  ├─ tasks/             # Celery 任务与定时调度
│  └─ utils/             # 编号生成、金额、加密、脱敏、导出
├─ alembic/              # 数据库迁移脚本
├─ web/                  # 前端工程
├─ scripts/              # 初始化数据、压测、运维脚本
├─ tests/                # 单元/接口/权限隔离测试
├─ docker/               # Dockerfile、nginx.conf、entrypoint
├─ docker-compose.yml
└─ pyproject.toml
```

---

## 3. 平台基础设计（IAM 与安全底座）

### 3.1 认证与授权
- 认证：账号密码（bcrypt/argon2）+ 图形验证码 → 签发 JWT（access 30min，refresh 7d，Redis 黑名单支持登出）；支持后续扩展扫码/SSO。
- 授权模型：**RBAC + 数据域**。`用户 → 角色 → 权限点（menu/api/button）`；数据域 `scope ∈ {ALL, COMPANY, DEPT, DEPT_TREE, PROJECT, SELF, CUSTOMER}`（`CUSTOMER` 按创建人隔离，用于销售客户数据域）。内置角色、权限点、菜单与流程种子由 `app/services/iam/bootstrap.py` 统一维护并可幂等补齐。
- 数据隔离实现（双保险）：
  1. 应用层：`DataScopeFilter` 依当前用户角色自动注入 `WHERE` 条件（`company_id/dept_id/project_id/creator_id`）；
  2. 数据库层：PostgreSQL Row-Level Security 作为兜底（会话变量 `app.user_id/app.scope`）。
- 越权防护：所有详情/更新接口做「资源归属校验」，不依赖前端隐藏按钮。

### 3.2 核心表
| 表 | 关键字段 |
|---|---|
| `sys_company` | id, name, code, tax_no, status |
| `sys_dept` | id, company_id, parent_id, name, sort |
| `sys_user` | id, company_id, dept_id, username, password_hash, real_name, phone_enc, email, role_ids, status, is_super |
| `sys_role` | id, code, name, data_scope, status |
| `sys_permission` | id, code, name, type(menu/api/button), parent_id |
| `sys_role_permission` | role_id, permission_id |
| `sys_audit_log` | id, user_id, action, target_type, target_id, before_json, after_json, ip, ua, created_at |
| `sys_file` | id, biz_type, biz_id, name, path, size, hash, uploader_id |
| `sys_dict` / `sys_config` | 字典项、系统参数（如审批超时时长、预算预警阈值） |
| `sys_customer` | id, company_id, code, name, type, industry, tax_no, level, status(LEAD/ACTIVE/DORMANT/BLACKLIST), owner_user_id, credit_limit, payment_term_days, source, tags |
| `customer_contact` / `customer_follow` | 联系人（手机号/邮箱加密）、跟进记录（方式、时间、内容） |
| `customer_lead` / `customer_opportunity` | 线索与商机（阶段、金额、负责人、客户、预计成交日期） |
| `customer_handover` / `customer_credit` / `customer_complaint` / `customer_satisfaction` | 客户交接、信用、投诉闭环、满意度评价 |
| `customer_tag` / `customer_tag_rel` | 客户标签及关联 |
| `vd_contract` | id, no, original_no, category(SALE/PURCHASE/FRAMEWORK/LEASE/LABOR/OTHER), customer_id, vendor_id, project_id, main_project_id, name, amount, currency, sign_date, start_date, end_date, effective_date, expiry_date, status, owner_user_id, file_id |
| `contract_party` / `contract_project` / `contract_payment_plan` | 合同相对方、项目分摊、收付款计划（方向/比例/金额/到期日/状态） |
| `contract_attachment` / `contract_change` / `contract_todo` | 合同附件、变更记录、待办事项 |
| `fin_receivable` / `fin_payable` / `fin_settlement` | 应收单、应付单、核销明细（来源、金额、已核销/已收付、状态、到期日） |

### 3.3 审计与合规
- 关键操作（审批、付款、供应商资料变更、权限变更、导出）全量留痕，含变更前后差异，日志表只增不改，保留 ≥ 3 年。
- 敏感字段（身份证、银行卡、手机号）AES-256 加密存储，展示按权限脱敏（`6222****1234`）。
- 密码策略、登录失败锁定、并发会话限制、接口限流（Redis 令牌桶）、SQL 参数化、XSS/CSRF 防护、HTTPS 全站。

---

## 4. 日常审批模块

### 4.1 设计思路
抽象「**流程定义 + 流程实例 + 审批任务 + 业务表单**」四件套，业务单据与流程解耦：报销/请假/文件各自保留业务表，通过 `biz_type + biz_id` 关联流程实例，新增审批类型只需加表单与配置，不改引擎。

### 4.2 四级流程模型
- 流程定义 `wf_definition`：`code(如 EXPENSE/LEAVE/DOC)`、`version`、`nodes_json`（有序节点数组）、`enabled`。
- 默认节点链（可裁剪/加会签）：
  1. `START` 发起人提交（表单校验、附件必填）
  2. `APPROVER_1` 部门负责人（或签/会签、可加签）
  3. `APPROVER_2` 部门经理 / 分管领导
  4. `APPROVER_3` 董事（或总经理→董事，按金额阈值升级）
  5. `END` 归档（触发业务回调：写成本、更新库存/假期余额）
- 条件路由：金额 ≥ 阈值、请假天数 ≥ N、涉密文件 → 强制升级至董事节点；低于阈值可跳过中间节点。
- 扩展业务类型：`CONTRACT`（发起→部门负责人→经理→董事，金额 ≥ 10 万或含无限连带/排他条款时触发董事）、`CUSTOMER_CHANGE`（发起→部门负责人→经理→董事）、`HANDOVER`（发起→指定接收人确认→经理）；业务回调在审批通过后写回合同/客户状态。
- 审批动作：同意、驳回（回上一节点/回发起人）、转办、加签、撤回（仅未开始处理时）、催办、抄送。
- 并发与一致性：流程实例行级锁 + Redis 分布式锁，防止双人同时审批造成状态错乱；审批与业务回调用本地事务保证一致，跨服务动作用 Outbox 表 + Celery 重试。

### 4.3 关键表
| 表 | 关键字段 |
|---|---|
| `wf_definition` | id, code, name, version, nodes_json, enabled |
| `wf_instance` | id, def_id, biz_type, biz_id, title, initiator_id, current_node, status(DRAFT/RUNNING/APPROVED/REJECTED/CANCELED), start_at, finish_at |
| `wf_task` | id, instance_id, node_code, assignee_id, candidate_ids, status(PENDING/APPROVED/REJECTED/TRANSFERRED), action, comment, arrive_at, finish_at, due_at |
| `wf_record` | id, instance_id, node_code, operator_id, action, comment, attachments, created_at（审批留痕） |
| `biz_expense`（报销） | id, no, applicant_id, dept_id, project_id, type(差旅/招待/办公/其他), amount_total, currency, items_json, invoices_file_ids, payee, status, instance_id |
| `biz_expense_item` | id, expense_id, category, amount, occur_date, desc, file_id |
| `biz_leave`（请假） | id, applicant_id, type(年休/事假/病假/调休), start_time, end_time, duration, reason, handover_user_id, status, instance_id |
| `biz_document`（文件） | id, doc_no, title, category(制度/发文/用印/合同), secret_level, content/file_id, effect_date, status, instance_id |
| `biz_leave_balance` | user_id, year, type, total, used, remain |

### 4.4 状态机（报销示例）
`草稿 → 已提交(审批中) → 已通过 → 财务复核 → 已付款 → 已归档`；任一节点驳回 → `已驳回`（可修改后重新提交，生成新流程版本）。

---

## 5. 项目管理模块

### 5.1 五阶段生命周期
| 阶段 | 主要对象与动作 | 关键输出 |
|---|---|---|
| 立项 | 立项申请（走审批流）、可行性/预算估算、立项评审、项目编号生成 | 项目档案、初始预算 |
| 策划 | 项目章程、组织架构与成员、WBS 分解、里程碑、资源与风险计划、采购计划 | 项目计划书、WBS 基线 |
| 计划 | 任务排期（甘特）、责任人、工期与工时预算、成本预算分解（按 WBS/费用科目） | 项目计划基线 |
| 执行 | 任务填报与进度、工时、变更申请、问题与风险跟踪、合同/付款/报销关联、周报月报 | 进度实绩、成本实绩 |
| 收尾 | 验收申请与签署、结算（计收/收款核对）、尾款、复盘总结、资料归档、项目关闭 | 验收单、项目损益表、归档包 |

### 5.2 关键表
| 表 | 关键字段 |
|---|---|
| `pm_project` | id, no, name, type, customer_id, dept_id, manager_id, stage(LAUNCH/PLAN/EXECUTE/CLOSE), status, plan_start, plan_end, actual_start, actual_end, budget_amount, contract_amount, progress, secret_level |
| `pm_project_member` | project_id, user_id, role(PM/成员/观察者), join_at |
| `pm_initiation` | id, project_id, applicant_id, background, goal, estimate_cost, estimate_income, risk_desc, instance_id, status |
| `pm_wbs` | id, project_id, parent_id, code, name, level, owner_id, plan_start, plan_end, progress, is_milestone |
| `pm_task` | id, wbs_id, project_id, name, owner_id, plan_start, plan_end, actual_start, actual_end, progress, status, priority, estimate_hours |
| `pm_milestone` | id, project_id, name, plan_date, actual_date, status, acceptance_file_id |
| `pm_change` | id, project_id, type(范围/工期/预算), before_json, after_json, reason, instance_id, status |
| `pm_issue` / `pm_risk` | id, project_id, title, level, owner_id, due_date, status, solution |
| `pm_acceptance` | id, project_id, applicant_id, acceptor, result, sign_file_id, accept_date, status |
| `pm_project_archive` | project_id, doc_type, file_id, archived_at |

### 5.3 设计要点
- **项目编码规则**：`PRJ-YYYY-公司码-流水`，全局唯一，作为成本归集主键。
- **基线机制**：计划基线（`pm_task` 快照表 `pm_task_baseline`）与实绩对比，支撑进度偏差（SV）与成本偏差（CV）分析。
- **变更闭环**：预算/工期变更必须走审批流，通过后更新项目预算并留痕，禁止直接改数。
- **收尾校验**：未完成任务、未结清付款、未归档验收单时禁止关闭项目（可配置强制关闭并留痕）。

---

## 6. 供应商与统一合同中心

### 6.1 供应商管理
- **准入**：供应商注册/录入 → 资质审核（营业执照、开户许可、行业资质、法人身份）→ 审批通过入库；支持黑名单。
- **档案**：基本信息、联系人、银行账户（加密）、资质证照（支持任意类型多文件附件 `file_ids_json` + 有效期提醒）、分类（分包/材料/服务/租赁）、分级（A/B/C）。
- **项目关联**：供应商参与项目记录（角色、合同额、已付、结算额、评价分）。
- **评价与考核**：按项目交付质量/进度/配合度打分，自动计算综合分与等级，形成年度评价报告。
- **风险提醒**：证照到期、合同到期、逾期未交付、付款超预算预警。

### 6.2 统一合同中心
- **统一主档**：合同主档沿用 `vd_contract`，通过 `category` 区分销售/采购/框架/租赁/劳务/其他六类；系统编号规则 `HT-年份-公司码-类别码-流水`，支持独立填写原合同编号 `original_no`。
- **四层结构**：相对方（客户/供应商/其他，角色甲方/乙方/丙方，可设置主相对方与联系人快照）、项目分摊（合同 ↔ 多项目）、收付款计划（方向收款/付款、比例/金额、到期日、计划状态）、附件（多文件）。
- **生命周期**：草稿 → 审批中 → 已签署/生效 → 执行中 → 变更中 → 已到期/已完成/已终止/已归档；提交审批、用印登记、激活执行、标记到期、终止、状态调整均留痕。
- **审批与校验**：`CONTRACT` 流程按金额 ≥ 10 万或无限连带/排他条款触发董事；提交时校验相对方存在且非黑名单、关联项目未关闭、付款计划合计与合同金额容差 0.01；非草稿合同仅允许修改非关键字段，关键字段通过合同变更流程修改。
- **变更与联动**：变更类型含金额/进度/条款/终止；采购合同（`PURCHASE`）激活后按付款计划自动生成应付（无计划按合同整体，幂等）；销售等合同联动收款/付款。
- **风险与待办**：合同 45 天内到期与超付风险提示；合同待办事项、定时到期巡检与待办扫描。
- **原合同编号**：`vd_contract.original_no` 与 `pm_project.original_no` 支持映射历史/线下编号并参与检索。

### 6.3 关键表
| 表 | 关键字段 |
|---|---|
| `vd_vendor` | id, code, name, tax_no, type, level, status(ACTIVE/BLACKLIST/PENDING), owner_user_id, intro |
| `vd_vendor_contact` | vendor_id, name, title, phone_enc, email |
| `vd_vendor_bank` | vendor_id, bank_name, account_no_enc, account_name, is_default |
| `vd_vendor_license` | vendor_id, name, no, file_id, file_ids_json, valid_from, valid_to |
| `vd_contract` | id, no, original_no, category, vendor_id, customer_id, project_id, main_project_id, name, amount, currency, sign_date, start_date, end_date, effective_date, expiry_date, pay_terms_json, file_id, status, owner_user_id |
| `contract_party` | contract_id, party_type(CUSTOMER/VENDOR/OTHER), party_id, role(PARTY_A/B/C), is_main, name, contact_snapshot |
| `contract_project` | contract_id, project_id, ratio/amount |
| `contract_payment_plan` | contract_id, seq, direction(RECEIVE/PAY), name, ratio, amount, due_date, status |
| `contract_attachment` / `contract_change` / `contract_todo` | 合同附件、变更记录（类型/前后快照/审批状态）、待办事项 |
| `vd_vendor_project` | vendor_id, project_id, contract_id, role, contract_amount, paid_amount, settled_amount, score |
| `vd_evaluation` | id, vendor_id, project_id, evaluator_id, quality_score, schedule_score, cooperate_score, total_score, comment, eval_date |

> 客户主档（`sys_customer`）及 CRM 子表（联系人、跟进、线索、商机、信用、交接、投诉、满意度、标签）见 3.2 节与 6.4 节；合同相对方可直接关联客户或供应商。

### 6.4 客户管理（CRM）设计要点
- **客户主档**：沿用 `sys_customer` 并扩展行业、来源、信用额度、账期、标签、负责人等字段；支持企业/政府/个人类型、战略/A/B/C 等级与线索/活跃/休眠/黑名单状态；新建仅允许线索或活跃，名称与统一社会信用代码（个人客户姓名+手机号）参与查重，提供 `/customers/duplicate-check` 查重接口。
- **联系人安全**：联系人手机号/邮箱加密存储，列表与详情默认脱敏；`customer:contact:view_plain` 权限可调用明文接口并写入 `VIEW_CUSTOMER_CONTACT_PLAIN` 审计。
- **销售过程**：跟进记录与统计；线索/商机及六阶段漏斗；商机转立项支持预览校验与转换；销售漏斗报表按阶段/负责人汇总。
- **客户流转**：负责人变更走 `HANDOVER` 交接流程（接收人确认→经理）；关键字段变更走 `CUSTOMER_CHANGE`；加黑名单走审批、解除黑名单直接操作；公海池与认领/释放、客户停用（需无在途合同/项目）；休眠扫描任务按 180 天无跟进标记休眠。
- **客户价值**：信用与应收汇总联动应收单；客户 360° 视图聚合联系人、跟进、合同、项目、应收、投诉与满意度；投诉状态与满意度评价、客户/联系人导出均留痕。
- **数据域**：新增 `CUSTOMER` 数据域（按创建人过滤），销售默认仅本人客户，销售经理为部门及下级，合同管理员/财务/董事等为全公司或对应范围。

---

## 7. 成本、应收应付与预算模块

### 7.1 核算模型
四类源单据统一归集到「**项目 + 费用科目 + 期间**」三维：

| 单据 | 方向 | 来源 | 归集口径 |
|---|---|---|---|
| 计收（收入确认） | 收入 | 项目进度/验收确认单 | 按确认金额与期间计入营收 |
| 收款 | 现金流入 | 财务收款登记（关联合同/客户） | 计入现金流，不直接确认收入 |
| 付款 | 现金流出 | 合同付款申请（关联供应商） | 计入成本与现金流 |
| 报销费用 | 费用 | 审批通过的报销单 | 按费用科目计入项目成本 |

计收确认支持自动生成应收单（按客户账期计算到期日），采购合同激活自动生成应付单；收款/付款通过核销明细与应收/应付联动。

统一台账表 `fin_cost_record`：
`id, project_id, biz_type(RECEIVABLE/RECEIPT/PAYMENT/EXPENSE), biz_id, account_code(费用科目), amount, currency, occur_date, period(YYYY-MM), vendor_id, contract_id, applicant_id, source_no, status, created_at`

### 7.2 处理规则
- **写入时机**：单据审批通过（或财务复核通过）时，由工作流回调写入 `fin_cost_record`，幂等键 `biz_type + biz_id + account_code`，防重复入账。
- **预算对比**：`fin_budget`（项目预算，按科目/年度分解）与实际发生额对比，超支 ≥ 阈值（默认 90%）触发预警通知项目经理与财务。
- **项目损益**：`项目毛利 = 计收 − 付款 − 报销费用（− 分摊人力成本，可选）`；按项目、部门、期间汇总。
- **调整与冲销**：错账不物理删除，用红字冲销记录（`is_reversal`），保证可追溯。
- **期间管理**：支持月度关账（`fin_period` 状态：开放/关账），关账后禁止写入该期间数据。

### 7.3 关键表
`fin_account`（科目树）、`fin_budget`、`fin_cost_record`、`fin_payment`（付款申请，含供应商/合同/应付/分期）、`fin_receipt`（收款登记）、`fin_revenue_confirm`（计收确认）、`fin_receivable`（应收单）、`fin_payable`（应付单）、`fin_settlement`（核销明细）、`fin_period`、`fin_project_pnl`（项目损益快照）。

### 7.4 应收、应付与核销
- **应收单 `fin_receivable`**：字段含客户、合同、项目、金额、已收金额、预收金额、到期日、状态；状态为待核销 `OPEN`、部分核销 `PARTIAL`、已结清 `SETTLED`、已逾期 `OVERDUE`、已取消 `CANCELED`；到期日未填时按客户账期 `payment_term_days` 自动计算。
- **应付单 `fin_payable`**：字段含供应商、合同、项目、金额、已付金额、到期日、来源类型/来源单据与状态（同应收状态集）；采购合同激活时按付款计划（无计划按合同整体）按来源幂等生成。
- **核销明细 `fin_settlement`**：记录收款/付款单据与应收/应付单的核销金额、业务类型（收款核销 `RECEIPT` / 付款核销 `PAYMENT`）与日期；核销明细仅提供只读查询接口，由收款登记与付款执行自动生成。
- **核销规则**：收款可指定应收单核销，校验收款客户与应收/合同一致，超出应收余额部分记入预收 `advance_amount`；付款可指定应付单核销并校验余额/供应商/合同匹配，未指定时按合同/供应商 FIFO 自动核销；作废收款同步冲回应收核销与预收。
- **逾期与提醒**：定时任务标记逾期应收/应付；报表提供应收账龄分析与客户营收分析；工作台展示应收/应付余额。
- **页面入口**：前端路由 `/finance/receivables`、`/finance/payables`、`/finance/settlements`（需 `finance:view` 及对应管理权限）；当前左侧菜单未预置入口，可直接访问路由，或通过收款/付款管理、核销记录页跳转按钮及收付款表单选择核销对象进入。

---

## 8. 企业运营报表模块

### 8.1 报表清单
| 报表 | 维度 | 核心指标 |
|---|---|---|
| 经营总览（驾驶舱） | 公司/年度 | 营收、成本、毛利、利润率、应收应付、在手项目数 |
| 营收报表 | 期间/部门/项目/客户 | 计收金额、确认进度、同比环比 |
| 现金流量表 | 期间/项目 | 经营流入（收款）、流出（付款+报销）、净现金流、累计现金流 |
| 利润表 | 期间/部门/项目 | 营收−成本−费用=利润、毛利率、净利率 |
| 项目损益表 | 项目 | 预算 vs 实际、偏差率、里程碑达成 |
| 供应商支出分析 | 供应商/类别 | 合同额、已付、占比、评价分 |
| 审批效率报表 | 部门/流程 | 平均审批时长、超时率、驳回率 |
| 客户营收分析（`CUSTOMER_REVENUE`） | 客户/行业/等级/期间 | 合同额、计收、收款、毛利率、同比 |
| 应收账龄分析（`RECEIVABLE_AGING`） | 客户/账龄期间 | 应收余额、逾期金额与账龄分布 |
| 合同执行与履约（`CONTRACT_EXEC`） | 类别/明细 | 合同金额、执行率、收付款、履约与到期风险 |
| 客户集中度（`CUSTOMER_CONCENTRATION`） | 客户 | 客户营收/合同占比、集中度 |
| 销售漏斗（`SALES_FUNNEL`） | 阶段/负责人 | 线索/商机各阶段数量、金额与转化率 |

### 8.2 实现方式
- **计算策略**：明细实时查 + 汇总日/月快照（`rpt_snapshot` 表，Celery 定时跑批，当前 12 类报表），报表查询优先取快照，兼顾口径与响应速度；新报表支持 `group_by` 维度分组。
- **口径一致**：所有指标口径集中在 `report/metrics.py` 定义（单一事实来源），API 与导出共用。
- **数据权限**：报表同样受数据域约束——部门经理只见本部门及下属部门，PM 只见自己项目，董事/管理员可见全公司。
- **输出**：在线图表（ECharts）+ Excel/PDF 导出（导出行为写审计日志）。

---

## 9. 接口设计规范

- 风格：RESTful，前缀 `/api/v1`，资源名复数；统一响应体：
```json
{ "code": 0, "msg": "ok", "data": {}, "trace_id": "..." }
```
- 分页：`page`, `page_size`, `total`；排序/过滤白名单校验，禁止拼接原始 SQL。
- 幂等：写接口支持 `Idempotency-Key`（付款、报销提交、流程审批必须）。
- 并发：乐观锁 `version` 字段（任务、预算、流程实例）。
- 主要路由分组：
  - `/auth/*`：登录、刷新、登出、验证码、当前用户权限
  - `/iam/*`：用户、角色、权限、部门、审计日志
  - `/workflow/*`：流程定义、实例、我的待办/已办、审批动作
  - `/approval/expenses|leaves|documents/*`：三类单据 CRUD 与提交
  - `/projects/*`：项目、WBS、任务、里程碑、变更、验收
  - `/vendors/*`：供应商准入、档案、资质、评价
  - `/customers/*`：客户档案、查重、公海、标签、联系人、跟进、线索/商机、交接、黑名单、投诉/满意度、360° 视图、导出
  - `/contracts/*`：统一合同列表/创建/导出、风险、详情/更新、提交/用印/激活/状态、变更、附件、付款计划、项目分摊、付款记录、待办
  - `/finance/costs|payments|receipts|revenue|receivables|payables|settlements|budgets|periods|accounts/*`
  - `/reports/*`：12 类报表（overview、revenue、cashflow、profit、project-pnl、vendor-spend、approval-efficiency、customer-revenue、receivable-aging、contract-exec、customer-concentration、sales-funnel）与导出/快照
  - `/files/*`：上传、下载（鉴权 + 有效期签名 URL）

---

## 10. 非功能性设计

| 项 | 指标 / 措施 |
|---|---|
| 性能 | 常规查询 P95 < 500ms；报表 < 2s；支撑 300 并发用户、日增单据 1k 级；索引 + 分页 + 缓存 + 快照 |
| 可用性 | 目标 99.5%；Docker 健康检查 + 自动重启；DB 主备或定时备份（每日全备 + WAL 归档，RPO ≤ 24h，RTO ≤ 4h） |
| 安全 | 见 §3.3；等保二级/三级对齐：身份鉴别、访问控制、安全审计、数据保密性与完整性、备份恢复 |
| 可观测 | 结构化 JSON 日志（含 trace_id）、Prometheus 指标（QPS/延迟/错误率/队列长度）、Grafana 面板、异常告警（邮件/IM 机器人） |
| 可扩展 | 领域模块边界清晰，审批流与报表策略可插拔；后期可按域拆分为独立服务 |
| 兼容性 | 支持 Chrome/Edge 最新两个版本；移动端后续以 H5 适配 |
| 测试 | 单元测试（服务层 ≥ 80%）、接口测试、**权限隔离专项测试**（跨公司/跨部门/跨项目越权用例必须全红转绿） |

---

## 11. 部署设计（Docker）

### 11.1 服务编排
```yaml
services:
  nginx:      # 反向代理 + TLS + 静态资源
  api:        # FastAPI（uvicorn，可 scale 2 副本）
  worker:     # Celery worker（通知、报表、文件处理）
  beat:       # Celery beat（定时任务）
  db:         # postgres:16（数据卷持久化）
  redis:      # redis:7（AOF 持久化）
  minio:      # 对象存储
  prometheus / grafana / loki   # 可观测（可选生产开启）
```
- 网络：自定义 bridge 网络，`db/redis/minio` 不对外暴露端口，仅经 `nginx/api` 访问。
- 配置：`.env` 注入（数据库连接、JWT 密钥、AES 密钥、SMTP），密钥不入库不入镜像；生产使用 Docker secrets 或外部 KMS。
- 镜像：多阶段构建（builder 装依赖 → runtime 精简），非 root 用户运行，`HEALTHCHECK` 探活。
- CI/CD：Git 提交 → Lint（ruff/mypy）→ 测试 → 构建镜像 → 迁移（`alembic upgrade head`）→ 滚动更新 → 冒烟测试。
- 环境：dev / staging / prod 三套，配置隔离，prod 数据脱敏后才可用于测试。

### 11.2 系统初始化
数据库通过 `alembic upgrade head` 建表与迁移（当前 head 为 `e1f2a3b4c5d6`，其中 `d9e4f2a6b8c1` 含 CRM/统一合同中心/应收应付表、历史回填、权限流程种子与 RLS 策略）；首次部署后执行 `scripts/create_super_admin.py`，通过 `app/services/iam/bootstrap.py` 幂等补齐权限点、14 个内置角色、客户/合同菜单、流程定义种子与授权，并创建公司、根部门及首个超级管理员。系统不写入任何演示业务数据或默认密码，管理员首次登录强制改密；升级已有库时由迁移与初始化脚本共同补齐新增权限/角色/流程，并需重启 worker/beat 加载新增任务。

---

## 12. 关键流程时序（文字版）

**报销审批与成本归集**
1. 员工填报销单（选项目、上传发票）→ `POST /approval/expenses` 落库为草稿。
2. 提交 → 创建 `wf_instance`（按金额路由节点）→ 生成 `wf_task`（部门负责人）→ 站内信/邮件通知。
3. 负责人→经理→董事逐级审批；每次动作写 `wf_record`，超时触发催办任务。
4. 董事通过 → 流程 `APPROVED` → 回调 `ExpenseService.on_approved()`：
 写入 `fin_cost_record`（幂等）→ 更新项目成本实绩 → 预算校验（超阈预警）→ 通知财务付款。
5. 财务付款登记 → 更新报销单状态为「已付款」→ 现金流报表数据生效。

**项目收尾与损益**
验收审批通过 → 生成最终计收确认（自动生成应收单）→ 核对收款/付款/报销完整性 → 生成 `fin_project_pnl` 快照 → 项目状态置「已关闭」→ 资料打包归档。

**合同审批与应付生成**
合同草稿提交 → 校验相对方/黑名单/项目/付款计划合计 → `CONTRACT` 流程（按金额 ≥ 10 万或无限连带/排他条款触发董事）→ 审批通过后办理用印登记、激活执行 → 采购合同按付款计划幂等生成 `fin_payable`；付款执行时核销指定应付单或 FIFO 自动核销。

**收款核销与账龄**
登记收款（可选应收单）→ 校验收款客户与应收/合同一致 → 写入收款成本流水并生成 `fin_settlement` 核销明细，多收部分记入预收 → 应收状态按已收/到期刷新，定时任务标记逾期 → 应收账龄/客户营收报表与客户 360° 视图汇总展示。

---

## 13. 实施里程碑（建议）

| 阶段 | 内容 | 周期 |
|---|---|---|
| M1 基础平台 | 工程骨架、IAM、数据隔离、审计、文件、字典 | 3 周 |
| M2 审批中心 | 流程引擎 + 报销/请假/文件三表单 | 4 周 |
| M3 项目管理 | 五阶段、WBS/任务/里程碑/变更/验收 | 5 周 |
| M4 供应商与合同 | 档案、资质、合同、关联项目、评价 | 3 周 |
| M5 成本与报表 | 四类单据归集、预算、损益、经营报表 | 4 周 |
| M6 加固与上线 | 安全测试、权限隔离测试、性能优化、部署与培训 | 3 周 |

**主要风险**：审批流条件路由复杂度高（对策：先落地线性四级 + 阈值升级，二期加会签/并行）；成本口径与财务对不齐（对策：需求阶段与财务确认科目表与确认时点，先做口径评审再开发）；历史数据迁移（对策：提供 Excel 模板导入 + 校验报告）。

---

## 14. 附录：核心枚举
- 流程状态：`DRAFT / RUNNING / APPROVED / REJECTED / CANCELED`
- 任务状态：`PENDING / APPROVED / REJECTED / TRANSFERRED / SKIPPED`
- 项目阶段：`LAUNCH / PLAN / PLAN_CONFIRMED / EXECUTE / CLOSE / ARCHIVED`
- 供应商状态：`PENDING / ACTIVE / SUSPENDED / BLACKLIST`
- 费用类型：`TRAVEL / ENTERTAIN / OFFICE / SUBCONTRACT / MATERIAL / OTHER`
- 资金方向（成本）：`RECEIVABLE（计收）/ RECEIPT（收款）/ PAYMENT（付款）/ EXPENSE（报销）`
- 数据域：`ALL / COMPANY / DEPT / DEPT_TREE / PROJECT / SELF / CUSTOMER`
- 审批业务类型：`EXPENSE / LEAVE / DOCUMENT / PROJECT_INITIATION / PROJECT_CHANGE / PROJECT_ACCEPTANCE / VENDOR_ONBOARD / CONTRACT / CUSTOMER_CHANGE / HANDOVER`
- 客户类型：`ENTERPRISE / GOV / PERSON`；客户等级：`STRATEGY / A / B / C`；客户状态：`LEAD / ACTIVE / DORMANT / BLACKLIST`
- 商机阶段：`NEW / QUALIFIED / OPPORTUNITY / QUOTED / WON / LOST`
- 合同类别：`SALE / PURCHASE / FRAMEWORK / LEASE / LABOR / OTHER`
- 合同状态：`DRAFT / APPROVING / ACTIVE / SIGNED / EXECUTING / CHANGING / EXPIRED / COMPLETED / TERMINATED / ARCHIVED`
- 相对方类型/角色：`CUSTOMER / VENDOR / OTHER`；`PARTY_A / PARTY_B / PARTY_C`
- 收付款计划方向/状态：`RECEIVE / PAY`；`UNPAID / PARTIAL / PAID / OVERDUE`
- 应收/应付状态：`OPEN / PARTIAL / SETTLED / OVERDUE / CANCELED`
- 核销业务类型：`RECEIPT（收款核销）/ PAYMENT（付款核销）`
- 合同变更类型：`AMOUNT / SCHEDULE / CLAUSE / TERMINATE`；用印状态：`UNSEALED / PENDING / SEALED / VOID`
- 投诉状态：`OPEN / CLOSED`；交接状态：`PENDING / APPROVED / REJECTED / CANCELED`
- 报表代码：`OVERVIEW / REVENUE / CASHFLOW / PROFIT / PROJECT_PNL / VENDOR_SPEND / APPROVAL_EFFICIENCY / CUSTOMER_REVENUE / RECEIVABLE_AGING / CONTRACT_EXEC / CUSTOMER_CONCENTRATION / SALES_FUNNEL`

---
