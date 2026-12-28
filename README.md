# 东研智联科技企业运营管理系统

一体化企业运营管理平台：审批流、CRM 客户管理、统一合同中心、项目管理、供应商管理、应收应付与成本预算、经营报表、平台管理。
后端 FastAPI + SQLAlchemy 2.0 + Celery，前端 Vue 3 + Element Plus，生产环境以 Docker Compose 编排。

设计依据：[`docs/企业运营管理系统（EOMS）概要设计文档.md`](docs/企业运营管理系统（EOMS）概要设计文档.md)

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [用户手册](docs/用户手册.md) | 按角色与页面说明登录、审批、项目、供应商、财务、报表与系统管理操作 |
| [部署与运维文档](docs/部署文档.md) | 环境准备、配置、构建启动、HTTPS、升级回滚、备份恢复、监控排障与上线清单 |
| [版本发布记录](release.md) | 版本号规则、版本索引与每个版本的变更说明 |

---

## 1. 技术栈

| 层次 | 选型 |
| --- | --- |
| 后端框架 | FastAPI、Pydantic v2、SQLAlchemy 2.0（同步 Session）、Alembic |
| 数据库 | PostgreSQL 16（生产）/ SQLite（本地降级） |
| 缓存与队列 | Redis 7、Celery（worker / beat） |
| 文件存储 | MinIO（生产）/ 本地文件系统（开发） |
| 前端 | Vue 3、Vite 6、Element Plus、Pinia、Vue Router、ECharts |
| 可观测 | Prometheus、Grafana、Loki + Promtail、JSON 结构化日志（trace_id） |
| 部署 | Docker 多阶段构建、非 root 运行、HEALTHCHECK、Nginx 反代 |

## 2. 功能范围

- **认证与权限**：JWT 双令牌（access 30min / refresh 3d），浏览器会话通过 HttpOnly Cookie（`eoms_at` / `eoms_rt`）下发并配合双提交 CSRF（`eoms_csrf` + `X-CSRF-Token`），脚本/第三方集成仍可用 `Authorization: Bearer`；Redis 黑名单与刷新令牌原子轮换/重放检测，Argon2 密码、图形验证码、登录失败锁定、并发会话上限、首登/过期强制改密；RBAC + 数据域（`ALL / COMPANY / DEPT / DEPT_TREE / PROJECT / SELF / CUSTOMER`），多角色取并集且收敛到公司边界，PostgreSQL RLS 兜底；内置 14 个角色，含销售、销售经理、合同管理员、应收会计、应付会计等专用角色。
- **审批中心**：费用报销、请假、公文发文、合同审批、客户资料变更、客户交接；四级可配置流程（线性四级 + 金额阈值升级 + 节点内加签/会签），支持同意/驳回/转办/加签/撤回/催办/抄送，DB 行锁 + Redis 分布式锁保证并发安全。
- **CRM 客户管理**：客户档案（查重、标签、等级、状态、信用额度与账期）、联系人加密脱敏与明文授权查看、跟进记录、线索/商机/销售漏斗与商机转立项、客户公海与认领/释放、交接流程、关键字段变更审批、黑名单审批与解除、投诉闭环、满意度评价、360° 客户视图、休眠扫描与导出。
- **统一合同中心**：销售/采购/框架/租赁/劳务/其他六类合同，覆盖相对方、项目分摊、收付款计划、附件、用印登记、变更审批、状态流、风险提示与待办；采购合同激活自动生成应付，合同台账导出。
- **项目管理**：立项、变更、验收、结项归档，里程碑与进度，项目成员与数据域联动，版本乐观锁；支持原项目编号。
- **供应商管理**：供应商准入/评价/黑名单、资质证照多文件上传与到期提醒、敏感字段加密与脱敏。
- **应收应付与成本预算**：应收/应付台账与核销（收款核销应收、付款核销应付或 FIFO 自动核销、核销明细只读）、计收确认自动生成应收、采购合同自动生成应付、成本记录（幂等 `record_key`、冲销生成负数流水）、预算占用与阈值预警、会计期间关账校验。
- **经营报表**：12 类报表（经营总览、营收、现金流量、利润、项目损益、供应商支出、审批效率、客户营收分析、应收账龄、合同执行履约、客户集中度、销售漏斗），支持多维筛选、快照生成与 Excel/PDF 导出。
- **平台管理**：用户/角色/部门/字典/参数、审计日志（覆盖业务写操作与登录/登出认证行为）、通知中心、文件中心、看板。

