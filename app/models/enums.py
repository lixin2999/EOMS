from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    def __str__(self) -> str:  # pragma: no cover - 便于日志
        return self.value


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    LOCKED = "LOCKED"


class DataScope(StrEnum):
    ALL = "ALL"
    COMPANY = "COMPANY"
    DEPT = "DEPT"
    DEPT_TREE = "DEPT_TREE"
    PROJECT = "PROJECT"
    SELF = "SELF"
    CUSTOMER = "CUSTOMER"


class PermissionType(StrEnum):
    MENU = "menu"
    API = "api"
    BUTTON = "button"


class WorkflowStatus(StrEnum):
    DRAFT = "DRAFT"
    RUNNING = "RUNNING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELED = "CANCELED"


class WorkflowTaskStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    TRANSFERRED = "TRANSFERRED"
    SKIPPED = "SKIPPED"


class WorkflowAction(StrEnum):
    SUBMIT = "SUBMIT"
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    TRANSFER = "TRANSFER"
    ADD_SIGN = "ADD_SIGN"
    WITHDRAW = "WITHDRAW"
    URGE = "URGE"
    CC = "CC"


class NodeType(StrEnum):
    START = "START"
    APPROVAL = "APPROVAL"
    CC = "CC"
    END = "END"


class AssigneeMode(StrEnum):
    ANY = "ANY"
    ALL = "ALL"


class ExpenseStatus(StrEnum):
    DRAFT = "DRAFT"
    RUNNING = "RUNNING"
    REJECTED = "REJECTED"
    APPROVED = "APPROVED"
    VERIFIED = "VERIFIED"
    PAID = "PAID"
    ARCHIVED = "ARCHIVED"
    CANCELED = "CANCELED"


class ExpenseType(StrEnum):
    TRAVEL = "TRAVEL"
    ENTERTAIN = "ENTERTAIN"
    OFFICE = "OFFICE"
    SUBCONTRACT = "SUBCONTRACT"
    MATERIAL = "MATERIAL"
    OTHER = "OTHER"


class LeaveType(StrEnum):
    ANNUAL = "ANNUAL"
    PERSONAL = "PERSONAL"
    SICK = "SICK"
    COMP = "COMP"


class LeaveStatus(StrEnum):
    DRAFT = "DRAFT"
    RUNNING = "RUNNING"
    REJECTED = "REJECTED"
    APPROVED = "APPROVED"
    CANCELED = "CANCELED"


class DocumentCategory(StrEnum):
    INSTITUTION = "INSTITUTION"
    DISPATCH = "DISPATCH"
    SEAL = "SEAL"
    CONTRACT = "CONTRACT"


class DocumentStatus(StrEnum):
    DRAFT = "DRAFT"
    RUNNING = "RUNNING"
    REJECTED = "REJECTED"
    APPROVED = "APPROVED"
    CANCELED = "CANCELED"


