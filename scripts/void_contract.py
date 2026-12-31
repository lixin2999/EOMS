"""作废合同及其关联付款单、合同待办。

默认仅预览，不落库；确认无误后追加 ``--execute`` 执行。

用法：
    python scripts/void_contract.py HT-2026-EOMS-CG-0001 --reason "合同作废"
    python scripts/void_contract.py HT-2026-EOMS-CG-0001 --reason "合同作废" --execute
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import models  # noqa: E402,F401  确保全部模型注册到 Base.metadata
from app.db.session import session_scope  # noqa: E402
from app.models.contract import ContractTodo  # noqa: E402
from app.models.enums import ContractStatus, PaymentStatus  # noqa: E402
from app.models.finance import Payment  # noqa: E402
from app.models.vendor import Contract  # noqa: E402
from app.services.iam.audit import write_audit  # noqa: E402
from app.utils.datetime import now  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="作废指定合同，并作废其关联付款单与合同待办")
    parser.add_argument("contract_no", help="合同编号，例如 HT-2026-EOMS-CG-0001")
    parser.add_argument("--reason", default="合同作废", help="作废原因（默认：合同作废）")
    parser.add_argument(
        "--operator",
        default="script:void_contract",
        help="写入审计日志的操作人标识（默认：script:void_contract）",
    )
    parser.add_argument("--execute", action="store_true", help="确认执行；不传时仅预览")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    contract_no = args.contract_no.strip()
    reason = (args.reason or "合同作废").strip() or "合同作废"

    with session_scope() as db:
        contract = db.execute(
            select(Contract).where(Contract.no == contract_no)
        ).scalar_one_or_none()
        if contract is None:
            print(f"未找到合同：{contract_no}")
            return 1

        payments = list(
            db.execute(
                select(Payment)
                .where(Payment.contract_id == contract.id)
                .order_by(Payment.id)
            )
            .scalars()
            .all()
        )
        todos = list(
            db.execute(
                select(ContractTodo)
                .where(ContractTodo.contract_id == contract.id)
                .order_by(ContractTodo.id)
            )
            .scalars()
            .all()
        )
        active_payments = [row for row in payments if row.status != PaymentStatus.CANCELED.value]
        active_todos = [row for row in todos if row.status != "CANCELED"]

        print(f"合同：{contract.no}（id={contract.id}，当前状态={contract.status}）")
        print(
            f"付款单：共 {len(payments)} 张，待作废 {len(active_payments)} 张"
            + (
                " -> "
                + ", ".join(f"{row.no}[{row.status}]" for row in active_payments)
                if active_payments
                else ""
            )
        )
        print(
            f"合同待办：共 {len(todos)} 条，待作废 {len(active_todos)} 条"
            + (
                " -> "
                + ", ".join(f"#{row.id}[{row.status}]" for row in active_todos)
                if active_todos
                else ""
            )
        )

        if not args.execute:
            print("预览模式：未修改数据库；确认后追加 --execute 执行。")
            return 0

        stamp = now()
        if contract.status != ContractStatus.TERMINATED.value:
            before_status = contract.status
            contract.status = ContractStatus.TERMINATED.value
            contract.version = int(contract.version or 1) + 1
            contract.remark = (
                (contract.remark or "")[:800] + f"｜作废：{reason[:180]}"
            )[:1000]
            write_audit(
                db,
                user=None,
                username=args.operator,
                company_id=contract.company_id,
                action="CONTRACT_TERMINATED",
                target_type="CONTRACT",
                target_id=contract.id,
                before={"status": before_status},
                after={"status": contract.status, "reason": reason},
            )

        for payment in active_payments:
            before_status = payment.status
            payment.status = PaymentStatus.CANCELED.value
            payment.version = int(payment.version or 1) + 1
            write_audit(
                db,
                user=None,
                username=args.operator,
                company_id=payment.company_id,
                action="CANCEL_PAYMENT",
                target_type="PAYMENT",
                target_id=payment.id,
                before={"status": before_status},
                after={"status": payment.status, "reason": reason, "contract_no": contract.no},
            )

        for todo in active_todos:
            before_status = todo.status
            todo.status = "CANCELED"
            write_audit(
                db,
                user=None,
                username=args.operator,
                company_id=todo.company_id,
                action="CANCEL_CONTRACT_TODO",
                target_type="CONTRACT_TODO",
                target_id=todo.id,
                before={"status": before_status},
                after={"status": todo.status, "reason": reason, "contract_no": contract.no},
            )

        db.flush()
        print(
            f"已作废合同 {contract.no}；付款单 {len(active_payments)} 张；"
            f"合同待办 {len(active_todos)} 条（{stamp:%Y-%m-%d %H:%M:%S}）。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