## 3. 目录结构

```
EOMS/
├── app/                    # 后端应用
│   ├── api/v1/             # REST 端点（按业务域拆分）
│   ├── core/               # 配置、鉴权、错误、日志、缓存、数据域
│   ├── models/             # ORM 模型
│   ├── schemas/            # Pydantic 模型
│   ├── services/           # 业务服务（审批、客户、合同、项目、供应商、成本、报表…）
│   ├── workflow/           # 审批引擎与流程定义
│   ├── tasks/              # Celery 异步任务（含客户休眠、合同到期/待办、成本逾期）
│   ├── main.py             # 应用入口、中间件、健康检查、指标
│   └── celery_app.py       # Celery 与 beat 调度
├── migrations/             # Alembic 迁移
├── scripts/
│   ├── create_super_admin.py # 幂等创建超级管理员（默认不重置密码）
│   ├── minio_storage.py    # bucket 初始化、对象备份与恢复
│   └── backup.sh           # 数据库 + 对象存储备份
├── tests/                  # 接口测试与权限隔离专项
├── docs/                   # 概要设计、用户手册、部署与运维文档
├── web/                    # 前端工程（Vite）
├── docker/                 # Dockerfile、entrypoint、nginx.conf
├── deploy/                 # 一键部署/运维脚本、Prometheus/Grafana/Loki/Promtail 配置
├── docker-compose.yml      # 生产编排
├── release.md              # 版本发布记录
├── .env.example            # 本地开发变量模板
├── .env.docker.example     # Docker 部署变量模板
└── .github/workflows/ci.yml
```

## 4. 本地开发

### 4.1 环境要求

- Python 3.10+（生产镜像使用 3.12）
- Node.js 20+
- 可选：PostgreSQL / Redis / MinIO（不启动时自动降级为 SQLite + 进程内缓存 + 本地文件）

### 4.2 后端

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -e ".[dev]"

# 准备环境变量：本地无 PostgreSQL/Redis 时保持相应变量为空
cp .env.example .env
# Windows: copy .env.example .env
```

`.env` 中本地开发建议：

```ini
EOMS_ENV=dev
EOMS_DATABASE_URL=            # 留空 → SQLite .data/eoms.db
EOMS_REDIS_URL=               # 留空 → 进程内缓存/锁
EOMS_CELERY_ALWAYS_EAGER=true # 或保持默认，dev 且无 Redis 时自动 eager
EOMS_STORAGE_BACKEND=local
EOMS_RLS_ENABLED=false        # SQLite 不支持 RLS
```

初始化超级管理员并启动：

```bash
alembic upgrade head
python scripts/create_super_admin.py --company-code EOMS --company-name "公司名称" --username admin
uvicorn app.main:app --host 127.0.0.1 --port 8011 --reload
```

系统不预置任何演示数据、演示账号或默认密码，创建超级管理员时会按提示交互输入强密码。

- Swagger：<http://127.0.0.1:8011/docs>
- 健康检查：`/healthz`（存活）、`/readyz`（依赖就绪）、`/metrics`（Prometheus）

### 4.3 前端

```bash
cd web
npm install
npm run dev
```

访问 <http://127.0.0.1:5180>。Vite 已将 `/api`、`/healthz`、`/readyz` 代理到 `127.0.0.1:8011`。

生产构建：

```bash
npm run build   # 产物在 web/dist
```

### 4.4 初始化超级管理员

系统不包含任何演示数据、默认账号或默认密码。数据库完成迁移后，使用 `scripts/create_super_admin.py` 幂等创建公司、根部门、内置角色、权限点和首个超级管理员：

**Windows 本地**

```powershell
.venv\Scripts\python.exe -m alembic upgrade head

