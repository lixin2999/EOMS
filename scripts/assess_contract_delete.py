"""只读评估合同删除影响，不修改任何数据。

用法：
    python scripts/assess_contract_delete.py HT-2026-EOMS-CG-0001
    python scripts/assess_contract_delete.py 11

输出该合同在各业务表中的直接引用数量及样例，覆盖合同子表、财务单据、
供应商项目分摊、审批流程、附件/通知与审计日志，用于判断删除风险。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import inspect, text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import models  # noqa: E402,F401  确保全部模型注册到 Base.metadata
from app.db.session import session_scope  # noqa: E402

AUDIT_TABLE = "sys_audit_log"
WORKFLOW_CHILD_TABLES = ("wf_task", "wf_record", "wf_cc")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="只读评估指定合同的删除影响")
    parser.add_argument("contract", help="合同编号或合同 ID，例如 HT-2026-EOMS-CG-0001 或 11")
    return parser.parse_args()


def _truncate(value: Any, limit: int = 120) -> Any:
    if value is None:
        return None
    text_value = str(value)
    return text_value if len(text_value) <= limit else text_value[:limit] + "…"


def _expand_condition(
    where_sql: str, params: dict[str, Any], prefix: str
) -> tuple[str, dict[str, Any]]:
    """把 ``col IN :ids`` 展开为普通占位符，兼容 SQLite/PostgreSQL text()。"""
    expanded_sql = where_sql
    expanded_params: dict[str, Any] = {}
    for key, value in params.items():
        values = list(value) if isinstance(value, (list, tuple, set)) else [value]
        if not values:
            return "1=0", {}
        names = []
        for index, item in enumerate(values):
            name = f"{prefix}_{key}_{index}"
            expanded_params[name] = item
            names.append(f":{name}")
        expanded_sql = re.sub(
            rf":{re.escape(key)}\b", f"({', '.join(names)})", expanded_sql
        )
    return expanded_sql, expanded_params


def _sample_rows(
    db: Any, table: str, where_sql: str, params: dict[str, Any], limit: int = 5
) -> list[dict[str, Any]]:
    rows = db.execute(
        text(f'SELECT * FROM "{table}" WHERE {where_sql} LIMIT :sample_limit'),
        {**params, "sample_limit": limit},
    ).mappings()
    return [
        {key: _truncate(value) for key, value in dict(row).items()}
        for row in rows
    ]


def main() -> int:
    args = parse_args()
    key = args.contract.strip()
    if not key:
        print("请提供合同编号或合同 ID")
        return 1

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

        contract_id = int(target["id"])
        contract_no = str(target["no"])
        print(
            f"合同：{contract_no}（id={contract_id}，状态={target.get('status')}，"
            f"金额={target.get('amount')}，公司={target.get('company_id')}）"
        )

        inspector = inspect(db.get_bind())
        table_names = sorted(inspector.get_table_names())
        column_cache = {
            table: {column["name"] for column in inspector.get_columns(table)}
            for table in table_names
        }

        # table -> [(where_sql, params, note), ...]，同表多个条件最终用 OR 合并去重计数
        conditions: dict[str, list[tuple[str, dict[str, Any], str]]] = {}

        def add_condition(
            table: str, where_sql: str, params: dict[str, Any] | None = None, note: str = ""
        ) -> None:
            if table not in column_cache:
                return
            conditions.setdefault(table, []).append((where_sql, params or {}, note))

        # 1) 扫描所有含 contract_id / contract_no 列的表（含合同子表、财务、供应商分摊等）
        for table in table_names:
            if table == "vd_contract":
                continue
            cols = column_cache[table]
            clauses: list[str] = []
            params: dict[str, Any] = {}
            if "contract_id" in cols:
                clauses.append("contract_id = :contract_id")
                params["contract_id"] = contract_id
            if "contract_no" in cols:
                clauses.append("contract_no = :contract_no")
                params["contract_no"] = contract_no
            if clauses:
                add_condition(table, " OR ".join(clauses), params)

        # 2) 审批实例及流程子表
        if "wf_instance" in column_cache and {"biz_type", "biz_id"} <= column_cache["wf_instance"]:
            workflow_ids = db.execute(
                text(
                    "SELECT id FROM wf_instance "
                    "WHERE biz_type = 'CONTRACT' AND biz_id = :contract_id"
                ),
                {"contract_id": contract_id},
            ).scalars().all()
            if workflow_ids:
                add_condition(
                    "wf_instance",
                    "biz_type = 'CONTRACT' AND biz_id = :contract_id",
                    {"contract_id": contract_id},
                )
                id_tuple = tuple(int(item) for item in workflow_ids)
                note = f"合同审批实例 {list(id_tuple)}"
                for child in WORKFLOW_CHILD_TABLES:
                    if child in column_cache and "instance_id" in column_cache[child]:
                        add_condition(child, "instance_id IN :ids", {"ids": id_tuple}, note)

        # 3) 通知 / 文件业务引用
        for table in ("sys_notification", "sys_file"):
            if table in column_cache and {"biz_type", "biz_id"} <= column_cache[table]:
                add_condition(
                    table,
                    "biz_type = 'CONTRACT' AND biz_id = :contract_id",
                    {"contract_id": contract_id},
                )

        # 4) 合同主档/附件直接关联的文件 ID
        file_ids: set[int] = set()
        if target.get("file_id"):
            file_ids.add(int(target["file_id"]))
        if "contract_attachment" in column_cache and "file_id" in column_cache["contract_attachment"]:
            attachment_file_ids = db.execute(
                text("SELECT file_id FROM contract_attachment WHERE contract_id = :contract_id"),
                {"contract_id": contract_id},
            ).scalars().all()
            file_ids.update(int(item) for item in attachment_file_ids if item)
        if file_ids and "sys_file" in column_cache:
            add_condition(
                "sys_file",
                "id IN :file_ids",
                {"file_ids": tuple(sorted(file_ids))},
                "合同主档/附件直接引用",
            )

        # 5) 核销明细（PAYMENT: source=付款单/target=应付单；RECEIPT: source=收款单/target=应收单）
        def _related_ids(table: str) -> tuple[int, ...]:
            if table not in column_cache or "contract_id" not in column_cache[table]:
                return ()
            return tuple(
                int(item)
                for item in db.execute(
                    text(f'SELECT id FROM "{table}" WHERE contract_id = :contract_id'),
                    {"contract_id": contract_id},
                ).scalars().all()
            )

        payment_ids = _related_ids("fin_payment")
        payable_ids = _related_ids("fin_payable")
        receipt_ids = _related_ids("fin_receipt")
        receivable_ids = _related_ids("fin_receivable")
        if "fin_settlement" in column_cache:
            settlement_clauses: list[str] = []
            settlement_params: dict[str, Any] = {}
            if payment_ids:
                settlement_clauses.append(
                    "(biz_type = :biz_payment AND source_id IN :payment_ids)"
                )
                settlement_params["biz_payment"] = "PAYMENT"
                settlement_params["payment_ids"] = payment_ids
            if payable_ids:
                settlement_clauses.append(
                    "(biz_type = :biz_payable AND target_id IN :payable_ids)"
                )
                settlement_params["biz_payable"] = "PAYMENT"
                settlement_params["payable_ids"] = payable_ids
            if receipt_ids:
                settlement_clauses.append(
                    "(biz_type = :biz_receipt AND source_id IN :receipt_ids)"
                )
                settlement_params["biz_receipt"] = "RECEIPT"
                settlement_params["receipt_ids"] = receipt_ids
            if receivable_ids:
                settlement_clauses.append(
                    "(biz_type = :biz_receivable AND target_id IN :receivable_ids)"
                )
                settlement_params["biz_receivable"] = "RECEIPT"
                settlement_params["receivable_ids"] = receivable_ids
            if settlement_clauses:
                add_condition(
                    "fin_settlement",
                    " OR ".join(settlement_clauses),
                    settlement_params,
                    "由付款/收款/应收/应付单关联的核销明细",
                )

        # 6) 审计日志（建议保留，不构成删除阻塞）
        if AUDIT_TABLE in column_cache and {"target_type", "target_id"} <= column_cache[AUDIT_TABLE]:
            add_condition(
                AUDIT_TABLE,
                "target_type = 'CONTRACT' AND target_id = :target_id",
                {"target_id": str(contract_id)},
                "审计日志（建议保留，不随合同删除）",
            )

        impacts: dict[str, dict[str, Any]] = {}
        for table in sorted(conditions):
            clauses: list[str] = []
            params: dict[str, Any] = {}
            notes: list[str] = []
            for index, (where_sql, raw_params, note) in enumerate(conditions[table]):
                clause, clause_params = _expand_condition(where_sql, raw_params, f"q{index}")
                clauses.append(f"({clause})")
                params.update(clause_params)
                if note and note not in notes:
                    notes.append(note)
            combined_where = " OR ".join(clauses)
            count = int(
                db.execute(
                    text(f'SELECT count(*) FROM "{table}" WHERE {combined_where}'),
                    params,
                ).scalar_one()
            )
            if count:
                impacts[table] = {
                    "count": count,
                    "note": "；".join(notes),
                    "where": combined_where,
                    "params": params,
                }

        print("\n直接关联统计（非零项）：")
        if not impacts:
            print("  无任何直接关联记录")
        else:
            for table in sorted(impacts):
                item = impacts[table]
                suffix = f"（{item['note']}）" if item["note"] else ""
                print(f"  {table}: {item['count']} 条{suffix}")
                try:
                    samples = _sample_rows(db, table, item["where"], item["params"])
                except Exception as exc:  # noqa: BLE001 - 样例失败不影响统计结论
                    print(f"    样例读取失败：{exc}")
                    continue
                for sample in samples:
                    keys = list(sample.keys())[:8]
                    brief = ", ".join(f"{col}={sample[col]}" for col in keys)
                    print(f"    - {brief}")

        print("\n结论提示：")
        blocking = [table for table in impacts if table != AUDIT_TABLE]
        if blocking:
            print("  存在业务关联记录：" + "、".join(sorted(blocking)))
            print("  删除合同前需逐项确认保留/清理方案，不建议直接删除。")
        else:
            print("  除审计日志外无业务关联记录，删除合同主档风险低；")
            print("  删除前仍建议备份数据库，并确认是否保留审计日志与文件对象。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