class SecretLevel(StrEnum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    SECRET = "SECRET"


class ProjectStage(StrEnum):
    LAUNCH = "LAUNCH"
    PLAN = "PLAN"
    PLAN_CONFIRMED = "PLAN_CONFIRMED"
    EXECUTE = "EXECUTE"
    CLOSE = "CLOSE"
    ARCHIVED = "ARCHIVED"


class ProjectStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    CLOSED = "CLOSED"
    CANCELED = "CANCELED"
    ARCHIVED = "ARCHIVED"


class ProjectType(StrEnum):
    CONSTRUCTION = "CONSTRUCTION"
    SERVICE = "SERVICE"
    PRODUCT = "PRODUCT"
    OTHER = "OTHER"


class ProjectMemberRole(StrEnum):
    PM = "PM"
    MEMBER = "MEMBER"
    OBSERVER = "OBSERVER"


class TaskFlowStatus(StrEnum):
    TODO = "TODO"
    DOING = "DOING"
    DONE = "DONE"
    BLOCKED = "BLOCKED"


class ChangeType(StrEnum):
    SCOPE = "SCOPE"
    SCHEDULE = "SCHEDULE"
    BUDGET = "BUDGET"


class IssueStatus(StrEnum):
    OPEN = "OPEN"
    PROCESSING = "PROCESSING"
    CLOSED = "CLOSED"


class AcceptanceResult(StrEnum):
    PASS = "PASS"
    CONDITIONAL = "CONDITIONAL"
    FAIL = "FAIL"


class VendorStatus(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    BLACKLIST = "BLACKLIST"


class VendorType(StrEnum):
    SUBCONTRACT = "SUBCONTRACT"
    MATERIAL = "MATERIAL"
    SERVICE = "SERVICE"
    LEASE = "LEASE"


class VendorLevel(StrEnum):
    A = "A"
    B = "B"
    C = "C"


class ContractStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVING = "APPROVING"
    ACTIVE = "ACTIVE"
    SIGNED = "SIGNED"
    EXECUTING = "EXECUTING"
    CHANGING = "CHANGING"
    EXPIRED = "EXPIRED"
    COMPLETED = "COMPLETED"
    TERMINATED = "TERMINATED"
    CANCELED = "CANCELED"
    ARCHIVED = "ARCHIVED"


class ContractCategory(StrEnum):
    SALE = "SALE"
    PURCHASE = "PURCHASE"
    FRAMEWORK = "FRAMEWORK"
    LEASE = "LEASE"
    LABOR = "LABOR"
    OTHER = "OTHER"


class PartyType(StrEnum):
    CUSTOMER = "CUSTOMER"
    VENDOR = "VENDOR"
    OTHER = "OTHER"


class PartyRole(StrEnum):
    PARTY_A = "PARTY_A"
    PARTY_B = "PARTY_B"
    PARTY_C = "PARTY_C"


class PayDirection(StrEnum):
    RECEIVE = "RECEIVE"
    PAY = "PAY"


class PlanStatus(StrEnum):
    UNPAID = "UNPAID"
    PARTIAL = "PARTIAL"
    PAID = "PAID"
    OVERDUE = "OVERDUE"


class ReceivableStatus(StrEnum):
    OPEN = "OPEN"
    PARTIAL = "PARTIAL"
    SETTLED = "SETTLED"
    OVERDUE = "OVERDUE"
    CANCELED = "CANCELED"


class PayableStatus(StrEnum):
    OPEN = "OPEN"
    PARTIAL = "PARTIAL"
    SETTLED = "SETTLED"
    OVERDUE = "OVERDUE"
    CANCELED = "CANCELED"


class CustomerType(StrEnum):
    ENTERPRISE = "ENTERPRISE"
    GOV = "GOV"
    PERSON = "PERSON"


class CustomerStatus(StrEnum):
    LEAD = "LEAD"
    ACTIVE = "ACTIVE"
    DORMANT = "DORMANT"
    BLACKLIST = "BLACKLIST"


class CustomerLevel(StrEnum):
    STRATEGY = "STRATEGY"
    A = "A"
    B = "B"
    C = "C"


class OpportunityStage(StrEnum):
    NEW = "NEW"
    QUALIFIED = "QUALIFIED"
    OPPORTUNITY = "OPPORTUNITY"
    QUOTED = "QUOTED"
    WON = "WON"
    LOST = "LOST"


class BizType(StrEnum):
    RECEIVABLE = "RECEIVABLE"
    RECEIPT = "RECEIPT"
    PAYMENT = "PAYMENT"
    EXPENSE = "EXPENSE"


class PaymentStatus(StrEnum):
    PENDING = "PENDING"
    PAID = "PAID"
    CANCELED = "CANCELED"


class ReceiptStatus(StrEnum):
    REGISTERED = "REGISTERED"
    CANCELED = "CANCELED"


class RevenueStatus(StrEnum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    CANCELED = "CANCELED"


class PeriodStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class AccountType(StrEnum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    REVENUE = "REVENUE"
    COST = "COST"
    EXPENSE = "EXPENSE"


class NotificationType(StrEnum):
    APPROVAL = "APPROVAL"
    ALERT = "ALERT"
    SYSTEM = "SYSTEM"


class OutboxStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"


class ReportCode(StrEnum):
    OVERVIEW = "OVERVIEW"
    REVENUE = "REVENUE"
    CASHFLOW = "CASHFLOW"
    PROFIT = "PROFIT"
    PROJECT_PNL = "PROJECT_PNL"
    VENDOR_SPEND = "VENDOR_SPEND"
    APPROVAL_EFFICIENCY = "APPROVAL_EFFICIENCY"
    CUSTOMER_REVENUE = "CUSTOMER_REVENUE"
    RECEIVABLE_AGING = "RECEIVABLE_AGING"
    CONTRACT_EXEC = "CONTRACT_EXEC"
    CUSTOMER_CONCENTRATION = "CUSTOMER_CONCENTRATION"
    SALES_FUNNEL = "SALES_FUNNEL"


BIZ_TYPE_LABELS: dict[str, str] = {
    "EXPENSE": "报销审批",
    "LEAVE": "请假审批",
    "DOCUMENT": "文件审批",
    "PROJECT_INITIATION": "项目立项",
    "PROJECT_CHANGE": "项目变更",
    "PROJECT_ACCEPTANCE": "项目验收",
    "VENDOR_ONBOARD": "供应商准入",
    "CONTRACT": "合同审批",
    "CUSTOMER_CHANGE": "客户资料变更",
    "HANDOVER": "客户交接",
}

CUSTOMER_STATUS_LABELS: dict[str, str] = {
    "LEAD": "线索",
    "ACTIVE": "活跃",
    "DORMANT": "休眠",
    "BLACKLIST": "黑名单",
}

CUSTOMER_LEVEL_LABELS: dict[str, str] = {
    "STRATEGY": "战略客户",
    "A": "A类",
    "B": "B类",
    "C": "C类",
}

CONTRACT_CATEGORY_LABELS: dict[str, str] = {
    "SALE": "销售合同",
    "PURCHASE": "采购合同",
    "FRAMEWORK": "框架协议",
    "LEASE": "租赁合同",
    "LABOR": "劳务合同",
    "OTHER": "其他合同",
}

CONTRACT_STATUS_LABELS: dict[str, str] = {
    "DRAFT": "草稿",
    "APPROVING": "审批中",
    "ACTIVE": "执行中",
    "SIGNED": "已签署",
    "EXECUTING": "执行中",
    "CHANGING": "变更中",
    "EXPIRED": "已到期",
    "COMPLETED": "已完成",
    "TERMINATED": "已终止",
    "CANCELED": "已作废",
    "ARCHIVED": "已归档",
}

OPPORTUNITY_STAGE_LABELS: dict[str, str] = {
    "NEW": "新线索",
    "QUALIFIED": "已验证",
    "OPPORTUNITY": "商机",
    "QUOTED": "已报价",
    "WON": "赢单",
    "LOST": "输单",
}

CATEGORY_LABELS: dict[str, str] = {
    "TRAVEL": "差旅费",
    "ENTERTAIN": "招待费",
    "OFFICE": "办公费",
    "SUBCONTRACT": "分包费",
    "MATERIAL": "材料费",
    "OTHER": "其他",
    "ANNUAL": "年假",
    "PERSONAL": "事假",
    "SICK": "病假",
    "COMP": "调休",
}