# 按提示输入强密码；可重复执行，已有账号默认不修改原密码
.venv\Scripts\python.exe scripts\create_super_admin.py --company-code EOMS --company-name "公司名称" --username admin

# 仅重置已有账号密码时显式添加
.venv\Scripts\python.exe scripts\create_super_admin.py --company-code EOMS --username admin --reset-password
```

**Docker Compose**

```bash
docker compose exec api alembic upgrade head

# 不要添加 -T，否则无法交互输入密码
docker compose exec api python scripts/create_super_admin.py \
  --company-code EOMS --company-name "公司名称" --username admin
```

安全规则：

- `create_super_admin.py` 会调用 `app/services/iam/bootstrap.py` 补齐权限点、14 个内置角色、菜单与流程定义种子及缺失授权，可重复执行；已有账号默认只补齐超级管理员标志、启用状态和 `ADMIN` 角色，不修改原密码。
- 新账号或 `--reset-password` 需要密码；默认最少 8 位，包含大写字母、小写字母、数字、特殊字符中的至少三类，且不能包含用户名。密码通过交互输入或 `EOMS_ADMIN_PASSWORD` 环境变量提供，不要放在命令行参数中。
- 脚本禁止跨公司接管已有用户名；如用户名已被其他公司占用，请更换用户名后重试。

完整流程、非交互初始化和回滚说明见 [`docs/部署文档.md`](docs/部署文档.md#45-初始化超级管理员)。

## 5. 数据库迁移

```bash
alembic upgrade head                 # 应用迁移
alembic revision --autogenerate -m "描述"  # 生成迁移
alembic downgrade -1                 # 回退一版
```

容器内由 `docker/entrypoint.sh` 自动执行，并使用 PostgreSQL 咨询锁串行化多副本迁移。

## 6. 测试与质量

```bash
pytest                                   # 全量接口测试（当前 169 项）
pytest --cov=app --cov-report=term       # 覆盖率（CI 阈值 80%）
pytest tests/test_03_scope.py -q         # 数据域/越权专项
pytest tests/test_16_v11_crm_contract_finance.py -q  # CRM/合同中心/财务专项（18 项）
ruff check .                             # 静态检查
ruff format --check .                    # 格式检查（如启用）
mypy app                                 # 类型检查
```

测试基座 `tests/conftest.py` 会自动创建独立临时 SQLite，并由 `tests/support/seed_fixtures.py` 写入仅用于回归测试的固定数据，不会污染本地数据或生产库。

数据库迁移当前 head 为 `e1f2a3b4c5d6`（V1.6 原编号/资质多文件迁移，基于 `d9e4f2a6b8c1` 的 CRM/合同中心/应收应付增量）；`alembic upgrade head` 会自动按序执行。

## 7. Docker 部署

### 7.1 一键部署（Ubuntu 22.04，推荐）

```bash
git clone <仓库地址> /opt/eoms
cd /opt/eoms
sudo bash deploy/install.sh
```

脚本会自动完成：

1. 安装 Docker Engine、Buildx 与 Compose v2（`--cn-mirror` 使用国内软件源与镜像加速）；
2. 生成 `.env` 并随机生成数据库、MinIO、Grafana、JWT、AES 全部密钥，权限 `600`；
3. 构建镜像并启动 `db / redis / minio / api / worker / beat / nginx`（默认含监控组件）；
4. 等待 `/healthz` 通过，系统不写入任何演示数据；首次登录前需按提示初始化超级管理员；
5. 安装 `eoms` 运维命令，日常启停、升级、备份、日志一条命令完成。

常用参数：

| 参数 | 说明 |
| --- | --- |
| `--port 8080` | 修改对外端口（默认 80） |
| `--domain eoms.example.com` | 使用域名访问 |
| `--origin https://eoms.example.com` | 由外部网关终止 TLS，自动启用安全 Cookie |
| `--minimal` | 不启动 Prometheus/Grafana/Loki/Promtail，降低资源占用 |
| `--cn-mirror` | 国内网络加速（Docker、pip、npm） |
| `--skip-docker-install` | 已自行安装 Docker 时跳过安装；与 `--cn-mirror` 同用时仍配置镜像加速 |

示例：

