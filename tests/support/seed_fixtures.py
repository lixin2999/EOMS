"""测试基座数据构造（仅在自动化测试临时库中使用，不包含任何演示脚本或生产入口）。

测试会先重置临时 SQLite，再写入固定回归数据。
"""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import models  # noqa: E402,F401  注册模型
from app.core.config import settings
from app.core.security import encrypt_text, hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models.approval import Document, Expense, ExpenseItem, Leave, LeaveBalance
from app.models.contract import (
    ContractChange,
    ContractParty,
    ContractPaymentPlan,
    ContractProject,
    ContractTodo,
)
from app.models.customer import (
    CustomerComplaint,
    CustomerContact,
    CustomerCredit,
    CustomerFollow,
    CustomerHandover,
    CustomerLead,
    CustomerOpportunity,
    CustomerSatisfaction,
)
from app.models.finance import Account, Budget, Payment, Period, Receipt, RevenueConfirm
from app.models.iam import Company, Dept, Permission, Role, RolePermission, SysConfig, SysDict, User
from app.models.platform import Customer, Notification, Sequence
from app.models.project import (
    WBS,
    Acceptance,
    Change,
    Issue,
    Milestone,
    Project,
    ProjectMember,
    ProjectReport,
    Risk,
    Task,
)
from app.models.vendor import (
    Contract,
    Evaluation,
    Vendor,
    VendorBank,
    VendorContact,
    VendorLicense,
    VendorProject,
)
from app.models.workflow import WorkflowDefinition, WorkflowInstance, WorkflowRecord, WorkflowTask
from app.services.cost import payable as payable_service
from app.services.cost import receivable as receivable_service
from app.services.cost.ledger import record_cost
from app.services.customer import crm as crm_service
from app.services.report.pnl import generate_project_pnl
from app.services.report.service import generate_company_snapshots
from app.utils.datetime import now, today
from app.workflow.definitions import DEFAULT_DEFINITIONS

DEMO_PASSWORD = "Eoms@2026"
DEMO_COMPANY_NAME = "示例建设科技有限公司"

MENUS: list[tuple[str, str, str | None, str | None, str | None, str | None, int]] = [
    ("dashboard", "工作台", None, "/dashboard", "dashboard/index", "Odometer", 1),
    ("menu:approval", "审批中心", None, None, None, "Stamp", 10),
    ("approval:expense", "费用报销", "menu:approval", "/approvals/expenses", "approvals/Expenses", "Money", 11),
    ("approval:leave", "请假管理", "menu:approval", "/approvals/leaves", "approvals/Leaves", "Calendar", 12),
    ("approval:document", "文件审批", "menu:approval", "/approvals/documents", "approvals/Documents", "Document", 13),
    ("workflow:task", "我的待办", "menu:approval", "/approvals/tasks", "approvals/Tasks", "List", 14),
    ("workflow:instance", "流程实例", "menu:approval", "/approvals/instances", "approvals/Instances", "Connection", 15),
    ("project:view", "项目管理", None, "/projects", "projects/Index", "Folder", 20),
    ("customer:view", "客户管理", None, "/customers", "customers/Index", "UserFilled", 25),
    ("vendor:view", "供应商管理", None, "/vendors", "vendors/Index", "OfficeBuilding", 30),
    ("contract:view", "合同管理", None, "/contracts", "contracts/Index", "Tickets", 40),
    ("menu:finance", "财务管理", None, None, None, "Coin", 50),
    ("finance:cost", "成本台账", "menu:finance", "/finance/costs", "finance/Costs", "DataLine", 51),
    ("finance:payment", "付款管理", "menu:finance", "/finance/payments", "finance/Payments", "Wallet", 52),
    ("finance:receipt", "收款管理", "menu:finance", "/finance/receipts", "finance/Receipts", "CreditCard", 53),
    ("finance:revenue", "计收确认", "menu:finance", "/finance/revenue", "finance/Revenue", "TrendCharts", 54),
    ("finance:budget", "预算管理", "menu:finance", "/finance/budgets", "finance/Budgets", "PieChart", 55),
    ("finance:period", "财务期间", "menu:finance", "/finance/periods", "finance/Periods", "Calendar", 56),
    ("report:view", "报表中心", None, "/reports", "reports/Index", "BarChart", 60),
    ("menu:system", "系统管理", None, None, None, "Setting", 90),
    ("system:user", "用户管理", "menu:system", "/system/users", "system/Users", "User", 91),
    ("system:role", "角色权限", "menu:system", "/system/roles", "system/Roles", "Key", 92),
    ("system:dept", "部门管理", "menu:system", "/system/depts", "system/Depts", "Grid", 93),
    ("workflow:definition", "流程配置", "menu:system", "/system/workflows", "system/Workflows", "Share", 94),
    ("system:audit", "审计日志", "menu:system", "/system/audit", "system/Audit", "Notebook", 95),
    ("system:config", "系统配置", "menu:system", "/system/config", "system/Config", "Tools", 96),
    ("system:password", "修改密码", "menu:system", "/system/password", "system/Password", "Lock", 97),
]

APIS: list[tuple[str, str]] = [
    ("project:create", "新建项目"),
    ("project:manage", "项目维护"),
    ("project:change", "项目变更"),
    ("project:acceptance", "项目验收"),
    ("project:close", "项目关闭"),
    ("project:force-close", "强制关闭项目"),
    ("vendor:create", "新建供应商"),
    ("vendor:manage", "供应商维护"),
    ("vendor:evaluate", "供应商评价"),
    ("vendor:sensitive", "查看敏感信息"),
    ("contract:manage", "合同维护"),
    ("finance:view", "财务数据查看"),
    ("report:export", "报表导出"),
    ("report:snapshot", "生成报表快照"),
    ("file:view", "文件查看"),
    ("file:upload", "文件上传"),
    ("file:delete", "文件删除"),
    ("customer:create", "新建客户"),
    ("customer:manage", "客户维护"),
    ("customer:contact:view_plain", "查看联系人明文"),
    ("customer:blacklist", "客户拉黑"),
    ("customer:export", "客户导出"),
    ("contract:create", "新建合同"),
    ("contract:seal", "合同用印"),
    ("contract:change", "合同变更"),
    ("contract:export", "合同导出"),
    ("finance:receivable:manage", "应收管理"),
    ("finance:payable:manage", "应付管理"),
]

ROLE_SPECS: list[tuple[str, str, str, str]] = [
    ("ADMIN", "系统管理员", "ALL", "系统管理员：全部权限"),
    ("DIRECTOR", "董事", "ALL", "董事：全局查看与决策审批"),
    ("MANAGER", "总经理/经理", "DEPT_TREE", "经理：本部门及下级部门"),
    ("DEPT_LEADER", "部门负责人", "DEPT", "部门负责人：本部门"),
    ("FINANCE", "财务专员", "COMPANY", "财务：全公司财务数据"),
    ("PM", "项目经理", "PROJECT", "项目经理：所负责项目"),
    ("PURCHASE", "采购专员", "COMPANY", "采购：供应商与合同"),
    ("AUDITOR", "审计员", "COMPANY", "审计：全公司只读"),
    ("EMPLOYEE", "发起人（员工）", "SELF", "员工：仅本人数据"),
    ("SALES", "客户经理/销售", "SELF", "销售：本人客户与商机"),
    ("SALES_MANAGER", "销售主管", "DEPT_TREE", "销售主管：本部门及下级客户"),
    ("CONTRACT_ADMIN", "合同管理员", "COMPANY", "合同管理员：合同全生命周期管理"),
    ("AR_ACCOUNTANT", "应收会计", "COMPANY", "应收会计：应收与收款核销"),
    ("AP_ACCOUNTANT", "应付会计", "COMPANY", "应付会计：应付与付款核销"),
]

