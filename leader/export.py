"""导出：一份给人看的 Excel，一份能贴进邮件的 Markdown 报告。

台账要能直接交给财务筛选，所以 Excel 里冻结首行、列宽自适应、
到期和高风险用底色标出来 —— 这些细节决定了同事会不会真的用它。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from leader.models.models import Contract, Level

HEADERS = [
    "合同名称", "合同编号", "甲方", "乙方", "金额(元)", "签订日期",
    "生效日期", "到期日期", "剩余天数", "自动续约", "付款方式",
    "问题数", "高风险数", "文件",
]
WIDTHS = [30, 18, 26, 26, 14, 12, 12, 12, 10, 10, 30, 8, 10, 40]


def export_xlsx(contracts: list[Contract], path: Path) -> Path:
    # 将合同转为 Excel 文件
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("导出 Excel 需要 openpyxl，请执行 pip install openpyxl") from exc
    #创建一个新的Excel工作簿
    wb = Workbook()
    # 获取活动工作表并设置标题
    ws = wb.active
    ws.title = "合同台账"
    #定义样式
    head_fill = PatternFill("solid", fgColor="1F3864")
    #白色加粗字体
    head_font = Font(color="FFFFFF", bold=True, size=10)
    # 用于后续数据行的状态高亮
    # 橙色背景
    warn_fill = PatternFill("solid", fgColor="FCE4E4")
    # 浅黄色背景
    soon_fill = PatternFill("solid", fgColor="FFF2CC")
    #写入表头
    ws.append(HEADERS)
    # 遍历表头，设置列宽和单元格样式
    for idx, width in enumerate(WIDTHS, start=1):
        # 设置列宽
        ws.column_dimensions[get_column_letter(idx)].width = width
        # 获取第一行的每一个单元格
        cell = ws.cell(row=1, column=idx)
        # 应用样式
        cell.fill = head_fill
        cell.font = head_font
        #垂直剧中和水平居中
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for contract in contracts:
        row = contract.to_row()
        ws.append([row[h] for h in HEADERS])
        r = ws.max_row
        days = row["剩余天数"]
        high = row["高风险数"]
        # 1. 设置整行数据垂直居中
        for col in range(1, len(HEADERS) + 1):
            ws.cell(row=r, column=col).alignment = Alignment(vertical="center", wrap_text=(col in (1, 11)))
        # 2. 金额格式化
        if isinstance(row["金额(元)"], (int, float)):
            ws.cell(row=r, column=5).number_format = "#,##0.00"
        # 3. 高风险数高亮 (第13列)
        if high:
            ws.cell(row=r, column=13).fill = warn_fill
        # 4. 剩余天数条件高亮
        if isinstance(days, int):
            ws.cell(row=r, column=9).fill = warn_fill if days <= 30 else (soon_fill if days <= 60 else PatternFill())
    # 冻结首行
    ws.freeze_panes = "A2"
    # 设置自动筛选(范围从A1到最后一行最后一列)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{ws.max_row}"

    # ---- 问题清单 ----
    ws2 = wb.create_sheet("问题清单")
    ws2.append(["文件", "合同名称", "级别", "问题码", "问题描述", "涉及字段"])
    #设置问题清单的列宽
    for col, width in enumerate([36, 28, 8, 18, 70, 16], start=1):
        ws2.column_dimensions[get_column_letter(col)].width = width
    for contract in contracts:
        for issue in contract.issues:
            ws2.append([
                Path(contract.path).name,#仅提取文件名，不带路径
                contract.title,
                #将枚举值映射为中文
                {"high": "高", "medium": "中", "low": "低"}[issue.level.value],
                issue.code,
                issue.message,
                issue.field_name or "",
            ])
            #如果问题级别是HIGH ，则将第三列的背景色设为浅红色
            if issue.level is Level.HIGH:
                ws2.cell(row=ws2.max_row, column=3).fill = warn_fill
    #冻结首行，并设置自动筛选
    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = f"A1:F{ws2.max_row}"

    # ---- 风险条款 ----
    #创建第三个工作表
    ws3 = wb.create_sheet("风险条款")
    ws3.append(["文件", "风险点", "级别", "原文引用", "修改建议"])
    #设置第三个工作表列宽
    for col, width in enumerate([36, 18, 8, 60, 50], start=1):
        ws3.column_dimensions[get_column_letter(col)].width = width
    # 遍历合同的风险项
    for contract in contracts:
        for risk in contract.risks:
            ws3.append([
                Path(contract.path).name,
                risk.get("title", ""),
                {"high": "高", "medium": "中", "low": "低"}.get(risk.get("level", ""), ""),
                risk.get("quote", ""),
                risk.get("advice", ""),
            ])
    ws3.freeze_panes = "A2"

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def export_markdown(contracts: list[Contract], path: Path, today: date | None = None) -> Path:
    today = today or date.today()
    total = len(contracts)
    total_amount = sum(c.amount_total or 0 for c in contracts)
    high_issue_contracts = [c for c in contracts if any(i.level is Level.HIGH for i in c.issues)]
    expiring = sorted(
        [c for c in contracts if c.days_to_expiry(today) is not None and 0 <= c.days_to_expiry(today) <= 60],
        key=lambda c: c.days_to_expiry(today),
    )
    expired = [c for c in contracts if (c.days_to_expiry(today) or 1) < 0]

    lines = [
        "# 合同台账检查报告",
        "",
        f"生成时间：{today.isoformat()}　|　合同总数：{total}　|　合同总额：{total_amount:,.2f} 元",
        "",
        "## 一、需要优先处理的合同",
        "",
    ]

    urgent = [c for c in contracts if any(i.level is Level.HIGH for i in c.issues)]
    if not urgent:
        lines.append("本期无高风险事项。")
    else:
        lines.append("| 合同 | 甲乙方 | 到期日 | 问题 |")
        lines.append("| --- | --- | --- | --- |")
        for c in urgent:
            highs = [i.message for i in c.issues if i.level is Level.HIGH]
            lines.append(
                f"| {c.title} | {c.party_pair} | {c.expire_date or '—'} | {'；'.join(highs)} |"
            )

    lines += ["", "## 二、到期提醒（60 天内）", ""]
    if not expiring:
        lines.append("近 60 天无到期合同。")
    else:
        for c in expiring:
            lines.append(f"- **{c.title}**（{c.party_pair}）将于 {c.expire_date} 到期，剩余 {c.days_to_expiry(today)} 天")
    if expired:
        lines.append("")
        for c in expired:
            lines.append(f"- 已到期：**{c.title}**（{c.party_pair}），到期日 {c.expire_date}")

    lines += ["", "## 三、条款风险", ""]
    has_risk = False
    for c in contracts:
        for risk in c.risks:
            has_risk = True
            lines.append(f"**{c.title}｜{risk.get('title')}**（{risk.get('level')}）")
            lines.append(f"> {risk.get('quote')}")
            lines.append("")
            lines.append(f"建议：{risk.get('advice')}")
            lines.append("")
    if not has_risk:
        lines.append("未发现需提示的条款风险。")

    lines += ["", "## 四、台账明细", "", "| 合同 | 甲方 | 乙方 | 金额(元) | 到期日 | 剩余天数 | 问题数 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for c in contracts:
        amount = f"{c.amount_total:,.2f}" if c.amount_total is not None else "—"
        lines.append(
            f"| {c.title} | {c.party_a or '—'} | {c.party_b or '—'} | {amount} | "
            f"{c.expire_date or '—'} | {c.days_to_expiry(today) if c.expire_date else '—'} | {len(c.issues)} |"
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