```bash
# 内网 8080 端口，国内网络
sudo bash deploy/install.sh --port 8080 --cn-mirror

# 已由云负载均衡提供 HTTPS，EOMS 只监听内网
sudo bash deploy/install.sh --origin https://eoms.example.com --port 8080

# 轻量部署，不启用监控
sudo bash deploy/install.sh --minimal
```

> 重复执行安装脚本是安全的：已有 `.env` 的密钥与数据不会被重置，仅重建镜像并滚动启动。
>
> V1.2.2 起，pip 自身升级与项目依赖安装统一使用 `PIP_INDEX_URL`；国内网络请使用 `--cn-mirror`，避免 pip 升级阶段绕过镜像源直连 PyPI。
>
> V1.2.3 起，`--skip-docker-install` 与 `--cn-mirror` 可同时使用；脚本只跳过 Docker 安装，仍会配置 Docker 镜像加速。
>
> V1.2.4 起，已有 `/etc/docker/daemon.json` 时会安全合并 `registry-mirrors`，保留其他配置并自动备份。
>
> V1.2.5 起，国内部署会为 MinIO 显式选择加速镜像地址并写入 `.env`，避免 Docker Hub 回退导致拉取失败。
>
> V1.2.6 起，MinIO 固定到历史 release，并优先使用仍可访问的国内缓存镜像，不再使用已失效的 `latest`。
>
> V1.2.7 起，bucket 初始化、备份与恢复复用 `eoms-api` 镜像中的 Python MinIO SDK，不再依赖独立的 `minio/mc` 镜像。
>
> V1.2.8 起，部署前会检查 HTTP、Prometheus 与 Grafana 端口冲突；监控端口可在 `.env` 中通过 `PROMETHEUS_PORT`、`GRAFANA_PORT` 调整。
>
> V1.2.9 起，营收报表严格按所选期间/项目/客户维度分组，兼容 PostgreSQL 的严格分组校验，修复测试基座数据初始化与报表快照生成时的 `GroupingError`。
>
> V1.2.10 起，刷新与登出接口兼容空请求体，前端刷新/登出统一发送 `{}`；仅刷新接口 401 会判定登录过期，422、5xx 与网络异常保留会话并提示“会话刷新失败”，同时消除并发认证失败的重复跳转与提示。
>
> V1.2.11 修复幂等中间件重建响应时覆盖同名 `Set-Cookie` 的问题。旧版登录请求经过幂等中间件后只写入 `eoms_csrf`，导致浏览器沿用旧 Access/Refresh Token 并立即掉线；认证接口现已跳过业务幂等，登录、刷新和登出会完整返回全部会话 Cookie 指令。
>
> V1.3.0 新增 `create_super_admin.py`，幂等创建超级管理员且默认不修改已有密码；旧版演示租户清理脚本已在 V1.6.0 移除。
>
> V1.3.1 修复登录时用户名或密码错误没有提示的问题；登录接口现在显示“用户名或者密码错误，请重新输入或者联系管理员”，其他接口的会话过期处理保持不变。
>
> V1.4.0 统一东研智联公司 Logo 与“东研智联科技企业运营管理系统”名称，登录页左侧升级为公司简介和四大业务图文展示。
>
> V1.4.1 将登录页“数字化与智能化技术服务企业”标题改为单行显示，并提高四张业务图片高度。
>
> V1.6.0 新增合同“原合同编号”、项目“原项目编号”字段；供应商资质证照支持任意类型多文件上传；所有操作（含登录、登录失败、登出）写入系统审计日志；增强旧浏览器兼容性与系统稳定性；彻底移除演示数据、演示账号及演示脚本。同时集成 V1.1 增量：CRM 客户管理、统一合同中心、应收/应付与核销、5 个扩展报表（共 12 类）、`CUSTOMER` 数据域与 5 个新增角色、合同/客户变更/交接流程；升级时需执行迁移并重启 `worker`/`beat`。

### 7.2 手动部署

详细步骤、TLS、升级回滚与排障见 [`docs/部署文档.md`](docs/部署文档.md)。

```bash
cp .env.docker.example .env
```

必须替换的变量：

