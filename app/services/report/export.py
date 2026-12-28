"""报表导出：Excel（openpyxl）与 PDF（reportlab，内置中文 CID 字体）。

导出数据与在线报表共用 ``services.report.metrics`` 的口径，避免两套数字。
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from app.core.errors import BusinessRuleError

REPORT_TITLES = {
    "OVERVIEW": "经营总览",
    "REVENUE": "营收报表",
    "CASHFLOW": "现金流量表",
    "PROFIT": "利润表",
    "PROJECT_PNL": "项目损益表",
    "VENDOR_SPEND": "供应商支出分析",
    "APPROVAL_EFFICIENCY": "审批效率报表",
    "CUSTOMER_REVENUE": "客户营收分析",
    "RECEIVABLE_AGING": "应收账龄分析",
    "CONTRACT_EXEC": "合同执行与履约",
    "CUSTOMER_CONCENTRATION": "客户集中度",
    "SALES_FUNNEL": "销售漏斗",
}

DETAIL_KEYS = ("monthly", "items", "rows", "trend", "evaluations")
PDF_MAX_DETAIL_ROWS = 2000


def _pdf_text(value: Any) -> str:
    """把任意值转为 reportlab Paragraph 安全文本（转义 XML 实体，换行转 <br/>）。"""
    if value is None:
        return ""
    text = escape(str(value))
    return text.replace("\r\n", "<br/>").replace("\n", "<br/>").replace("\r", "<br/>")


def _excel_cell(value: Any) -> Any:
    """防止 Excel/CSV 公式注入：危险前缀的文本加前导单引号。"""
    if isinstance(value, str) and value[:1] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + value
    return value


def _label(key: str) -> str:
    return {
        "period": "期间",
        "revenue": "营收",
        "cost": "成本",
        "expense": "报销费用",
        "profit": "利润",
        "gross_profit": "毛利",
        "gross_margin": "毛利率",
        "receipt": "收款",
        "payment": "付款",
        "inflow": "现金流入",
        "outflow": "现金流出",
        "net": "净现金流",
        "cumulative": "累计净现金流",
        "amount": "金额",
        "count": "笔数",
        "project_id": "项目ID",
        "customer_id": "客户ID",
        "vendor_id": "供应商ID",
        "vendor_name": "供应商",
        "level": "等级",
        "score": "评分",
        "spend": "支出",
        "contract_amount": "合同额",
        "ratio": "占比(%)",
        "margin": "利润率",
        "biz_type": "业务类型",
        "total": "总数",
        "approved": "已通过",
        "rejected": "已驳回",
        "avg_hours": "平均耗时(小时)",
        "reject_rate": "驳回率(%)",
        "overdue_tasks": "超时任务",
        "overdue_rate": "逾期率(%)",
        "budget_amount": "预算",
        "cost_variance": "成本偏差",
        "milestone_rate": "里程碑达成率",
        "year": "年度",
        "start": "开始期间",
        "end": "结束期间",
        "total_inflow": "总流入",
        "total_outflow": "总流出",
        "customer_name": "客户",
        "industry": "行业",
        "group_by": "分组维度",
        "yoy": "同比(%)",
        "total_contract_amount": "合同额合计",
        "total_revenue": "营收合计",
        "total_receipt": "收款合计",
        "total_cost": "成本合计",
        "total_gross_profit": "毛利合计",
        "total_balance": "应收余额",
        "total_overdue": "逾期金额",
        "overdue_amount": "逾期金额",
        "max_overdue_days": "最长逾期天数",
        "risk_level": "风险等级",
        "not_due": "未到期",
        "overdue_1_30": "逾期1-30天",
        "overdue_31_60": "逾期31-60天",
        "overdue_61_90": "逾期61-90天",
        "overdue_over_90": "逾期90天以上",
        "customer_count": "客户数",
        "bucket": "账龄区间",
        "executed": "已执行额",
        "exec_rate": "执行率(%)",
        "overdue_plans": "逾期付款计划数",
        "overdue_plan_count": "逾期付款计划数",
        "expiring": "即将到期",
        "expiring_count": "到期合同数",
        "contract_no": "合同编号",
        "contract_name": "合同名称",
        "category": "类别",
        "category_name": "类别名称",
        "total_contracts": "合同数",
        "total_amount": "合同额合计",
        "total_executed": "已执行额合计",
        "status": "状态",
        "source": "数据来源",
        "top_n": "Top N",
        "top1_ratio": "Top1占比(%)",
        "cr5": "CR5(%)",
        "cr10": "CR10(%)",
        "warning": "依赖度预警",
        "rank": "排名",
        "cumulative_ratio": "累计占比(%)",
        "lead_count": "线索数",
        "opportunity_count": "商机数",
        "opportunity_amount": "商机额",
        "won_count": "赢单数",
        "won_amount": "赢单金额",
        "win_rate": "赢单率(%)",
        "conversion_rate": "转化率(%)",
        "avg_cycle_days": "平均成交周期(天)",
        "stage": "阶段",
        "stage_name": "阶段名称",
        "amount_ratio": "金额占比(%)",
        "owner_user_id": "负责人ID",
        "owner_name": "负责人",
    }.get(key, key)


def _scalar_rows(payload: dict) -> list[tuple[str, Any]]:
    rows: list[tuple[str, Any]] = []
    for key, value in payload.items():
        if key in DETAIL_KEYS or isinstance(value, (dict, list)):
            continue
        rows.append((_label(key), value))
    return rows


def _detail(payload: dict) -> tuple[str, list[dict]]:
    for key in DETAIL_KEYS:
        value = payload.get(key)
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return key, value
    for value in payload.values():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return "明细", value
    return "明细", []


def build_excel(report_code: str, payload: dict) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError as exc:  # pragma: no cover - 部署缺依赖时给出明确提示
        raise BusinessRuleError("Excel 导出组件未安装") from exc

    workbook = Workbook()
    summary = workbook.active
    summary.title = "汇总"
    title = f"{REPORT_TITLES.get(report_code, report_code)}"
    summary.append([title])
    summary["A1"].font = Font(size=14, bold=True)
    summary.append(["生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
    summary.append([])
    summary.append(["指标", "数值"])
    for cell in summary[4]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDEBF7")
    for label, value in _scalar_rows(payload):
        summary.append([_excel_cell(label), _excel_cell(value)])
    summary.column_dimensions["A"].width = 26
    summary.column_dimensions["B"].width = 24

    name, rows = _detail(payload)
    if rows:
        sheet = workbook.create_sheet(name[:31] or "明细")
        headers = list(rows[0].keys())
        sheet.append([_label(header) for header in headers])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="DDEBF7")
            cell.alignment = Alignment(horizontal="center")
        for row in rows:
            values = []
            for header in headers:
                value = row.get(header)
                if isinstance(value, (dict, list)):
                    value = str(value)
                values.append(_excel_cell(value))
            sheet.append(values)
        for index, header in enumerate(headers, start=1):
            width = max(len(str(_label(header))) * 2, 14)
            sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = min(width, 40)
        sheet.freeze_panes = "A2"

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def build_pdf(report_code: str, payload: dict) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover
        raise BusinessRuleError("PDF 导出组件未安装") from exc

    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        font_name = "STSong-Light"
    except Exception:  # noqa: BLE001 - 回退到默认字体
        font_name = "Helvetica"

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "EomsTitle", parent=styles["Title"], fontName=font_name, fontSize=18, leading=24
    )
    normal = ParagraphStyle("EomsNormal", parent=styles["Normal"], fontName=font_name, fontSize=10, leading=15)
    cell_style = ParagraphStyle("EomsCell", parent=normal, fontSize=8, leading=11)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=REPORT_TITLES.get(report_code, report_code),
    )
    story: list[Any] = [
        Paragraph(_pdf_text(REPORT_TITLES.get(report_code, report_code)), title_style),
        Spacer(1, 6),
    ]
    story.append(
        Paragraph(_pdf_text(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"), normal)
    )
    story.append(Spacer(1, 8))

    scalar = _scalar_rows(payload)
    if scalar:
        data = [[Paragraph("指标", cell_style), Paragraph("数值", cell_style)]]
        data += [
            [Paragraph(_pdf_text(label), cell_style), Paragraph(_pdf_text(value), cell_style)]
            for label, value in scalar
        ]
        table = Table(data, colWidths=[70 * mm, 70 * mm], repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDEBF7")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(table)
        story.append(Spacer(1, 10))

    _, rows = _detail(payload)
    if rows:
        story.append(PageBreak())
        if len(rows) > PDF_MAX_DETAIL_ROWS:
            story.append(
                Paragraph(
                    f"明细超过 {PDF_MAX_DETAIL_ROWS} 行，已截断，请使用 Excel 导出完整数据。",
                    normal,
                )
            )
            story.append(Spacer(1, 6))
        headers = list(rows[0].keys())[:12]
        data = [[Paragraph(_pdf_text(_label(header)), cell_style) for header in headers]]
        for row in rows[:PDF_MAX_DETAIL_ROWS]:
            data.append([Paragraph(_pdf_text(row.get(header, "")), cell_style) for header in headers])
        width = 270 * mm / max(len(headers), 1)
        table = Table(data, colWidths=[width] * len(headers), repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDEBF7")),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(table)

    doc.build(story)
    return buffer.getvalue()
