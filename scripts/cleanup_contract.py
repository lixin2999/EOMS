"""受控物理清理已作废合同及其关联数据。

默认仅预览，不修改数据库；确认无误后追加 ``--execute`` 执行。
仅允许清理状态为 ``CANCELED``（已作废）的合同；发现任何未预期的业务引用
（付款、收款、应收、成本、审批、通知等）时会中止，不会执行删除。

用法：
    python scripts/cleanup_contract.py HT-2026-EOMS-CG-0001
    python scripts/cleanup_contract.py HT-2026-EOMS-CG-0001 --execute
    python scripts/cleanup_contract.py HT-2026-EOMS-CG-0001 --execute --delete-files

说明：
    - 默认保留 sys_file 记录及 MinIO/本地对象；只有显式传 ``--delete-files``
      且文件未被其他业务记录引用时，才删除 sys_file 记录及存储对象。
    - sys_audit_log 始终保留，并追加一条 DELETE_CONTRACT 审计日志。
    - 建议执行前先运行 ``bash scripts/backup.sh`` 完成数据库与对象存储备份。
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, inspect, text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import models  # noqa: E402,F401  确保全部模型注册到 Base.metadata
from app.db.session import session_scope  # noqa: E402
from app.models.enums import ContractStatus  # noqa: E402
from app.models.vendor import Contract  # noqa: E402
from app.services import storage  # noqa: E402
from app.services.iam.audit import snapshot, write_audit  # noqa: E402
from app.utils.datetime import now  # noqa: E402

# 允许随合同清理的业务表（按子表优先顺序删除）
ALLOWED_TABLES = (
    "fin_payable",
    "contract_payment_plan",
    "contract_project",
    "contract_party",
    "contract_change",
    "contract_attachment",
    "contract_todo",
    "vd_vendor_project",
)
AUDIT_TABLE = "sys_audit_log"
ALLOWED_PAYABLE_STATUSES = {"OPEN", "OVERDUE", "CANCELED"}
ALLOWED_PLAN_STATUSES = {"UNPAID", "OVERDUE"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="受控物理清理已作废合同及其关联数据")
    parser.add_argument("contract", help="合同编号或合同 ID，例如 HT-2026-EOMS-CG-0001 或 11")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="确认执行删除；不传时仅预览",
    )
    parser.add_argument(
        "--delete-files",
        action="store_true",
        help="同时删除未被其他业务引用的合同文件记录及存储对象（需配合 --execute）",
    )
    parser.add_argument(
        "--reason",
        default="合同清理",
        help="写入删除审计日志的原因（默认：合同清理）",
    )
    parser.add_argument(
        "--operator",
        default="script:cleanup_contract",
        help="写入审计日志的操作人标识（默认：script:cleanup_contract）",
    )
    return parser.parse_args()


def _to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except Exception:  # noqa: BLE001
        return Decimal("0")


def _contract_where(columns: set[str]) -> tuple[str, dict[str, Any]]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if "contract_id" in columns:
        clauses.append("contract_id = :contract_id")
        params["contract_id"] = None
    if "contract_no" in columns:
        clauses.append("contract_no = :contract_no")
        params["contract_no"] = None
    if not clauses:
        return "1=0", params
    return " OR ".join(clauses), params


def _count_where(db: Any, table: str, where_sql: str, params: dict[str, Any]) -> int:
    return int(
        db.execute(
            text(f'SELECT count(*) FROM "{table}" WHERE {where_sql}'),
            params,
        ).scalar_one()
    )


def _in_clause(column: str, values: list[int]) -> str:
    # 内部生成的安全整数列表，避免为占位符展开引入额外复杂度
    joined = ", ".join(str(int(item)) for item in values)
    return f"{column} IN ({joined})" if joined else "1=0"


def _not_in_clause(column: str, values: set[int]) -> str:
    joined = ", ".join(str(int(item)) for item in sorted(values))
    return f"{column} NOT IN ({joined})" if joined else "1=1"


def _json_contains_file(value: Any, file_id: int) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:  # noqa: BLE001
            return value.strip() == str(file_id)
    if isinstance(value, dict):
        return any(_json_contains_file(item, file_id) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_json_contains_file(item, file_id) for item in value)
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value == file_id
    if isinstance(value, str):
        return value.isdigit() and int(value) == file_id
    return False


def _is_json_type(column_type: Any) -> bool:
    if isinstance(column_type, JSON):
        return True
    return "JSON" in type(column_type).__name__.upper()


def _external_file_refs(
    db: Any,
    table_names: list[str],
    column_types: dict[str, dict[str, Any]],
    file_id: int,
    skip_id_columns: dict[str, set[int]],
) -> list[str]:
    """检查文件是否仍被其他业务记录引用。"""
    refs: list[str] = []
    for table in table_names:
        if table == "sys_file":
            continue
        cols = column_types.get(table, {})
        for col_name, col_type in cols.items():
            lower = col_name.lower()
            is_json = _is_json_type(col_type)
            if is_json and "file" in lower:
                rows = db.execute(
                    text(f'SELECT id, "{col_name}" FROM "{table}" WHERE "{col_name}" IS NOT NULL')
                ).all()
                matched = 0
                skip_ids = skip_id_columns.get(table, set())
                for row_id, value in rows:
                    if int(row_id) in skip_ids:
                        continue
                    if _json_contains_file(value, file_id):
                        matched += 1
                if matched:
                    refs.append(f"{table}.{col_name}（{matched} 条）")
                continue
            if is_json:
                continue
            if not (lower == "file_id" or lower.endswith("_file_id")):
                continue
            where = f'"{col_name}" = :file_id'
            skip_ids = skip_id_columns.get(table, set())
            if skip_ids and "id" in cols:
                where += " AND " + _not_in_clause("id", skip_ids)
            count = _count_where(db, table, where, {"file_id": file_id})
            if count:
                refs.append(f"{table}.{col_name}（{count} 条）")
    return refs


def main() -> int:
    args = parse_args()
    key = args.contract.strip()
    if not key:
        print("请提供合同编号或合同 ID")
        return 1
    reason = (args.reason or "合同清理").strip() or "合同清理"

    objects_to_delete: list[str] = []

    with session_scope() as db:
        target = db.execute(
            text(
                "SELECT * FROM vd_contract "
                "WHERE no = :key OR CAST(id AS TEXT) = :key "
                "ORDER BY CASE WHEN no = :key THEN 0 ELSE 1 END LIMIT 1"
            ),
            {"key": key},
        ).mappings().first()
        if target is None:
            print(f"未找到合同：{key}")
            return 1

        contract = db.get(Contract, int(target["id"]))
        if contract is None:
            print(f"未找到合同：{key}")
            return 1

        contract_id = int(contract.id)
        contract_no = str(contract.no)
        print(
            f"合同：{contract_no}（id={contract_id}，状态={contract.status}，"
            f"金额={contract.amount}，公司={contract.company_id}）"
        )
        if contract.status != ContractStatus.CANCELED.value:
            print(f"已中止：仅允许清理状态为 CANCELED 的合同，当前状态为 {contract.status}。")
            return 1

        inspector = inspect(db.get_bind())
        table_names = sorted(inspector.get_table_names())
        column_types: dict[str, dict[str, Any]] = {}
        column_names: dict[str, set[str]] = {}
        for table in table_names:
            cols = inspector.get_columns(table)
            column_types[table] = {col["name"]: col["type"] for col in cols}
            column_names[table] = {col["name"] for col in cols}

        blockers: list[str] = []
        plans: list[dict[str, Any]] = []
        counts: dict[str, int] = {}

        # 1) 扫描所有 contract_id / contract_no 直接引用
        for table in table_names:
            if table in {"vd_contract", AUDIT_TABLE}:
                continue
            cols = column_names[table]
            if "contract_id" not in cols and "contract_no" not in cols:
                continue
            where_sql, params = _contract_where(cols)
            if "contract_id" in cols:
                params["contract_id"] = contract_id
            if "contract_no" in cols:
                params["contract_no"] = contract_no
            count = _count_where(db, table, where_sql, params)
            if not count:
                continue
            if table not in ALLOWED_TABLES:
                blockers.append(f"{table}：{count} 条（不在允许清理清单内）")
                continue
            counts[table] = count
            plans.append({"table": table, "where": where_sql, "params": params, "count": count})

        # 2) 审批/通知等 biz_type + biz_id 的业务引用一律要求人工复核
        for table in table_names:
            if table in {"sys_file", AUDIT_TABLE}:
                continue
            cols = column_names[table]
            if not {"biz_type", "biz_id"} <= cols:
                continue
            count = _count_where(
                db,
                table,
                "biz_type = 'CONTRACT' AND biz_id = :contract_id",
                {"contract_id": contract_id},
            )
            if count:
                blockers.append(f"{table}：{count} 条（合同业务引用，需人工复核）")

        # 3) 财务应付单：仅允许未付款、无核销且状态安全的记录
        payable_rows: list[dict[str, Any]] = []
        if counts.get("fin_payable"):
            cols = column_names["fin_payable"]
            where_sql, params = _contract_where(cols)
            if "contract_id" in cols:
                params["contract_id"] = contract_id
            if "contract_no" in cols:
                params["contract_no"] = contract_no
            payable_rows = [
                dict(row)
                for row in db.execute(
                    text(f'SELECT * FROM "fin_payable" WHERE {where_sql}'), params
                )
                .mappings()
                .all()
            ]
            payable_ids = [int(row["id"]) for row in payable_rows]
            for row in payable_rows:
                if _to_decimal(row.get("paid_amount")) != Decimal("0"):
                    blockers.append(
                        f"fin_payable#{row['id']}（{row.get('no')}）已存在付款金额 "
                        f"{row.get('paid_amount')}，需人工复核"
                    )
                if row.get("status") not in ALLOWED_PAYABLE_STATUSES:
                    blockers.append(
                        f"fin_payable#{row['id']}（{row.get('no')}）状态为 {row.get('status')}，需人工复核"
                    )
            if payable_ids:
                if "fin_payment" in column_names and "payable_id" in column_names["fin_payment"]:
                    payment_refs = int(
                        db.execute(
                            text(
                                "SELECT count(*) FROM fin_payment WHERE "
                                + _in_clause("payable_id", payable_ids)
                            )
                        ).scalar_one()
                    )
                    if payment_refs:
                        blockers.append(f"fin_payment.payable_id：{payment_refs} 条引用待清理应付单")
                if "fin_settlement" in column_names:
                    settlement_refs = int(
                        db.execute(
                            text(
                                "SELECT count(*) FROM fin_settlement WHERE biz_type = 'PAYMENT' AND "
                                + _in_clause("target_id", payable_ids)
                            )
                        ).scalar_one()
                    )
                    if settlement_refs:
                        blockers.append(f"fin_settlement：{settlement_refs} 条付款核销引用待清理应付单")

        # 4) 付款计划：仅允许未核销的计划
        if counts.get("contract_payment_plan"):
            cols = column_names["contract_payment_plan"]
            where_sql, params = _contract_where(cols)
            if "contract_id" in cols:
                params["contract_id"] = contract_id
            if "contract_no" in cols:
                params["contract_no"] = contract_no
            plan_rows = (
                db.execute(text(f'SELECT * FROM "contract_payment_plan" WHERE {where_sql}'), params)
                .mappings()
                .all()
            )
            for row in plan_rows:
                if _to_decimal(row.get("settled_amount")) != Decimal("0"):
                    blockers.append(
                        f"contract_payment_plan#{row['id']}（{row.get('name')}）已核销 "
                        f"{row.get('settled_amount')}，需人工复核"
                    )
                if row.get("status") not in ALLOWED_PLAN_STATUSES:
                    blockers.append(
                        f"contract_payment_plan#{row['id']}（{row.get('name')}）状态为 "
                        f"{row.get('status')}，需人工复核"
                    )

        # 5) 合同待办：仅允许已作废待办
        if counts.get("contract_todo"):
            cols = column_names["contract_todo"]
            where_sql, params = _contract_where(cols)
            if "contract_id" in cols:
                params["contract_id"] = contract_id
            if "contract_no" in cols:
                params["contract_no"] = contract_no
            todo_rows = (
                db.execute(text(f'SELECT * FROM "contract_todo" WHERE {where_sql}'), params)
                .mappings()
                .all()
            )
            for row in todo_rows:
                if row.get("status") != "CANCELED":
                    blockers.append(
                        f"contract_todo#{row['id']} 状态为 {row.get('status')}，需先作废或人工复核"
                    )

        # 6) 合同文件：收集主档与附件文件，检查外部引用
        attachment_ids: set[int] = set()
        candidate_file_ids: set[int] = set()
        if getattr(contract, "file_id", None):
            candidate_file_ids.add(int(contract.file_id))
        if "contract_attachment" in column_names:
            attachment_rows = (
                db.execute(
                    text(
                        "SELECT id, file_id FROM contract_attachment "
                        "WHERE contract_id = :contract_id"
                    ),
                    {"contract_id": contract_id},
                )
                .mappings()
                .all()
            )
            for row in attachment_rows:
                attachment_ids.add(int(row["id"]))
                if row.get("file_id"):
                    candidate_file_ids.add(int(row["file_id"]))
        if "sys_file" in column_names:
            extra_rows = (
                db.execute(
                    text(
                        "SELECT id FROM sys_file WHERE biz_type = 'CONTRACT' AND biz_id = :contract_id"
                    ),
                    {"contract_id": contract_id},
                )
                .scalars()
                .all()
            )
            candidate_file_ids.update(int(item) for item in extra_rows if item)

        file_rows: list[dict[str, Any]] = []
        file_delete_ids: list[int] = []
        file_keep_reasons: dict[int, str] = {}
        if candidate_file_ids and "sys_file" in column_names:
            file_rows = [
                dict(row)
                for row in db.execute(
                    text(
                        "SELECT id, name, path, size, biz_type, biz_id FROM sys_file WHERE "
                        + _in_clause("id", sorted(candidate_file_ids))
                    )
                )
                .mappings()
                .all()
            ]
            skip_id_columns = {
                "vd_contract": {contract_id},
                "contract_attachment": attachment_ids,
            }
            for row in file_rows:
                file_id = int(row["id"])
                external_refs = _external_file_refs(
                    db,
                    table_names,
                    column_types,
                    file_id,
                    skip_id_columns,
                )
                if external_refs:
                    file_keep_reasons[file_id] = "被其他业务记录引用：" + "、".join(external_refs[:5])
                elif not args.delete_files:
                    file_keep_reasons[file_id] = "未传 --delete-files，保留 sys_file 记录与存储对象"
                else:
                    file_delete_ids.append(file_id)

        # 7) 输出执行计划
        print("\n计划清理（按顺序）：")
        if plans:
            for plan in plans:
                table = plan["table"]
                print(f"  {table}: {plan['count']} 条")
                if table == "fin_payable":
                    for row in payable_rows:
                        print(
                            f"    - id={row['id']} no={row.get('no')} "
                            f"amount={row.get('amount')} paid={row.get('paid_amount')} "
                            f"status={row.get('status')}"
                        )
        else:
            print("  无可清理的合同子表/财务记录")

        if file_rows:
            print("\n合同文件：")
            for row in file_rows:
                file_id = int(row["id"])
                action = "删除（记录 + 存储对象）" if file_id in file_delete_ids else "保留"
                why = "" if file_id in file_delete_ids else f"；原因：{file_keep_reasons.get(file_id, '')}"
                print(
                    f"  - sys_file#{file_id} {row.get('name')} "
                    f"size={row.get('size')} path={row.get('path')} -> {action}{why}"
                )
        else:
            print("\n合同文件：无关联 sys_file 记录")

        audit_count = 0
        if AUDIT_TABLE in column_names and {"target_type", "target_id"} <= column_names[AUDIT_TABLE]:
            audit_count = _count_where(
                db,
                AUDIT_TABLE,
                "target_type = 'CONTRACT' AND target_id = :target_id",
                {"target_id": str(contract_id)},
            )
        print(f"\n审计日志：保留现有 {audit_count} 条，并新增 1 条 DELETE_CONTRACT 审计日志。")

        if blockers:
            print("\n已中止，存在以下未预期/高风险引用：")
            for item in blockers:
                print(f"  - {item}")
            print("未修改任何数据。请先逐项核对处理后再执行清理。")
            return 1

        if not args.execute:
            print("\n预览模式：未修改数据库；确认后追加 --execute 执行。")
            if args.delete_files:
                print("已指定 --delete-files；确认预览中的文件处理计划后执行。")
            return 0

        # 8) 执行清理（单事务）
        plan_by_table = {item["table"]: item for item in plans}
        for table in ALLOWED_TABLES:
            plan = plan_by_table.get(table)
            if not plan:
                continue
            result = db.execute(
                text(f'DELETE FROM "{table}" WHERE {plan["where"]}'),
                plan["params"],
            )
            print(f"已删除 {table}：{result.rowcount} 条")

        if file_delete_ids:
            result = db.execute(
                text(
                    "DELETE FROM sys_file WHERE "
                    + _in_clause("id", file_delete_ids)
                )
            )
            print(f"已删除 sys_file：{result.rowcount} 条")
            paths = [str(row["path"]) for row in file_rows if int(row["id"]) in set(file_delete_ids)]
            for path in paths:
                still_shared = db.execute(
                    text("SELECT count(*) FROM sys_file WHERE path = :path"),
                    {"path": path},
                ).scalar_one()
                if not still_shared:
                    objects_to_delete.append(path)
                else:
                    print(f"同一路径仍被其他 sys_file 记录引用，保留存储对象：{path}")

        deleted_file_details = [
            {
                "id": int(row["id"]),
                "name": row.get("name"),
                "path": row.get("path"),
                "size": row.get("size"),
            }
            for row in file_rows
            if int(row["id"]) in set(file_delete_ids)
        ]
        kept_file_details = [
            {
                "id": int(row["id"]),
                "name": row.get("name"),
                "path": row.get("path"),
                "reason": file_keep_reasons.get(int(row["id"]), ""),
            }
            for row in file_rows
            if int(row["id"]) not in set(file_delete_ids)
        ]
        before = snapshot(contract)
        write_audit(
            db,
            user=None,
            username=args.operator,
            company_id=contract.company_id,
            action="DELETE_CONTRACT",
            target_type="CONTRACT",
            target_id=contract_id,
            before=before,
            after={
                "deleted": True,
                "reason": reason,
                "deleted_counts": counts,
                "deleted_file_ids": file_delete_ids,
                "deleted_files": deleted_file_details,
                "kept_files": kept_file_details,
                "audit_logs_retained": audit_count,
            },
        )
        db.delete(contract)
        db.flush()
        print(f"已删除合同主档：{contract_no}（id={contract_id}）")
        print(f"已写入 DELETE_CONTRACT 审计日志（{now():%Y-%m-%d %H:%M:%S}）。")

    # 事务提交后再删除存储对象，避免数据库回滚造成文件丢失
    for path in objects_to_delete:
        storage.delete_object(path)
        print(f"已提交存储对象删除：{path}")

    print("\n清理完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