| 变量 | 说明 |
| --- | --- |
| `POSTGRES_PASSWORD` | PostgreSQL 密码 |
| `MINIO_ROOT_PASSWORD` | MinIO 密码 |
| `GRAFANA_ADMIN_PASSWORD` | Grafana 管理员密码 |
| `EOMS_SECRET_KEY` | JWT/会话签名密钥（建议 48 字节随机） |
| `EOMS_AES_KEY` | 敏感字段加密密钥（32 字节 base64） |

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "import base64,os; print(base64.b64encode(os.urandom(32)).decode())"
```

> 手动部署且暂时使用 HTTP 访问时，需将 `EOMS_COOKIE_SECURE` 改为 `false`，否则浏览器不会保存会话 Cookie，表现为登录后立即掉线；正式环境请配置 HTTPS 并保持 `true`。

### 7.3 构建与启动

```bash
docker compose build
docker compose up -d
docker compose ps
```

后端构建默认使用 `https://pypi.org/simple`，可在 `.env` 中通过 `PIP_INDEX_URL` 修改。pip 自身升级与项目依赖均使用该地址，并启用 120 秒读取超时、5 次重试和 BuildKit pip 缓存。若日志出现 `files.pythonhosted.org` 读取超时，国内服务器可执行：

```bash
sudo bash deploy/install.sh --skip-docker-install --cn-mirror
```

首次启动后初始化超级管理员（系统不写入演示数据）：

```bash
docker compose exec api python scripts/create_super_admin.py \
  --company-code EOMS --company-name "公司名称" --username admin
```

访问：<http://localhost>（`HTTP_PORT` 可改）。

### 7.4 服务与端口

| 服务 | 说明 | 对外端口 |
| --- | --- | --- |
| `nginx` | SPA 静态资源 + `/api` 反向代理 | `${HTTP_PORT:-80}` |
| `api` | FastAPI（uvicorn，默认 2 worker，可扩容） | 仅容器网络 8000 |
| `worker` | Celery worker（通知/报表/文件） | — |
| `beat` | Celery beat 定时任务 | — |
| `db` | PostgreSQL 16（数据卷持久化） | 不暴露 |
| `redis` | Redis 7（AOF） | 不暴露 |
| `minio` | MinIO 对象存储 | 不暴露 |
| `prometheus` | 指标采集（`monitoring` profile） | `127.0.0.1:${PROMETHEUS_PORT:-9090}` |
| `grafana` | 监控面板（`monitoring` profile） | `127.0.0.1:${GRAFANA_PORT:-3000}` |
| `loki` / `promtail` | 日志聚合/采集（`monitoring` profile） | 不暴露 |

> 监控组件通过 Compose profile `monitoring` 控制，由 `.env` 中的 `COMPOSE_PROFILES` 决定是否启动。

扩容 API：

```bash
docker compose up -d --scale api=3
```

`api` 无状态且不设固定容器名，Nginx 通过 Docker DNS 动态解析副本。

### 7.5 常用运维命令

一键部署会自动安装 `eoms` 命令：

```bash
eoms status          # 容器与健康状态
eoms info            # 访问地址、端口、监控状态
eoms logs api        # 跟踪日志（默认 api nginx）
eoms restart         # 重启 api/worker/beat/nginx
eoms update          # 备份 + 拉取代码 + 重建 + 滚动启动
eoms backup          # 数据库 + 对象存储备份
eoms restore backups/eoms-20260101-020000.tar.gz
eoms monitoring enable|disable|status
eoms doctor          # 环境诊断
```

未安装 `eoms` 时仍可直接使用 Compose：

```bash
docker compose logs -f api worker
docker compose exec api alembic current
docker compose exec db psql -U eoms -d eoms
docker compose restart api worker beat
docker compose down            # 保留数据卷
docker compose down -v         # 危险：删除数据卷
```

## 8. 监控与日志