APPROVAL_ITEMS = ["approval:expense", "approval:leave", "approval:document"]
WORKFLOW_ITEMS = ["workflow:task", "workflow:instance"]
FINANCE_ITEMS = [
    "finance:cost",
    "finance:payment",
    "finance:receipt",
    "finance:revenue",
    "finance:budget",
    "finance:period",
]
FILE_ALL = ["file:view", "file:upload", "file:delete"]

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "DIRECTOR": [
        "dashboard",
        "menu:approval",
        *APPROVAL_ITEMS,
        *WORKFLOW_ITEMS,
        "project:view",
        "vendor:view",
        "contract:view",
        "menu:finance",
        *FINANCE_ITEMS,
        "report:view",
        "system:audit",
        *FILE_ALL,
        "project:create",
        "project:manage",
        "project:change",
        "project:acceptance",
        "project:close",
        "vendor:create",
        "vendor:manage",
        "vendor:evaluate",
        "vendor:sensitive",
        "contract:manage",
        "finance:view",
        "report:export",
        "report:snapshot",
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:contact:view_plain",
        "customer:blacklist",
        "customer:export",
        "contract:create",
        "contract:seal",
        "contract:change",
        "contract:export",
        "finance:receivable:manage",
        "finance:payable:manage",
    ],
    "MANAGER": [
        "dashboard",
        "menu:approval",
        *APPROVAL_ITEMS,
        *WORKFLOW_ITEMS,
        "project:view",
        "project:create",
        "project:manage",
        "project:change",
        "project:acceptance",
        "project:close",
        "vendor:view",
        "vendor:create",
        "vendor:manage",
        "vendor:evaluate",
        "contract:view",
        "menu:finance",
        "finance:view",
        "finance:cost",
        "finance:budget",
        "report:view",
        "report:export",
        "file:view",
        "file:upload",
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:export",
        "contract:create",
        "contract:seal",
        "contract:change",
        "contract:export",
        "finance:receivable:manage",
        "finance:payable:manage",
    ],
    "DEPT_LEADER": [
        "dashboard",
        "menu:approval",
        *APPROVAL_ITEMS,
        "workflow:task",
        "workflow:instance",
        "project:view",
        "project:manage",
        "project:change",
        "vendor:view",
        "contract:view",
        "finance:view",
        "finance:cost",
        "report:view",
        "file:view",
        "file:upload",
        "customer:view",
        "customer:create",
        "customer:manage",
        "contract:create",
        "contract:export",
    ],
    "FINANCE": [
        "dashboard",
        "menu:approval",
        *APPROVAL_ITEMS,
        *WORKFLOW_ITEMS,
        "project:view",
        "vendor:view",
        "contract:view",
        "menu:finance",
        *FINANCE_ITEMS,
        "finance:view",
        "report:view",
        "report:export",
        "report:snapshot",
        "system:audit",
        *FILE_ALL,
        "customer:view",
        "customer:export",
        "contract:export",
        "finance:receivable:manage",
        "finance:payable:manage",
    ],
    "PM": [
        "dashboard",
        "menu:approval",
        *APPROVAL_ITEMS,
        "workflow:task",
        "workflow:instance",
        "project:view",
        "project:create",
        "project:manage",
        "project:change",
        "project:acceptance",
        "project:close",
        "vendor:view",
        "vendor:create",
        "vendor:manage",
        "vendor:evaluate",
        "vendor:sensitive",
        "contract:view",
        "menu:finance",
        "finance:view",
        "finance:cost",
        "finance:budget",
        "report:view",
        "report:export",
        *FILE_ALL,
        "customer:view",
        "contract:create",
    ],
    "PURCHASE": [
        "dashboard",
        "menu:approval",
        *APPROVAL_ITEMS,
        "workflow:task",
        "workflow:instance",
        "vendor:view",
        "vendor:create",
        "vendor:manage",
        "vendor:evaluate",
        "vendor:sensitive",
        "contract:view",
        "contract:manage",
        "project:view",
        "finance:view",
        "report:view",
        "file:view",
        "file:upload",
        "contract:create",
        "contract:change",
        "contract:export",
    ],
    "AUDITOR": [
        "dashboard",
        "workflow:instance",
        "project:view",
        "vendor:view",
        "contract:view",
        "menu:finance",
        *FINANCE_ITEMS,
        "finance:view",
        "report:view",
        "report:export",
        "system:audit",
        "file:view",
        "customer:view",
        "contract:export",
    ],
    "EMPLOYEE": [
        "dashboard",
        "approval:expense",
        "approval:leave",
        "approval:document",
        "workflow:task",
        "file:view",
        "file:upload",
    ],
    "SALES": [
        "dashboard",
        "menu:approval",
        "approval:expense",
        "approval:leave",
        "approval:document",
        "workflow:task",
        "workflow:instance",
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:contact:view_plain",
        "contract:view",
        "contract:create",
        "project:view",
        "report:view",
        "file:view",
        "file:upload",
    ],
    "SALES_MANAGER": [
        "dashboard",
        "menu:approval",
        "approval:expense",
        "approval:leave",
        "approval:document",
        "workflow:task",
        "workflow:instance",
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:contact:view_plain",
        "customer:blacklist",
        "customer:export",
        "contract:view",
        "contract:create",
        "contract:export",
        "project:view",
        "report:view",
        "report:export",
        "file:view",
        "file:upload",
    ],
    "CONTRACT_ADMIN": [
        "dashboard",
        "menu:approval",
        "approval:document",
        "workflow:task",
        "workflow:instance",
        "customer:view",
        "vendor:view",
        "project:view",
        "contract:view",
        "contract:create",
        "contract:manage",
        "contract:seal",
        "contract:change",
        "contract:export",
        "report:view",
        "file:view",
        "file:upload",
        "file:delete",
    ],
    "AR_ACCOUNTANT": [
        "dashboard",
        "menu:finance",
        "finance:view",
        "finance:receipt",
        "finance:revenue",
        "finance:receivable:manage",
        "customer:view",
        "contract:view",
        "report:view",
        "file:view",
        "file:upload",
    ],
    "AP_ACCOUNTANT": [
        "dashboard",
        "menu:finance",
        "finance:view",
        "finance:payment",
        "finance:cost",
        "finance:payable:manage",
        "vendor:view",
        "contract:view",
        "report:view",
        "file:view",
        "file:upload",
    ],
}