- Prometheus 指标：`http_requests_total`、`http_request_duration_seconds_bucket`、`http_requests_inprogress`、`process_*`。
- 预置告警（`deploy/prometheus/alerts.yml`）：实例不可达、5xx 比例 > 2%、P95 > 1.5s、在途请求 > 100、抓取目标缺失。
- Grafana 自动加载 `EOMS 运营概览` 面板（存活、5xx、QPS、延迟分位、热点接口、内存、异常日志、日志级别趋势）。
- 日志为单行 JSON，含 `trace_id / user_id / username / ip / path / status / duration_ms`，Promtail 采集容器 stdout 推送 Loki。
- 前端请求会携带 `X-Trace-Id`，Nginx 透传并可回写响应头，便于端到端排查。

## 9. 备份与恢复

备份（PostgreSQL 自定义格式 + MinIO 镜像 + SHA256，默认保留 30 天）：

```bash
./scripts/backup.sh
# 自定义目录/保留天数
EOMS_BACKUP_DIR=/data/backups EOMS_BACKUP_RETENTION_DAYS=60 ./scripts/backup.sh
```

产物：`backups/eoms-YYYYmmdd-HHMMSS.tar.gz` 与 `.sha256`。

恢复：

```bash
# 1. 解包
tar -xzf backups/eoms-20260101-023000.tar.gz -C /tmp/eoms-restore

# 2. 恢复数据库（会覆盖同名对象）
docker compose exec -T db pg_restore -U eoms -d eoms --clean --if-exists --no-owner \
    < /tmp/eoms-restore/db.dump

# 3. 恢复对象存储
docker compose run --rm --no-deps \
    -e MINIO_ENDPOINT=minio:9000 \
    -e MINIO_ROOT_USER=eoms -e MINIO_ROOT_PASSWORD='***' -e MINIO_BUCKET=eoms \
    -v /tmp/eoms-restore/minio:/backup \
    --entrypoint /opt/venv/bin/python \
    minio-init /app/scripts/minio_storage.py restore /backup

# 4. 重启应用
docker compose restart api worker beat
```

建议每季度做一次恢复演练，并校验 `.sha256`。

## 10. 安全要点

- 密钥只通过环境变量/外部 KMS 注入，不写入镜像与仓库；`.env*` 已在 `.gitignore` / `.dockerignore` 中排除。
- 密码使用 Argon2 哈希；手机号、身份证等敏感字段 AES 加密存储，接口按权限脱敏。
- 统一错误响应 `{code,msg,data,trace_id}`；业务规则错误返回 HTTP 422 + `code=3000`，未授权 401/403。
- 写接口支持 `Idempotency-Key`，成本入账使用唯一 `record_key`，付款/报销防重复。
- 生产开启 `EOMS_RLS_ENABLED=true`，在数据库层按公司隔离；应用层数据域仍为第一道防线。
- Nginx 已配置 CSP、`X-Content-Type-Options`、`X-Frame-Options`、Referrer-Policy，上传限制 32MB。

## 11. CI

`.github/workflows/ci.yml` 在 push / PR 时执行：

1. `ruff check` + `mypy`
2. `pytest --cov=app`（覆盖率阈值 80%）
3. 前端 `npm ci && npm run build`
4. 构建后端与前端镜像
5. 在 PostgreSQL 服务上执行 `alembic upgrade head`（并校验模型与迁移一致），随后运行 `create_super_admin.py` 校验权限引导与报表快照生成
6. 构建后端/前端镜像，以 Docker 容器连接 PostgreSQL + Redis 启动 API，冒烟检查 `/healthz`、`/readyz`、验证码与 OpenAPI

## 12. 常见问题