def _d(value: str | date | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _month(month: int, day: int = 15, year: int = 2026) -> date:
    return date(year, month, min(day, 28))


def reset_database() -> None:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    print("[seed] 数据库已重置")

def ensure_database() -> None:
    Base.metadata.create_all(bind=engine)


def _sync_sequence(db: Session, name: str, current: int) -> None:
    row = db.execute(select(Sequence).where(Sequence.name == name)).scalar_one_or_none()
    if row is None:
        db.add(Sequence(name=name, current=current))
    elif int(row.current) < current:
        row.current = current


def sync_sequences(db: Session, company_code: str) -> None:
    """把演示数据里硬编码的业务编号回填到序列表，避免新建业务单据时重号。"""
    from sqlalchemy import func

    year = today().year
    code_upper = company_code.upper()
    prefix = f"PRJ-{year}-{code_upper}-"
    max_no = db.execute(select(func.max(Project.no)).where(Project.no.like(f"{prefix}%"))).scalar()
    if max_no:
        _sync_sequence(db, f"PRJ:{year}:{code_upper}", int(str(max_no).rsplit("-", 1)[-1]))
    # 合同中心编号：next_no(db, f"HT-{year}-{公司码}-{类别码}") 未传 period/company_code，序列名即该前缀
    for category_code in ("XS", "CG", "KJ", "ZL", "LW", "QT"):
        contract_prefix = f"HT-{year}-{code_upper}-{category_code}"
        max_contract = db.execute(
            select(func.max(Contract.no)).where(Contract.no.like(f"{contract_prefix}-%"))
        ).scalar()
        if max_contract:
            _sync_sequence(db, contract_prefix, int(str(max_contract).rsplit("-", 1)[-1]))
    db.flush()


def seed_permissions(db: Session) -> dict[str, Permission]:
    existing = {row.code: row for row in db.execute(select(Permission)).scalars().all()}
    created: dict[str, Permission] = {}
    for code, name, parent_code, path, component, icon, order in MENUS:
        row = existing.get(code)
        if row is None:
            row = Permission(
                code=code,
                name=name,
                type="menu",
                path=path,
                component=component,
                icon=icon,
                sort=order,
                visible=True,
            )
            db.add(row)
            db.flush()
        row.parent_id = created[parent_code].id if parent_code and parent_code in created else (
            existing[parent_code].id if parent_code and parent_code in existing else None
        )
        created[code] = row
    for index, (code, name) in enumerate(APIS):
        row = existing.get(code)
        if row is None:
            row = Permission(code=code, name=name, type="api", sort=100 + index, visible=False)
            db.add(row)
            db.flush()
        created[code] = row
    db.flush()
    return created


def seed_roles(db: Session, perms: dict[str, Permission]) -> dict[str, Role]:
    result: dict[str, Role] = {}
    admin = Role(
        company_id=None,
        code="ADMIN",
        name="系统管理员",
        data_scope="ALL",
        is_builtin=True,
        remark="系统内置超级管理员",
    )
    db.add(admin)
    db.flush()
    result["ADMIN"] = admin
    for code, name, scope, remark in ROLE_SPECS:
        if code == "ADMIN":
            continue
        role = Role(company_id=None, code=code, name=name, data_scope=scope, is_builtin=True, remark=remark)
        db.add(role)
        db.flush()
        result[code] = role
    all_codes = [*[item[0] for item in MENUS], *[item[0] for item in APIS]]
    for code, role in result.items():
        codes = all_codes if code == "ADMIN" else ROLE_PERMISSIONS.get(code, [])
        for perm_code in codes:
            perm = perms.get(perm_code)
            if perm is None:
                continue
            db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.flush()
    return result


def seed_company_users(db: Session, roles: dict[str, Role]) -> tuple[Company, dict[str, Dept], dict[str, User]]:
    company = Company(
        name=DEMO_COMPANY_NAME,
        code="TEST",
        tax_no="91310000MA1FL8X24P",
        address="上海市浦东新区世纪大道 1000 号",
        contact="021-68888888",
        status="ACTIVE",
    )
    db.add(company)
    db.flush()

    root = Dept(company_id=company.id, name="总部", code="HQ", path="/", sort=1)
    db.add(root)
    db.flush()
    root.path = f"/{root.id}/"

    specs = [
        ("GEN", "综合管理部"),
        ("FIN", "财务部"),
        ("PMO", "项目管理部"),
        ("PUR", "采购部"),
        ("TECH", "技术部"),
        ("MKT", "市场部"),
    ]
    depts: dict[str, Dept] = {"HQ": root}
    for index, (code, name) in enumerate(specs, start=2):
        dept = Dept(company_id=company.id, parent_id=root.id, name=name, code=code, path="/", sort=index)
        db.add(dept)
        db.flush()
        dept.path = f"/{root.id}/{dept.id}/"
        depts[code] = dept
    db.flush()

    user_specs = [
        ("admin", "系统管理员", None, "ADMIN", None),
        ("director", "陈董事", None, "DIRECTOR", "总经理办公室"),
        ("manager", "王经理", "PMO", "MANAGER", "项目管理部经理"),
        ("leader", "李主管", "TECH", "DEPT_LEADER", "技术部负责人"),
        ("pm", "张项目经理", "PMO", "PM", "高级项目经理"),
        ("finance", "赵会计", "FIN", "FINANCE", "财务专员"),
        ("purchase", "孙采购", "PUR", "PURCHASE", "采购专员"),
        ("employee", "周员工", "TECH", "EMPLOYEE", "实施工程师"),
        ("auditor", "吴审计", "GEN", "AUDITOR", "内审专员"),
        ("sales", "钱销售", "MKT", "SALES", "客户经理"),
        ("sales_mgr", "郑销售主管", "MKT", "SALES_MANAGER", "销售主管"),
        ("contract", "冯合同", "GEN", "CONTRACT_ADMIN", "合同管理员"),
        ("ar", "沈应收", "FIN", "AR_ACCOUNTANT", "应收会计"),
        ("ap", "韩应付", "FIN", "AP_ACCOUNTANT", "应付会计"),
    ]
    users: dict[str, User] = {}
    for username, real_name, dept_code, role_code, position in user_specs:
        dept = depts.get(dept_code) if dept_code else None
        user = User(
            company_id=company.id,
            dept_id=dept.id if dept else None,
            username=username,
            password_hash=hash_password(DEMO_PASSWORD, username=username),
            real_name=real_name,
            position=position,
            phone_enc=encrypt_text("1380000" + str(1000 + len(users))),
            email=f"{username}@demo-eoms.cn",
            role_ids=[roles[role_code].id],
            status="ACTIVE",
            is_super=role_code == "ADMIN",
            first_login=username == "admin",
            password_updated_at=now(),
        )
        db.add(user)
        db.flush()
        users[username] = user

    depts["HQ"].leader_user_id = users["director"].id
    depts["GEN"].leader_user_id = users["auditor"].id
    depts["FIN"].leader_user_id = users["finance"].id
    depts["PMO"].leader_user_id = users["manager"].id
    depts["PUR"].leader_user_id = users["purchase"].id
    depts["TECH"].leader_user_id = users["leader"].id
    depts["MKT"].leader_user_id = users["sales_mgr"].id
    db.flush()
    return company, depts, users


def seed_dictionary(db: Session, company_id: int) -> None:
    dictionaries = [
        ("expense_type", "差旅费", "TRAVEL"),
        ("expense_type", "业务招待费", "ENTERTAIN"),
        ("expense_type", "办公费", "OFFICE"),
        ("expense_type", "分包费", "SUBCONTRACT"),
        ("expense_type", "材料费", "MATERIAL"),
        ("expense_type", "其他", "OTHER"),
        ("leave_type", "年假", "ANNUAL"),
        ("leave_type", "事假", "PERSONAL"),
        ("leave_type", "病假", "SICK"),
        ("leave_type", "调休", "COMP"),
        ("vendor_type", "劳务分包", "SUBCONTRACT"),
        ("vendor_type", "材料供应", "MATERIAL"),
        ("vendor_type", "服务外包", "SERVICE"),
        ("vendor_type", "设备租赁", "LEASE"),
        ("project_type", "工程施工", "CONSTRUCTION"),
        ("project_type", "技术服务", "SERVICE"),
        ("project_type", "产品交付", "PRODUCT"),
        ("project_type", "其他", "OTHER"),
    ]
    for index, (dict_type, label, value) in enumerate(dictionaries):
        db.add(SysDict(company_id=company_id, dict_type=dict_type, label=label, value=value, sort=index))
    configs = [
        ("workflow.due_hours", {"value": 24}, "审批节点默认时限（小时）"),
        ("budget.alert_threshold", {"value": 0.9}, "预算预警阈值"),
        ("security.login_captcha", {"value": True}, "登录图形验证码开关"),
        ("report.snapshot_period", {"value": "month"}, "报表快照周期"),
    ]
    for key, value, description in configs:
        db.add(SysConfig(key=key, value=value, description=description))
    db.flush()


def seed_accounts(db: Session, company_id: int) -> None:
    specs = [
        ("1001", "库存现金", "ASSET"),
        ("1002", "银行存款", "ASSET"),
        ("1122", "应收账款", "ASSET"),
        ("2202", "应付账款", "LIABILITY"),
        ("5401", "分包成本", "COST"),
        ("5402", "材料成本", "COST"),
        ("5601", "差旅费", "EXPENSE"),
        ("5602", "业务招待费", "EXPENSE"),
        ("5603", "办公费", "EXPENSE"),
        ("5609", "其他费用", "EXPENSE"),
        ("6001", "主营业务收入", "REVENUE"),
    ]
    for code, name, type_ in specs:
        db.add(Account(company_id=company_id, code=code, name=name, type=type_, level=1, status="ACTIVE"))
    db.flush()


def seed_customers(db: Session, company_id: int, users: dict[str, User]) -> dict[str, Customer]:
    specs = [
        (
            "C001",
            "华东建设集团有限公司",
            "华东建设",
            "刘总",
            "13900001111",
            "A",
            "建筑工程",
            "LARGE",
            "91310000MA1C001A01",
            "manager",
            "5000000",
            30,
            "老客户转介绍",
            5,
            "ACTIVE",
            "长期战略合作伙伴，聚焦园区与基础设施建设。",
        ),
        (
            "C002",
            "星海数据科技有限公司",
            "星海数据",
            "何总",
            "13900002222",
            "B",
            "信息技术",
            "MEDIUM",
            "91310000MA1C002B02",
            "sales_mgr",
            "2000000",
            60,
            "行业峰会",
            2,
            "ACTIVE",
            "城市数据中台与数字化服务客户。",
        ),
        (
            "C003",
            "城投发展有限公司",
            "城投发展",
            "徐总",
            "13900002223",
            "B",
            "城市投资",
            "LARGE",
            "91310000MA1C003C03",
            "sales",
            "1000000",
            15,
            "招投标",
            8,
            "ACTIVE",
            "地方城投平台，运维服务年度合作客户。",
        ),
        (
            "C004",
            "远洋智慧物流有限公司",
            "远洋物流",
            "赵经理",
            "13900004444",
            "C",
            "智慧物流",
            "MEDIUM",
            "91310000MA1C004D04",
            "sales",
            "500000",
            45,
            "行业展会",
            1,
            "LEAD",
            "智慧物流园区潜在客户，处于商机培育阶段。",
        ),
    ]
    result: dict[str, Customer] = {}
    for (
        code,
        name,
        short_name,
        contact,
        phone,
        level,
        industry,
        scale,
        tax_no,
        owner_name,
        credit_limit,
        term_days,
        source,
        follow_days_ago,
        status,
        intro,
    ) in specs:
        owner = users[owner_name]
        item = Customer(
            company_id=company_id,
            code=code,
            name=name,
            short_name=short_name,
            type="ENTERPRISE",
            industry=industry,
            scale=scale,
            tax_no=tax_no,
            reg_address="上海市浦东新区",
            source=source,
            level=level,
            status=status,
            owner_user_id=owner.id,
            dept_id=owner.dept_id,
            credit_limit=Decimal(credit_limit),
            payment_term_days=term_days,
            intro=intro,
            contact=contact,
            phone_enc=encrypt_text(phone),
            phone_hash=hashlib.sha256(phone.encode("utf-8")).hexdigest(),
            email=f"{code.lower()}@customer.cn",
            address="上海市",
            last_follow_at=now() - timedelta(days=follow_days_ago),
            creator_id=users["manager"].id,
        )
        db.add(item)
        db.flush()
        db.add(
            CustomerCredit(
                company_id=company_id,
                customer_id=item.id,
                credit_limit=Decimal(credit_limit),
                used_amount=Decimal("0.00"),
                overdue_amount=Decimal("0.00"),
                overdue_days=0,
                risk_level="LOW",
                updated_by=users["finance"].id,
            )
        )
        result[code] = item
    db.flush()
    return result


def seed_customer_crm(
    db: Session,
    company_id: int,
    users: dict[str, User],
    customers: dict[str, Customer],
    projects: dict[str, Project],
) -> None:
    contact_specs = {
        "C001": [
            ("刘总", "总经理", "13900001111", "liu@hdjs.cn", True),
            ("王工", "项目经理", "13900001112", "wang@hdjs.cn", False),
        ],
        "C002": [
            ("何总", "技术总监", "13900002222", "he@xhdata.cn", True),
            ("陈经理", "采购经理", "13900002224", "chen@xhdata.cn", False),
        ],
        "C003": [
            ("徐总", "副总经理", "13900002223", "xu@ctfz.cn", True),
            ("林主管", "财务主管", "13900002225", "lin@ctfz.cn", False),
        ],
        "C004": [("赵经理", "物流总监", "13900004444", "zhao@yywl.cn", True)],
    }
    contacts: dict[str, list[CustomerContact]] = {}
    for code, rows in contact_specs.items():
        customer = customers[code]
        contacts[code] = []
        for name, title, phone, email, is_primary in rows:
            contact = CustomerContact(
                company_id=company_id,
                customer_id=customer.id,
                name=name,
                title=title,
                phone_enc=encrypt_text(phone),
                email_enc=encrypt_text(email),
                wechat=phone,
                is_primary=is_primary,
                status="ACTIVE",
            )
            db.add(contact)
            db.flush()
            contacts[code].append(contact)

    tag_map = {
        "C001": ["战略客户", "重点跟进"],
        "C002": ["重点客户", "技术合作"],
        "C003": ["政府平台", "账期关注"],
        "C004": ["展会线索", "待转化"],
    }
    for code, names in tag_map.items():
        crm_service.set_tags(db, customers[code], names)

    follow_specs = [
        ("C001", "manager", "VISIT", "现场拜访，沟通智慧园区一期验收进度与二期需求。", 3, 5),
        ("C001", "manager", "PHONE", "回访客户财务，确认进度款开票安排。", 12, None),
        ("C002", "sales_mgr", "MEETING", "技术方案交流，确认数据中台二期交付范围。", 5, 7),
        ("C002", "sales_mgr", "WECHAT", "日常沟通项目联调进展。", 2, None),
        ("C003", "sales", "PHONE", "沟通年度运维服务续约与回款计划。", 8, -1),
        ("C003", "sales", "VISIT", "拜访客户财务部，确认逾期应收处理方案。", 20, None),
        ("C004", "sales", "PHONE", "首次电话沟通，了解智慧物流园区需求。", 1, 3),
        ("C004", "sales", "EMAIL", "发送公司解决方案介绍资料。", 4, None),
    ]
    for code, username, way, content, days_ago, next_days in follow_specs:
        customer = customers[code]
        follow_at = now() - timedelta(days=days_ago, hours=2)
        next_follow_at = (now() + timedelta(days=next_days)) if next_days is not None else None
        db.add(
            CustomerFollow(
                company_id=company_id,
                customer_id=customer.id,
                contact_id=contacts[code][0].id,
                way=way,
                content=content,
                follow_at=follow_at,
                next_follow_at=next_follow_at,
                owner_user_id=users[username].id,
                attachments=[],
            )
        )
        if customer.last_follow_at is None or customer.last_follow_at < follow_at:
            customer.last_follow_at = follow_at
    db.flush()

    lead_specs = [
        ("远洋智慧物流园区项目线索", "C004", "sales", "展会", "QUALIFIED", "1800000", 60, None),
        ("华东建设智慧园区二期线索", "C001", "sales_mgr", "老客户转介绍", "OPPORTUNITY", "3500000", 90, None),
        ("城投运维年度续约线索", "C003", "sales", "客户主动咨询", "WON", "1200000", 10, None),
        ("某产业园区数字化线索", None, "sales", "官网表单", "NEW", "600000", 180, None),
        ("星海数据咨询业务线索", "C002", "sales_mgr", "客户主动咨询", "LOST", "800000", -30, "客户预算削减，项目暂缓"),
    ]
    leads: dict[str, CustomerLead] = {}
    for name, customer_code, username, source, stage, amount, expect_days, lost_reason in lead_specs:
        owner = users[username]
        lead = CustomerLead(
            company_id=company_id,
            dept_id=owner.dept_id,
            name=name,
            customer_id=customers[customer_code].id if customer_code else None,
            source=source,
            owner_user_id=owner.id,
            stage=stage,
            amount_est=Decimal(amount),
            expect_date=today() + timedelta(days=expect_days),
            lost_reason=lost_reason,
            creator_id=owner.id,
        )
        db.add(lead)
        db.flush()
        leads[name] = lead

    opp_specs = [
        (
            "远洋智慧物流园区一期",
            "C004",
            "sales",
            "QUALIFIED",
            "1800000",
            30,
            "某集成商",
            None,
            60,
            None,
            "远洋智慧物流园区项目线索",
        ),
        (
            "华东建设智慧园区二期",
            "C001",
            "manager",
            "OPPORTUNITY",
            "3500000",
            50,
            "本地总包",
            None,
            90,
            None,
            None,
        ),
        (
            "城投运维年度续约",
            "C003",
            "sales",
            "WON",
            "1200000",
            100,
            None,
            "0003",
            10,
            None,
            "城投运维年度续约线索",
        ),
        (
            "星海数据中台二期扩展",
            "C002",
            "sales_mgr",
            "QUOTED",
            "2600000",
            70,
            "原厂方案",
            None,
            30,
            None,
            None,
        ),
        (
            "星海数据咨询规划",
            "C002",
            "sales_mgr",
            "LOST",
            "800000",
            0,
            "其他咨询机构",
            None,
            -20,
            "客户预算削减",
            None,
        ),
        (
            "某制造企业数字工厂",
            None,
            "sales",
            "NEW",
            "600000",
            10,
            None,
            None,
            180,
            None,
            "某产业园区数字化线索",
        ),
    ]
    for (
        name,
        customer_code,
        username,
        stage,
        amount,
        win_rate,
        competitor,
        project_key,
        expect_days,
        lost_reason,
        lead_name,
    ) in opp_specs:
        owner = users[username]
        db.add(
            CustomerOpportunity(
                company_id=company_id,
                dept_id=owner.dept_id,
                lead_id=leads[lead_name].id if lead_name else None,
                customer_id=customers[customer_code].id if customer_code else None,
                name=name,
                amount_est=Decimal(amount),
                win_rate=win_rate,
                stage=stage,
                competitor=competitor,
                project_id=projects[project_key].id if project_key else None,
                lost_reason=lost_reason,
                owner_user_id=owner.id,
                expect_date=today() + timedelta(days=expect_days),
                creator_id=owner.id,
            )
        )

    handover_specs = [
        ("C001", "sales_mgr", "manager", "项目进入交付阶段，客户经营交由部门经理统筹。", "2026-01-10"),
        ("C002", "pm", "sales_mgr", "项目交付进入稳定期，客户经营移交销售主管。", "2026-09-01"),
        ("C003", "manager", "sales", "按区域分工调整客户归属，由客户经理负责日常经营。", "2026-06-01"),
    ]
    for customer_code, from_name, to_name, reason, effective in handover_specs:
        customer = customers[customer_code]
        db.add(
            CustomerHandover(
                company_id=company_id,
                customer_id=customer.id,
                from_user_id=users[from_name].id,
                to_user_id=users[to_name].id,
                reason=reason,
                handover_json={
                    "customer_name": customer.name,
                    "contracts": [],
                    "receivables": "已交接应收与回款跟进记录",
                    "effective_date": effective,
                },
                instance_id=None,
                status="APPROVED",
                creator_id=users[from_name].id,
            )
        )

    complaint_specs = [
        (
            "C001",
            "一期交付进度沟通不畅",
            "HIGH",
            "客户反馈现场实施进度周报不及时，要求加强沟通。",
            "manager",
            3,
            "OPEN",
            None,
        ),
        (
            "C002",
            "数据迁移文档不完整",
            "NORMAL",
            "客户反馈部分接口文档缺失，影响内部运维培训。",
            "pm",
            7,
            "OPEN",
            None,
        ),
        (
            "C003",
            "运维响应时效不足",
            "NORMAL",
            "客户反馈夜间故障响应超过约定时限。",
            "manager",
            -15,
            "CLOSED",
            "已安排专人驻场并建立 7×24 响应台账，客户确认整改完成。",
        ),
        (
            "C001",
            "发票开具延迟",
            "NORMAL",
            "客户反馈进度款发票开具延迟。",
            "finance",
            -30,
            "CLOSED",
            "已补开相关发票并优化开票内部流程。",
        ),
    ]
    for customer_code, title, level, content, owner_name, due_offset, status, solution in complaint_specs:
        customer = customers[customer_code]
        closed = status == "CLOSED"
        db.add(
            CustomerComplaint(
                company_id=company_id,
                customer_id=customer.id,
                title=title,
                level=level,
                content=content,
                owner_user_id=users[owner_name].id,
                due_date=today() + timedelta(days=due_offset),
                status=status,
                solution=solution,
                closed_at=now() - timedelta(days=5) if closed else None,
                creator_id=users[owner_name].id,
            )
        )

    satisfaction_specs = [
        ("C001", "0001", "刘总", 5, "一期交付质量良好，项目团队响应及时。", "2026-11-20"),
        ("C001", "0001", "王工", 4, "整体满意，希望加强接口文档交付。", "2026-11-22"),
        ("C002", "0002", "何总", 4, "中台建设达到预期，联调效率可进一步提升。", "2026-11-25"),
        ("C002", "0002", "陈经理", 4, "团队配合度较高，交付节奏稳定。", "2026-11-26"),
        ("C003", "0003", "徐总", 3, "服务基本达标，运维响应速度仍需改进。", "2026-11-28"),
    ]
    for customer_code, project_key, evaluator, score, comment, eval_date in satisfaction_specs:
        customer = customers[customer_code]
        db.add(
            CustomerSatisfaction(
                company_id=company_id,
                customer_id=customer.id,
                project_id=projects[project_key].id,
                evaluator=evaluator,
                score=score,
                comment=comment,
                eval_date=_d(eval_date),
                creator_id=users["manager"].id,
            )
        )
    db.flush()


def seed_customer_credit(db: Session, customers: dict[str, Customer]) -> None:
    for customer in customers.values():
        crm_service.credit_view(db, customer)
    db.flush()


def seed_workflow_definitions(db: Session, company_id: int) -> dict[str, WorkflowDefinition]:
    result = {}
    for code, spec in DEFAULT_DEFINITIONS.items():
        row = WorkflowDefinition(
            company_id=company_id,
            code=code,
            name=spec["name"],
            version=1,
            nodes_json=spec["nodes_json"],
            enabled=True,
            remark="系统预置流程",
        )
        db.add(row)
        db.flush()
        result[code] = row
    return result


def seed_vendors(db: Session, company_id: int, users: dict[str, User]) -> dict[str, Vendor]:
    specs = [
        ("V001", "华建劳务有限公司", "SUBCONTRACT", "A", "ACTIVE", 92.5),
        ("V002", "恒通建材有限公司", "MATERIAL", "B", "ACTIVE", 86.0),
        ("V003", "迅达设备租赁有限公司", "LEASE", "B", "ACTIVE", 81.5),
        ("V004", "智联技术服务有限公司", "SERVICE", "C", "ACTIVE", 74.0),
        ("V005", "新元管理咨询有限公司", "SERVICE", "C", "PENDING", 0),
    ]
    result: dict[str, Vendor] = {}
    for code, name, type_, level, status, score in specs:
        item = Vendor(
            company_id=company_id,
            dept_id=users["purchase"].dept_id,
            code=code,
            name=name,
            tax_no=f"91310000{code}XX",
            type=type_,
            level=level,
            status=status,
            owner_user_id=users["purchase"].id,
            intro=f"{name}，长期合作供应商。",
            score=Decimal(str(score)),
            creator_id=users["purchase"].id,
        )
        db.add(item)
        db.flush()
        result[code] = item

        db.add(
            VendorContact(
                company_id=company_id,
                vendor_id=item.id,
                name="业务联系人",
                title="商务经理",
                phone_enc=encrypt_text("1370000" + code[-3:]),
                email=f"contact@{code.lower()}.cn",
                is_default=True,
            )
        )
        db.add(
            VendorBank(
                company_id=company_id,
                vendor_id=item.id,
                bank_name="中国银行上海分行",
                account_no_enc=encrypt_text("6222020200" + code[-3:] + "8888"),
                account_name=name,
                is_default=True,
            )
        )
        db.add(
            VendorLicense(
                company_id=company_id,
                vendor_id=item.id,
                name="营业执照",
                no=f"LIC-{code}",
                valid_from=_d("2020-01-01"),
                valid_to=today() + timedelta(days=20 if code == "V003" else 400),
            )
        )
        db.add(
            VendorContact(
                company_id=company_id,
                vendor_id=item.id,
                name="财务联系人",
                title="财务",
                phone_enc=encrypt_text("1370001" + code[-3:]),
                email=f"finance@{code.lower()}.cn",
                is_default=False,
            )
        )
    db.flush()
    return result


def seed_projects(
    db: Session, company_id: int, users: dict[str, User], customers: dict[str, Customer]
) -> dict[str, Project]:
    specs = [
        (
            "PRJ-2026-DEMO-0001",
            "智慧园区一期建设项目",
            "CONSTRUCTION",
            "C001",
            "pm",
            "EXECUTE",
            "ACTIVE",
            "2026-01-05",
            "2027-03-31",
            "3000000",
            "5000000",
            62,
            "INTERNAL",
        ),
        (
            "PRJ-2026-DEMO-0002",
            "城市数据中台交付项目",
            "SERVICE",
            "C002",
            "pm",
            "EXECUTE",
            "ACTIVE",
            "2026-03-01",
            "2026-12-20",
            "1800000",
            "2600000",
            78,
            "INTERNAL",
        ),
        (
            "PRJ-2026-DEMO-0003",
            "运维服务年度项目",
            "SERVICE",
            "C003",
            "manager",
            "EXECUTE",
            "ACTIVE",
            "2025-12-01",
            "2026-10-31",
            "900000",
            "1200000",
            55,
            "INTERNAL",
        ),
        (
            "PRJ-2026-DEMO-0004",
            "智能制造管理咨询",
            "OTHER",
            "C002",
            "pm",
            "LAUNCH",
            "PENDING",
            "2026-12-01",
            "2027-06-30",
            "500000",
            "0",
            0,
            "SECRET",
        ),
    ]
    result: dict[str, Project] = {}
    for no, name, type_, customer, manager, stage, status, start, end, budget, contract, progress, secret in specs:
        manager_user = users[manager]
        item = Project(
            company_id=company_id,
            dept_id=manager_user.dept_id,
            no=no,
            name=name,
            type=type_,
            customer_id=customers[customer].id,
            manager_id=manager_user.id,
            stage=stage,
            status=status,
            plan_start=_d(start),
            plan_end=_d(end),
            actual_start=_d(start) if status == "ACTIVE" else None,
            budget_amount=Decimal(budget),
            contract_amount=Decimal(contract),
            progress=progress,
            secret_level=secret,
            description=f"{name}，按合同约定交付。",
            creator_id=manager_user.id,
        )
        db.add(item)
        db.flush()
        result[no[-4:]] = item

        members = [
            (manager_user, "PM"),
            (users["employee"], "MEMBER"),
            (users["finance"], "MEMBER"),
            (users["purchase"], "OBSERVER"),
        ]
        for member, role in members:
            db.add(
                ProjectMember(
                    company_id=company_id,
                    project_id=item.id,
                    user_id=member.id,
                    role=role,
                    join_at=item.plan_start,
                )
            )
    db.flush()
    return result


def seed_project_plan(db: Session, company_id: int, projects: dict[str, Project], users: dict[str, User]) -> None:
    for key, project in projects.items():
        if project.status == "PENDING":
            continue
        wbs_specs = [
            ("1", "项目启动与准备", 1, 100),
            ("2", "实施与交付", 2, project.progress),
            ("3", "验收与收尾", 2, 0),
        ]
        wbs_items: dict[str, WBS] = {}
        for index, (code, name, level, progress) in enumerate(wbs_specs):
            wbs = WBS(
                company_id=company_id,
                project_id=project.id,
                code=code,
                name=name,
                level=level,
                owner_id=project.manager_id,
                plan_start=_month(1 + index * 3),
                plan_end=_month(3 + index * 3),
                progress=progress,
                is_milestone=False,
                sort=index,
            )
            db.add(wbs)
            db.flush()
            wbs_items[code] = wbs

        task_specs = [
            ("需求调研", "1", "DONE", 100, "2026-01-05", "2026-02-10"),
            ("方案设计", "1", "DONE", 100, "2026-02-11", "2026-03-20"),
            ("开发实施", "2", "DOING", max(project.progress - 10, 0), "2026-03-21", "2026-10-31"),
            ("联调测试", "2", "TODO", 0, "2026-11-01", "2026-12-15"),
            ("验收交付", "3", "TODO", 0, "2026-12-16", "2027-01-31"),
        ]
        for name, wbs_code, status, progress, start, end in task_specs:
            db.add(
                Task(
                    company_id=company_id,
                    wbs_id=wbs_items[wbs_code].id,
                    project_id=project.id,
                    name=name,
                    owner_id=users["employee"].id if status != "DONE" else project.manager_id,
                    plan_start=_d(start),
                    plan_end=_d(end),
                    actual_start=_d(start) if status != "TODO" else None,
                    actual_end=_d(end) if status == "DONE" else None,
                    progress=progress,
                    status=status,
                    priority="HIGH" if name in {"开发实施", "验收交付"} else "MEDIUM",
                    estimate_hours=Decimal("80") if status != "TODO" else Decimal("40"),
                    actual_hours=(
                        Decimal("72")
                        if status == "DONE"
                        else Decimal("36")
                        if status == "DOING"
                        else Decimal("0")
                    ),
                )
            )
        db.add(
            Milestone(
                company_id=company_id,
                project_id=project.id,
                name="主体交付完成",
                plan_date=_d("2026-12-15"),
                status="PENDING",
            )
        )
        db.add(
            Issue(
                company_id=company_id,
                project_id=project.id,
                title="现场协调资源不足",
                level="HIGH" if key == "0003" else "MEDIUM",
                owner_id=project.manager_id,
                due_date=today() + timedelta(days=7),
                status="OPEN",
                creator_id=project.manager_id,
            )
        )
        db.add(
            Risk(
                company_id=company_id,
                project_id=project.id,
                title="关键人员流失风险",
                level="MEDIUM",
                owner_id=project.manager_id,
                due_date=today() + timedelta(days=30),
                status="OPEN",
                creator_id=project.manager_id,
            )
        )
        db.add(
            ProjectReport(
                company_id=company_id,
                project_id=project.id,
                type="WEEKLY",
                period="2026-W45",
                progress=project.progress,
                content="本周按计划推进，完成核心模块联调。",
                issues="部分接口依赖第三方，存在延迟。",
                next_plan="完成剩余接口联调并准备阶段验收。",
                reporter_id=project.manager_id,
            )
        )
    db.flush()


def seed_contracts(
    db: Session,
    company_id: int,
    users: dict[str, User],
    vendors: dict[str, Vendor],
    projects: dict[str, Project],
    customers: dict[str, Customer],
) -> dict[str, Contract]:
    specs = [
        ("HT-2026-0001", "V001", "0001", "智慧园区劳务分包合同", "1200000", "2026-01-10", "2026-01-10", "2026-12-31"),
        ("HT-2026-0002", "V002", "0001", "智慧园区材料采购合同", "600000", "2026-02-01", "2026-02-01", "2026-12-31"),
        ("HT-2026-0003", "V003", "0002", "数据中台设备租赁合同", "300000", "2026-03-05", "2026-03-05", "2026-11-25"),
        ("HT-2026-0004", "V004", "0003", "运维服务外包合同", "200000", "2026-01-20", "2026-01-20", "2027-01-19"),
        ("HT-2026-0005", "V001", "0003", "运维项目劳务补充合同", "150000", "2026-02-15", "2026-02-15", "2026-12-31"),
    ]
    result: dict[str, Contract] = {}
    for no, vendor_code, project_key, name, amount, sign, start, end in specs:
        vendor = vendors[vendor_code]
        project = projects[project_key]
        total = Decimal(amount)
        contract = Contract(
            company_id=company_id,
            dept_id=users["purchase"].dept_id,
            project_id=project.id,
            main_project_id=project.id,
            no=no,
            category="PURCHASE",
            vendor_id=vendor.id,
            customer_id=None,
            owner_user_id=users["purchase"].id,
            name=name,
            amount=total,
            amount_excl_tax=(total / Decimal("1.13")).quantize(Decimal("0.01")),
            tax_rate=Decimal("0.13"),
            currency="CNY",
            sign_date=_d(sign),
            start_date=_d(start),
            end_date=_d(end),
            effective_date=_d(start),
            expiry_date=_d(end),
            pay_terms_json=[
                {"phase": "预付款", "ratio": 0.3, "days": 15},
                {"phase": "进度款", "ratio": 0.5, "days": 30},
                {"phase": "尾款", "ratio": 0.2, "days": 60},
            ],
            status="ACTIVE",
            seal_status="SEALED",
            seal_by=users["purchase"].id,
            sealed_at=datetime.combine(_d(sign), datetime.min.time()),
            remark="电子合同已归档",
            creator_id=users["purchase"].id,
        )
        db.add(contract)
        db.flush()
        result[no] = contract
        db.add(
            ContractParty(
                company_id=company_id,
                contract_id=contract.id,
                party_type="VENDOR",
                party_id=vendor.id,
                role="PARTY_B",
                is_main=True,
                name=vendor.name,
                contact_snapshot_json={},
            )
        )
        db.add(
            ContractProject(
                company_id=company_id,
                contract_id=contract.id,
                project_id=project.id,
                is_main=True,
                amount_allocated=total,
                remark="历史合同项目回填",
            )
        )
        db.add(
            VendorProject(
                company_id=company_id,
                vendor_id=vendor.id,
                project_id=project.id,
                contract_id=contract.id,
                role="分包商" if vendor.type == "SUBCONTRACT" else "供应商",
                contract_amount=contract.amount,
                paid_amount=Decimal("0"),
                settled_amount=Decimal("0"),
                score=vendor.score,
            )
        )

    sale_specs = [
        {
            "no": "HT-2026-DEMO-XS-0001",
            "customer_code": "C001",
            "project_key": "0001",
            "name": "智慧园区一期建设施工总承包合同",
            "amount": Decimal("5000000"),
            "tax_rate": Decimal("0.09"),
            "sign": "2026-01-05",
            "start": "2026-01-05",
            "end": "2027-03-31",
            "status": "EXECUTING",
            "owner": "pm",
            "pay_terms": [
                {"phase": "预付款", "ratio": 0.3, "days": 30},
                {"phase": "进度款", "ratio": 0.5, "days": 30},
                {"phase": "尾款", "ratio": 0.2, "days": 60},
            ],
            "plans": [
                (
                    "预付款",
                    Decimal("0.30"),
                    Decimal("1500000"),
                    "2026-02-15",
                    "PAID",
                    Decimal("1500000"),
                    "2026-04-10",
                ),
                (
                    "进度款",
                    Decimal("0.50"),
                    Decimal("2500000"),
                    "2026-08-31",
                    "PARTIAL",
                    Decimal("800000"),
                    "2026-08-15",
                ),
                ("尾款", Decimal("0.20"), Decimal("1000000"), "2027-02-28", "UNPAID", Decimal("0"), None),
            ],
        },
        {
            "no": "HT-2026-DEMO-XS-0002",
            "customer_code": "C002",
            "project_key": "0002",
            "name": "城市数据中台建设服务合同",
            "amount": Decimal("2600000"),
            "tax_rate": Decimal("0.06"),
            "sign": "2026-03-01",
            "start": "2026-03-01",
            "end": "2026-12-20",
            "status": "EXECUTING",
            "owner": "pm",
            "pay_terms": [
                {"phase": "预付款", "ratio": 0.3, "days": 15},
                {"phase": "进度款", "ratio": 0.5, "days": 30},
                {"phase": "尾款", "ratio": 0.2, "days": 60},
            ],
            "plans": [
                (
                    "预付款",
                    Decimal("0.30"),
                    Decimal("780000"),
                    "2026-03-15",
                    "PAID",
                    Decimal("780000"),
                    "2026-06-28",
                ),
                (
                    "进度款",
                    Decimal("0.50"),
                    Decimal("1300000"),
                    "2026-09-30",
                    "PARTIAL",
                    Decimal("620000"),
                    "2026-10-20",
                ),
                ("尾款", Decimal("0.20"), Decimal("520000"), "2027-03-31", "UNPAID", Decimal("0"), None),
            ],
        },
        {
            "no": "HT-2026-DEMO-XS-0003",
            "customer_code": "C003",
            "project_key": "0003",
            "name": "运维服务年度框架合同",
            "amount": Decimal("1200000"),
            "tax_rate": Decimal("0.06"),
            "sign": "2025-12-01",
            "start": "2025-12-01",
            "end": "2026-10-31",
            "status": "ACTIVE",
            "owner": "manager",
            "pay_terms": [
                {"phase": "首期款", "ratio": 0.5, "days": 15},
                {"phase": "尾款", "ratio": 0.5, "days": 30},
            ],
            "plans": [
                ("首期款", Decimal("0.50"), Decimal("600000"), "2026-03-01", "PAID", Decimal("600000"), "2026-03-05"),
                ("尾款", Decimal("0.50"), Decimal("600000"), "2026-10-31", "UNPAID", Decimal("0"), None),
            ],
        },
    ]
    for spec in sale_specs:
        customer = customers[spec["customer_code"]]
        project = projects[spec["project_key"]]
        owner = users[spec["owner"]]
        total = spec["amount"]
        tax_rate = spec["tax_rate"]
        contract = Contract(
            company_id=company_id,
            dept_id=owner.dept_id,
            project_id=project.id,
            main_project_id=project.id,
            no=spec["no"],
            category="SALE",
            vendor_id=None,
            customer_id=customer.id,
            owner_user_id=owner.id,
            name=spec["name"],
            amount=total,
            amount_excl_tax=(total / (Decimal("1") + tax_rate)).quantize(Decimal("0.01")),
            tax_rate=tax_rate,
            currency="CNY",
            sign_date=_d(spec["sign"]),
            start_date=_d(spec["start"]),
            end_date=_d(spec["end"]),
            effective_date=_d(spec["start"]),
            expiry_date=_d(spec["end"]),
            pay_terms_json=spec["pay_terms"],
            status=spec["status"],
            seal_status="SEALED",
            seal_by=users["contract"].id,
            sealed_at=datetime.combine(_d(spec["sign"]), datetime.min.time()),
            remark="销售合同，按里程碑收款",
            creator_id=users["contract"].id,
        )
        db.add(contract)
        db.flush()
        result[spec["no"]] = contract
        db.add(
            ContractParty(
                company_id=company_id,
                contract_id=contract.id,
                party_type="CUSTOMER",
                party_id=customer.id,
                role="PARTY_A",
                is_main=True,
                name=customer.name,
                contact_snapshot_json={"contact": customer.contact or "", "email": customer.email or ""},
            )
        )
        db.add(
            ContractParty(
                company_id=company_id,
                contract_id=contract.id,
                party_type="OTHER",
                party_id=None,
                role="PARTY_B",
                is_main=False,
                name=DEMO_COMPANY_NAME,
                contact_snapshot_json={},
            )
        )
        db.add(
            ContractProject(
                company_id=company_id,
                contract_id=contract.id,
                project_id=project.id,
                is_main=True,
                amount_allocated=total,
                remark="主合同项目",
            )
        )
        for seq, (plan_name, ratio, plan_amount, plan_date, plan_status, settled, actual) in enumerate(
            spec["plans"], start=1
        ):
            db.add(
                ContractPaymentPlan(
                    company_id=company_id,
                    contract_id=contract.id,
                    seq=seq,
                    name=plan_name,
                    direction="RECEIVE",
                    ratio=ratio,
                    amount=plan_amount,
                    plan_date=_d(plan_date),
                    status=plan_status,
                    settled_amount=settled,
                    actual_date=_d(actual),
                )
            )

    db.add(
        ContractChange(
            company_id=company_id,
            contract_id=result["HT-2026-0005"].id,
            type="AMOUNT",
            before_json={"amount": "120000.00"},
            after_json={"amount": "150000.00"},
            reason="补充运维服务人员配置，合同金额由 12 万元调整为 15 万元。",
            instance_id=None,
            status="APPROVED",
            effective_date=_d("2026-02-15"),
            applicant_id=users["purchase"].id,
            version_no=1,
        )
    )
    db.add(
        ContractTodo(
            company_id=company_id,
            contract_id=result["HT-2026-DEMO-XS-0001"].id,
            type="PAYMENT_PLAN",
            title="合同 HT-2026-DEMO-XS-0001 付款计划「尾款」将于 2027-02-28 到期",
            due_date=_d("2027-02-28"),
            status="OPEN",
            notified=False,
            notified_at=None,
        )
    )
    db.add(
        ContractTodo(
            company_id=company_id,
            contract_id=result["HT-2026-DEMO-XS-0003"].id,
            type="PAYMENT_PLAN",
            title="合同 HT-2026-DEMO-XS-0003 付款计划「尾款」将于 2026-10-31 到期",
            due_date=_d("2026-10-31"),
            status="OPEN",
            notified=True,
            notified_at=now(),
        )
    )
    db.flush()
    return result


def seed_budgets(db: Session, company_id: int, projects: dict[str, Project], operator: User) -> None:
    specs = {
        "0001": [("5401", "1500000"), ("5402", "800000"), ("5601", "200000"), ("5603", "100000")],
        "0002": [("5401", "800000"), ("5601", "300000"), ("5603", "100000")],
        "0003": [("5401", "400000"), ("5602", "80000"), ("5601", "150000")],
        "0004": [("5401", "300000")],
    }
    for key, rows in specs.items():
        project = projects[key]
        for account_code, amount in rows:
            db.add(
                Budget(
                    company_id=company_id,
                    project_id=project.id,
                    account_code=account_code,
                    year=2026,
                    amount=Decimal(amount),
                    remark="年度预算",
                    creator_id=operator.id,
                )
            )
    db.flush()


def seed_payments_and_costs(
    db: Session,
    company_id: int,
    users: dict[str, User],
    vendors: dict[str, Vendor],
    projects: dict[str, Project],
    contracts: dict[str, Contract],
) -> None:
    specs = [
        ("2026-03-15", "0001", "V001", "HT-2026-0001", "300000", "5401", "工程预付款"),
        ("2026-06-20", "0001", "V001", "HT-2026-0001", "250000", "5401", "工程进度款"),
        ("2026-09-10", "0001", "V001", "HT-2026-0001", "180000", "5401", "工程进度款"),
        ("2026-04-12", "0001", "V002", "HT-2026-0002", "200000", "5402", "材料款"),
        ("2026-08-22", "0001", "V002", "HT-2026-0002", "120000", "5402", "材料款"),
        ("2026-05-08", "0002", "V003", "HT-2026-0003", "90000", "5401", "设备租赁费"),
        ("2026-10-12", "0002", "V003", "HT-2026-0003", "60000", "5401", "设备租赁费"),
        ("2026-07-19", "0002", "V004", "HT-2026-0004", "50000", "5401", "技术服务费"),
        ("2026-02-10", "0003", "V001", "HT-2026-0005", "120000", "5401", "运维劳务费"),
        ("2026-06-15", "0003", "V003", "HT-2026-0003", "45000", "5401", "设备租赁费"),
    ]
    for contract_no in dict.fromkeys(spec[3] for spec in specs):
        payable_service.create_from_contract(db, contracts[contract_no])
    for index, (
        pay_date,
        project_key,
        vendor_code,
        contract_no,
        amount,
        account_code,
        remark,
    ) in enumerate(specs, start=1):
        project = projects[project_key]
        vendor = vendors[vendor_code]
        contract = contracts[contract_no]
        payment = Payment(
            company_id=company_id,
            dept_id=project.dept_id,
            project_id=project.id,
            no=f"PAY-2026-DEMO-{index:04d}",
            vendor_id=vendor.id,
            contract_id=contract.id,
            applicant_id=users["finance"].id,
            amount=Decimal(amount),
            currency="CNY",
            pay_date=_d(pay_date),
            method="BANK",
            status="PAID",
            account_code=account_code,
            remark=remark,
            approved_by=users["director"].id,
            creator_id=users["finance"].id,
        )
        db.add(payment)
        db.flush()
        record_cost(
            db,
            company_id=company_id,
            dept_id=project.dept_id,
            project_id=project.id,
            biz_type="PAYMENT",
            biz_id=payment.id,
            account_code=account_code,
            amount=payment.amount,
            occur_date=payment.pay_date,
            vendor_id=vendor.id,
            contract_id=contract.id,
            applicant_id=users["finance"].id,
            source_no=payment.no,
            cash_date=payment.pay_date,
        )
        binding = db.execute(
            select(VendorProject).where(
                VendorProject.vendor_id == vendor.id,
                VendorProject.project_id == project.id,
                VendorProject.contract_id == contract.id,
            )
        ).scalar_one_or_none()
        if binding is not None:
            binding.paid_amount = Decimal(str(binding.paid_amount or 0)) + payment.amount
        payable_service.apply_payment(db, payment, users["finance"])
    db.flush()


def seed_receipts_revenue(
    db: Session,
    company_id: int,
    users: dict[str, User],
    customers: dict[str, Customer],
    projects: dict[str, Project],
    contracts: dict[str, Contract],
) -> None:
    sale_by_project = {
        "0001": contracts["HT-2026-DEMO-XS-0001"].id,
        "0002": contracts["HT-2026-DEMO-XS-0002"].id,
        "0003": contracts["HT-2026-DEMO-XS-0003"].id,
    }
    receipts = [
        ("2026-04-10", "0001", "C001", "1500000", "合同首付款"),
        ("2026-08-15", "0001", "C001", "800000", "进度款"),
        ("2026-06-28", "0002", "C002", "900000", "里程碑款"),
        ("2026-10-20", "0002", "C002", "500000", "验收款"),
        ("2026-03-05", "0003", "C003", "600000", "年度服务费"),
    ]
    receipt_rows: list[Receipt] = []
    for index, (receipt_date, project_key, customer_code, amount, remark) in enumerate(receipts, start=1):
        project = projects[project_key]
        receipt = Receipt(
            company_id=company_id,
            dept_id=project.dept_id,
            project_id=project.id,
            no=f"RCPT-2026-DEMO-{index:04d}",
            customer_id=customers[customer_code].id,
            contract_id=sale_by_project[project_key],
            amount=Decimal(amount),
            currency="CNY",
            receipt_date=_d(receipt_date),
            method="BANK",
            status="REGISTERED",
            remark=remark,
            creator_id=users["finance"].id,
        )
        db.add(receipt)
        db.flush()
        receipt_rows.append(receipt)
        record_cost(
            db,
            company_id=company_id,
            dept_id=project.dept_id,
            project_id=project.id,
            biz_type="RECEIPT",
            biz_id=receipt.id,
            account_code="1002",
            amount=receipt.amount,
            occur_date=receipt.receipt_date,
            applicant_id=users["finance"].id,
            source_no=receipt.no,
            cash_date=receipt.receipt_date,
        )

    revenue_rows = [
        ("2026-03-31", "0001", "C001", "1200000", "CONFIRMED", "一期进度确认"),
        ("2026-08-31", "0001", "C001", "1000000", "CONFIRMED", "二期进度确认"),
        ("2026-11-15", "0001", "C001", "400000", "DRAFT", "本期暂估计收"),
        ("2026-05-31", "0002", "C002", "800000", "CONFIRMED", "中台一期确认"),
        ("2026-09-30", "0002", "C002", "600000", "CONFIRMED", "中台二期确认"),
        ("2026-02-28", "0003", "C003", "500000", "CONFIRMED", "年度服务确认"),
        ("2026-10-31", "0003", "C003", "300000", "CONFIRMED", "年度服务确认"),
    ]
    for index, (confirm_date, project_key, customer_code, amount, status, remark) in enumerate(revenue_rows, start=1):
        project = projects[project_key]
        day = _d(confirm_date)
        revenue = RevenueConfirm(
            company_id=company_id,
            dept_id=project.dept_id,
            project_id=project.id,
            no=f"REV-2026-DEMO-{index:04d}",
            customer_id=customers[customer_code].id,
            contract_id=sale_by_project[project_key],
            amount=Decimal(amount),
            currency="CNY",
            confirm_date=day,
            period=day.strftime("%Y-%m"),
            source_type="MANUAL",
            status=status,
            remark=remark,
            creator_id=users["finance"].id,
        )
        db.add(revenue)
        db.flush()
        if status == "CONFIRMED":
            record_cost(
                db,
                company_id=company_id,
                dept_id=project.dept_id,
                project_id=project.id,
                biz_type="RECEIVABLE",
                biz_id=revenue.id,
                account_code="6001",
                amount=revenue.amount,
                occur_date=revenue.confirm_date,
                applicant_id=users["finance"].id,
                source_no=revenue.no,
            )
            receivable_service.create_from_revenue(db, revenue, users["finance"])
    db.flush()
    # 收据与应收核销需在全部计收生成应收后执行
    for receipt in receipt_rows:
        receivable_service.apply_receipt(db, receipt, users["finance"])
    db.flush()


def seed_expenses(
    db: Session,
    company_id: int,
    depts: dict[str, Dept],
    users: dict[str, User],
    projects: dict[str, Project],
) -> dict[str, Expense]:
    specs = [
        ("EXP-2026-DEMO-0001", "employee", "TRAVEL", "PAID", "0002", "4860", "2026-09-18", "上海-北京出差差旅"),
        ("EXP-2026-DEMO-0002", "employee", "OFFICE", "APPROVED", "0002", "1200", "2026-10-22", "办公耗材采购"),
        ("EXP-2026-DEMO-0003", "pm", "ENTERTAIN", "RUNNING", "0001", "8500", "2026-11-12", "客户项目沟通招待"),
        (
            "EXP-2026-DEMO-0004",
            "employee",
            "TRAVEL",
            "DRAFT",
            "0001",
            "65000",
            "2026-11-15",
            "海外考察差旅（阈值升级演示）",
        ),
        ("EXP-2026-DEMO-0005", "finance", "OTHER", "DRAFT", "0002", "2300", "2026-11-14", "银行手续费"),
    ]
    result: dict[str, Expense] = {}
    for no, username, type_, status, project_key, amount, occur, remark in specs:
        user = users[username]
        project = projects[project_key]
        total = Decimal(amount)
        expense = Expense(
            company_id=company_id,
            dept_id=user.dept_id,
            project_id=project.id,
            no=no,
            applicant_id=user.id,
            type=type_,
            amount_total=total,
            currency="CNY",
            items_json=[
                {
                    "category": type_,
                    "amount": float(total),
                    "occur_date": occur,
                    "description": remark,
                }
            ],
            invoices_file_ids=[],
            payee=user.real_name,
            remark=remark,
            status=status,
            submitted_at=now() if status in {"RUNNING", "APPROVED", "PAID"} else None,
            creator_id=user.id,
        )
        if status == "PAID":
            expense.paid_at = now()
            expense.verified_at = now()
        elif status == "APPROVED":
            expense.verified_at = None
        db.add(expense)
        db.flush()
        db.add(
            ExpenseItem(
                expense_id=expense.id,
                category=type_,
                amount=total,
                occur_date=_d(occur),
                description=remark,
            )
        )
        result[no[-4:]] = expense
    db.flush()

    for expense in result.values():
        if expense.status not in {"APPROVED", "PAID"}:
            continue
        record_cost(
            db,
            company_id=company_id,
            dept_id=expense.dept_id,
            project_id=expense.project_id,
            biz_type="EXPENSE",
            biz_id=expense.id,
            account_code="5603" if expense.type == "OFFICE" else "5601",
            amount=Decimal(str(expense.amount_total)),
            occur_date=expense.created_at.date(),
            applicant_id=expense.applicant_id,
            source_no=expense.no,
            cash_date=expense.paid_at.date() if expense.paid_at else None,
        )
    db.flush()
    return result


def seed_leaves(db: Session, company_id: int, users: dict[str, User]) -> None:
    for user in users.values():
        if user.username == "admin":
            continue
        for type_, total in (("ANNUAL", "10"), ("COMP", "3"), ("SICK", "8")):
            db.add(
                LeaveBalance(
                    company_id=company_id,
                    user_id=user.id,
                    year=2026,
                    type=type_,
                    total=Decimal(total),
                    used=Decimal("3") if type_ == "ANNUAL" else Decimal("0"),
                    remain=Decimal(total) - (Decimal("3") if type_ == "ANNUAL" else Decimal("0")),
                )
            )
    db.add(
        Leave(
            company_id=company_id,
            dept_id=users["employee"].dept_id,
            no="LV-2026-DEMO-0001",
            applicant_id=users["employee"].id,
            type="ANNUAL",
            start_time=datetime(2026, 11, 18, 9, 0),
            end_time=datetime(2026, 11, 20, 18, 0),
            duration=Decimal("3"),
            reason="家庭事务",
            handover_user_id=users["leader"].id,
            status="RUNNING",
            submitted_at=now(),
            creator_id=users["employee"].id,
        )
    )
    db.add(
        Leave(
            company_id=company_id,
            dept_id=users["pm"].dept_id,
            no="LV-2026-DEMO-0002",
            applicant_id=users["pm"].id,
            type="COMP",
            start_time=datetime(2026, 10, 8, 9, 0),
            end_time=datetime(2026, 10, 8, 18, 0),
            duration=Decimal("1"),
            reason="调休",
            status="APPROVED",
            submitted_at=datetime(2026, 10, 6, 10, 0),
            creator_id=users["pm"].id,
        )
    )
    db.flush()


def seed_documents(db: Session, company_id: int, users: dict[str, User]) -> None:
    specs = [
        ("DOC-2026-DEMO-0001", "关于发布《项目交付管理办法》的通知", "INSTITUTION", "INTERNAL", "RUNNING"),
        ("DOC-2026-DEMO-0002", "智慧园区项目投标用印申请", "SEAL", "SECRET", "APPROVED"),
        ("DOC-2026-DEMO-0003", "关于开展年度内部审计的通知", "DISPATCH", "INTERNAL", "DRAFT"),
    ]
    for doc_no, title, category, secret, status in specs:
        db.add(
            Document(
                company_id=company_id,
                dept_id=users["admin"].dept_id,
                doc_no=doc_no,
                title=title,
                category=category,
                secret_level=secret,
                content=f"{title}，请各部门遵照执行。",
                effect_date=today(),
                status=status,
                submitted_at=now() if status in {"RUNNING", "APPROVED"} else None,
                creator_id=users["admin"].id,
            )
        )
    db.flush()


def seed_running_workflows(
    db: Session,
    company_id: int,
    users: dict[str, User],
    defs: dict[str, WorkflowDefinition],
    expenses: dict[str, Expense],
    projects: dict[str, Project],
    vendors: dict[str, Vendor],
) -> None:
    running = [
        ("EXPENSE", "EXPENSE", expenses["0003"].id, "费用报销审批：客户招待费", "employee", "APPROVER_1", "部门负责人"),
        ("LEAVE", "LEAVE", None, "请假审批：周员工 年假 3 天", "employee", "APPROVER_1", "部门负责人"),
        ("DOCUMENT", "DOCUMENT", None, "文件审批：项目交付管理办法", "admin", "APPROVER_1", "部门负责人"),
        ("PROJECT_CHANGE", "PROJECT_CHANGE", None, "项目变更：智慧园区预算调整", "pm", "APPROVER_2", "部门经理"),
        (
            "VENDOR_ONBOARD",
            "VENDOR_ONBOARD",
            vendors["V005"].id,
            "供应商准入：新元管理咨询有限公司",
            "purchase",
            "APPROVER_2",
            "部门经理",
        ),
    ]
    assignee_map = {
        "部门负责人": users["leader"].id,
        "部门经理": users["manager"].id,
        "董事": users["director"].id,
    }
    change = Change(
        company_id=company_id,
        dept_id=users["pm"].dept_id,
        project_id=projects["0001"].id,
        applicant_id=users["pm"].id,
        type="BUDGET",
        before_json={"budget_amount": "3000000"},
        after_json={"budget_amount": "3400000"},
        reason="客户新增建设内容，申请预算调整。",
        status="RUNNING",
        creator_id=users["pm"].id,
    )
    db.add(change)
    db.flush()

    for def_code, biz_type, biz_id, title, initiator, node_code, node_name in running:
        initiator_user = users[initiator]
        def_row = defs[def_code]
        actual_biz_id = biz_id
        if def_code == "LEAVE":
            leave = db.execute(
                select(Leave).where(Leave.no == "LV-2026-DEMO-0001")
            ).scalar_one()
            actual_biz_id = leave.id
            leave.instance_id = None
        elif def_code == "DOCUMENT":
            document = db.execute(
                select(Document).where(Document.doc_no == "DOC-2026-DEMO-0001")
            ).scalar_one()
            actual_biz_id = document.id
        elif def_code == "PROJECT_CHANGE":
            actual_biz_id = change.id
            change.instance_id = None
        instance = WorkflowInstance(
            company_id=company_id,
            dept_id=initiator_user.dept_id,
            def_id=def_row.id,
            def_code=def_code,
            biz_type=biz_type,
            biz_id=actual_biz_id,
            title=title,
            initiator_id=initiator_user.id,
            current_node=node_code,
            status="RUNNING",
            context_json={
                "initiator_name": initiator_user.real_name,
                "def_version": 1,
                "amount": float(expenses["0003"].amount_total) if def_code == "EXPENSE" else None,
            },
            creator_id=initiator_user.id,
        )
        db.add(instance)
        db.flush()
        db.add(
            WorkflowTask(
                company_id=company_id,
                dept_id=initiator_user.dept_id,
                instance_id=instance.id,
                node_code=node_code,
                node_name=node_name,
                assignee_id=assignee_map[node_name],
                candidate_ids=[],
                status="PENDING",
                mode="ANY",
                seq=1,
                arrive_at=now(),
                due_at=now() + timedelta(hours=24),
            )
        )
        db.add(
            WorkflowRecord(
                company_id=company_id,
                instance_id=instance.id,
                node_code="START",
                node_name="发起人提交",
                operator_id=initiator_user.id,
                operator_name=initiator_user.real_name,
                action="SUBMIT",
                comment="提交审批",
            )
        )
        if def_code == "LEAVE":
            leave = db.execute(select(Leave).where(Leave.no == "LV-2026-DEMO-0001")).scalar_one()
            leave.instance_id = instance.id
        elif def_code == "DOCUMENT":
            document = db.execute(
                select(Document).where(Document.doc_no == "DOC-2026-DEMO-0001")
            ).scalar_one()
            document.instance_id = instance.id
        elif def_code == "PROJECT_CHANGE":
            change.instance_id = instance.id
        elif def_code == "EXPENSE":
            expense = expenses["0003"]
            expense.instance_id = instance.id
        elif def_code == "VENDOR_ONBOARD":
            vendors["V005"].instance_id = instance.id
    db.flush()


def seed_notifications(db: Session, company_id: int, users: dict[str, User]) -> None:
    db.add(
        Notification(
            company_id=company_id,
            user_id=users["pm"].id,
            title="项目健康预警：运维服务年度项目",
            content="项目计划完成日 2026-10-31 已逾期，请关注进度。",
            type="ALERT",
            biz_type="PROJECT",
            biz_id=None,
            link="/projects",
        )
    )
    db.add(
        Notification(
            company_id=company_id,
            user_id=users["manager"].id,
            title="待审批提醒",
            content="您有 2 条待审批任务，请及时处理。",
            type="APPROVAL",
            link="/approvals/tasks",
        )
    )
    db.add(
        Notification(
            company_id=company_id,
            user_id=users["finance"].id,
            title="预算预警：智慧园区一期建设项目",
            content="分包成本科目预算使用率已达 48.7%。",
            type="ALERT",
            biz_type="BUDGET",
            link="/finance/budgets",
        )
    )
    db.flush()


def seed_periods(db: Session, company_id: int, operator: User) -> None:
    for month in range(1, 13):
        period = f"2026-{month:02d}"
        closed = month <= 10
        db.add(
            Period(
                company_id=company_id,
                period=period,
                status="CLOSED" if closed else "OPEN",
                closed_by=operator.id if closed else None,
                closed_at=datetime(2026, month + 1, 3, 9, 0) if closed and month < 12 else None,
                remark="月结" if closed else None,
            )
        )
    db.flush()


def seed_analytics(db: Session, company_id: int, projects: dict[str, Project]) -> None:
    for project in projects.values():
        if project.status in {"ACTIVE", "CLOSED"}:
            # 损益快照为「截至当期」累计口径，仅生成最新一期
            generate_project_pnl(db, project, "2026-11", persist=True)
    generate_company_snapshots(db, company_id, "2026-11")
    db.flush()


def run(reset: bool = False, snapshots: bool = True) -> None:
    if reset:
        reset_database()
    else:
        ensure_database()
    db: Session = SessionLocal()
    try:
        db.begin()
        exists = db.execute(select(Company).where(Company.code == "TEST")).scalar_one_or_none()
        if exists is not None:
            print("[test-seed] 已存在测试公司")
            db.rollback()
            return
        perms = seed_permissions(db)
        roles = seed_roles(db, perms)
        company, depts, users = seed_company_users(db, roles)
        seed_dictionary(db, company.id)
        seed_accounts(db, company.id)
        customers = seed_customers(db, company.id, users)
        defs = seed_workflow_definitions(db, company.id)
        vendors = seed_vendors(db, company.id, users)
        projects = seed_projects(db, company.id, users, customers)
        seed_project_plan(db, company.id, projects, users)
        contracts = seed_contracts(db, company.id, users, vendors, projects, customers)
        seed_customer_crm(db, company.id, users, customers, projects)
        seed_budgets(db, company.id, projects, users["finance"])
        seed_payments_and_costs(db, company.id, users, vendors, projects, contracts)
        seed_receipts_revenue(db, company.id, users, customers, projects, contracts)
        seed_customer_credit(db, customers)
        expenses = seed_expenses(db, company.id, depts, users, projects)
        seed_leaves(db, company.id, users)
        seed_documents(db, company.id, users)
        seed_running_workflows(db, company.id, users, defs, expenses, projects, vendors)
        seed_notifications(db, company.id, users)
        seed_periods(db, company.id, users["finance"])
        sync_sequences(db, company.code)
        for index, vendor_code in enumerate(vendors, start=1):
            vendor = vendors[vendor_code]
            db.add(
                Evaluation(
                    company_id=company.id,
                    vendor_id=vendor.id,
                    project_id=projects["0001"].id if index % 2 else projects["0002"].id,
                    evaluator_id=users["pm"].id,
                    quality_score=Decimal("90") - index,
                    schedule_score=Decimal("88") - index,
                    cooperate_score=Decimal("92") - index,
                    total_score=vendor.score or Decimal("80"),
                    grade=vendor.level,
                    comment="年度履约评价",
                    eval_date=_month(10, 20),
                )
            )
        db.add(
            Acceptance(
                company_id=company.id,
                dept_id=projects["0002"].dept_id,
                project_id=projects["0002"].id,
                applicant_id=users["pm"].id,
                acceptor="星海数据科技有限公司",
                result="PASS",
                accept_date=_d("2026-10-25"),
                accept_amount=Decimal("600000"),
                remark="阶段验收通过",
                status="APPROVED",
                creator_id=users["pm"].id,
            )
        )
        db.flush()
        if snapshots:
            seed_analytics(db, company.id, projects)
        db.commit()
        print("[test-seed] 测试数据初始化完成")
        print(f"[test-seed] 账号：admin / {DEMO_PASSWORD}（首次登录需改密）")
        print(
            "            其他账号：director/manager/leader/pm/finance/purchase/employee/auditor/"
            "sales/sales_mgr/contract/ar/ap"
        )
        print(f"[test-seed] 数据库：{settings.resolved_database_url}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="EOMS 测试基座数据初始化（仅限自动化测试环境）")
    parser.add_argument("--reset", action="store_true", help="删除全部数据后重建（仅限开发环境）")
    parser.add_argument("--no-snapshot", action="store_true", help="跳过报表快照与项目损益生成")
    args = parser.parse_args()
    if args.reset and settings.is_prod:
        raise SystemExit("生产环境禁止 --reset")
    run(reset=args.reset, snapshots=not args.no_snapshot)


if __name__ == "__main__":
    main()