| 现象 | 处理 |
| --- | --- |
| 启动报数据库连接失败 | 检查 `EOMS_DATABASE_URL`；本地留空使用 SQLite；容器内确认 `db` 健康 |
| 上传文件失败 | 本地确认 `EOMS_STORAGE_BACKEND=local` 且 `.data/storage` 可写；容器确认 MinIO 与 `minio-init` 成功 |
| 异步任务不执行 | 本地可设 `EOMS_CELERY_ALWAYS_EAGER=true`；容器检查 `redis` 与 `worker` 日志 |
| 登录提示锁定 | 等待 `EOMS_LOGIN_LOCK_MINUTES`，或清理 Redis 中登录失败计数 |
| 用户名不存在或密码错误但没有提示 | 升级到 V1.3.1 并同时重建 API/前端；确认登录接口返回 401 且页面显示“用户名或者密码错误，请重新输入或者联系管理员” |
| 登录成功后立即提示“登录已过期”或刷新页面回登录页 | V1.2.10 及更早版本的幂等中间件可能丢失同名 `Set-Cookie`，仅保留 CSRF Cookie | 升级到 V1.2.11 并同时重建 API/前端；确认登录响应包含 `eoms_at`、`eoms_rt`、`eoms_csrf` 三个 `Set-Cookie`。清除旧 Cookie 后重新登录 |
| 前端 401 循环 | 先查看 `/api/v1/auth/refresh` 的状态码：401 表示刷新凭证失效，应重新登录；422 表示请求体或参数契约异常，5xx/网络异常表示刷新服务暂不可用。V1.2.10 起后两类不会误报登录过期。必要时清除 `eoms_at` / `eoms_rt` / `eoms_csrf` 后重新登录，并确认后端时间与 `EOMS_TIMEZONE` 一致 |
| 刷新或登出返回 422 `Field required` | 使用 V1.2.10 或更新版本；旧版前端发送空请求体与后端 DTO 不兼容 | 重建前后端；刷新与登出应发送 `{}`，新后端也兼容完全省略请求体 |
| 写操作返回 403「CSRF 校验失败」 | 前端需带 `X-CSRF-Token`（值取自 `eoms_csrf` Cookie）；跨域部署检查 CORS 是否放行该请求头 |
| HTTPS 下登录后立即掉线 | 确认 `EOMS_COOKIE_SECURE=true` 且反代透传 `X-Forwarded-Proto`，Cookie 未被浏览器丢弃 |
| 数据异常 | 系统不提供演示数据初始化/清理脚本；请先备份数据库与对象存储，再通过审计日志与数据库排查。不要在生产库执行任何重置操作 |
| 空业务库无法登录 | 完成 `alembic upgrade head` 后运行 `python scripts/create_super_admin.py --company-code EOMS --company-name "公司名称" --username admin`，按提示输入强密码 |
| Docker 构建提示 `files.pythonhosted.org` 读取超时 | 使用 V1.2.2 或更新版本的 Dockerfile；国内服务器执行 `sudo bash deploy/install.sh --skip-docker-install --cn-mirror` |
| 启动时拉取 `minio/mc` 等镜像提示超时、denied 或 manifest unknown | 使用 V1.2.7 或更新版本；初始化与备份恢复已改用 `eoms-api` 内置 SDK，只需拉取 MinIO 服务镜像。执行 `sudo bash deploy/install.sh --skip-docker-install --cn-mirror` |
| 启动时报 `address already in use` | HTTP 或监控端口被其他应用占用 | HTTP 端口使用 `--port N`；在 `.env` 修改 `PROMETHEUS_PORT`、`GRAFANA_PORT`，并同步 `GRAFANA_ROOT_URL` 后重试。不需要监控时可加 `--minimal` |
| 升级后找不到应收/应付/核销页面入口 | 当前左侧菜单未预置这三个页面，仅配置了路由（需 `finance:view`） | 直接访问 `/finance/receivables`、`/finance/payables`、`/finance/settlements`，或通过收款/付款管理、核销记录页跳转按钮及收款/付款表单中的核销对象选择进入；并确认账号具备对应权限 |
| 升级后客户/合同审批或定时任务不生效 | 迁移未完成、权限种子未补齐或 worker/beat 未加载新任务 | 执行 `alembic upgrade head` 至 `e1f2a3b4c5d6`，重新运行 `create_super_admin.py` 补齐权限与流程种子，并重启 `api`、`worker`、`beat` |

## 13. 版本维护

- 每次功能开发、功能变更、问题修复或功能完善，都必须在 `release.md` 新增独立版本条目，并在版本索引顶部登记。
- 功能新增或功能变更默认递增第二位版本号，并将第三位修订号归零。
- 问题修复或功能完善默认递增第三位修订号。
- 同一次发布同时包含多类变更时，按较高优先级确定版本号；详细格式与记录要求见 [`release.md`](release.md)。

## 14. 许可

Proprietary. 未经授权不得分发。
