"""确定性校验。

这一层不调用任何模型，全部是可复现的规则。为什么重要：
模型读错一个数字，你很难发现；但"大写金额和小写金额对不上"这种问题，
用规则一查就出来，而且永远不会误报成别的样子。

顺带一个副产品：verify_evidence 会检查模型给出的原文依据是否真的出现在
合同里，出现不了就说明这个字段大概率是编的 —— 这是最便宜的反幻觉手段。
"""

from __future__ import annotations

import re
from datetime import date

from leader.config.config import EXPIRY_WARN_DAYS
from leader.models.models import Contract, Extracted, Issue, Level

_DIGITS = {
    "零": 0, "〇": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4, "伍": 5,
    "陆": 6, "柒": 7, "捌": 8, "玖": 9,
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}
_UNITS = {"拾": 10, "十": 10, "佰": 100, "百": 100, "仟": 1000, "千": 1000}


def _parse_integer(part: str) -> int:
    total = 0
    section = 0
    number = 0
    for ch in part:
        if ch in _DIGITS:
            number = _DIGITS[ch]
        elif ch in _UNITS:
            section += (number or 1) * _UNITS[ch]
            number = 0
        elif ch == "万":
            section = (section + number) * 10_000
            total += section
            section, number = 0, 0
        elif ch == "亿":
            total = (total + section + number) * 100_000_000
            section, number = 0, 0
    return total + section + number


def parse_uppercase_amount(text: str | None) -> float | None:
    """把'贰拾叁万肆仟伍佰元整'解析成 234500.0。解析不了返回 None。"""
    if not text:
        return None
    s = text.strip()
    s = re.sub(r"^(人民币|RMB|rmb)", "", s).strip()
    s = s.replace(",", "").replace("，", "").replace("￥", "").replace("¥", "")

    jiao = fen = 0.0
    if "元" in s:
        int_part, rest = s.split("元", 1)
        rest = rest.replace("整", "")
        mj = re.search(r"([零壹贰叁肆伍陆柒捌玖一二三四五六七八九])角", rest)
        mf = re.search(r"([零壹贰叁肆伍陆柒捌玖一二三四五六七八九])分", rest)
        jiao = _DIGITS[mj.group(1)] / 10 if mj else 0.0
        fen = _DIGITS[mf.group(1)] / 100 if mf else 0.0
    else:
        int_part = s

    int_part = int_part.strip()
    if not int_part:
        return round(jiao + fen, 2) or None

    if re.fullmatch(r"\d+(?:\.\d+)?", int_part):
        return float(int_part) + jiao + fen

    value = _parse_integer(int_part)
    if value == 0 and not jiao and not fen:
        return None
    return round(value + jiao + fen, 2)


def parse_date(text: str | None) -> date | None:
    if not text:
        return None
    s = text.strip()
    patterns = [
        (r"(\d{4})-(\d{1,2})-(\d{1,2})", (1, 2, 3)),
        (r"(\d{4})年(\d{1,2})月(\d{1,2})日", (1, 2, 3)),
        (r"(\d{4})/(\d{1,2})/(\d{1,2})", (1, 2, 3)),
        (r"(\d{4})\.(\d{1,2})\.(\d{1,2})", (1, 2, 3)),
    ]
    for pattern, groups in patterns:
        m = re.search(pattern, s)
        if m:
            try:
                y, mo, d = (int(m.group(i)) for i in groups)
                return date(y, mo, d)
            except ValueError:
                return None
    return None


_PUNCT = re.compile(r"[\s，。；：、（）()“”‘’\"'·\-—_,.;:!?！？]")


def _norm(text: str) -> str:
    return _PUNCT.sub("", text)


def verify_evidence(evidence: dict[str, str], source: str) -> list[str]:
    """返回"依据在原文里找不到"的字段名。

    PDF 提取会断行、OCR 会错字，所以不要求逐字匹配：只要依据里有
    一段 10 字的窗口能在原文中找到，就算它确实出自合同。
    """
    src = _norm(source)
    suspicious: list[str] = []
    for key, quote in (evidence or {}).items():
        q = _norm(quote or "")
        if len(q) < 6:
            continue
        if q in src:
            continue
        if len(q) > 12 and any(q[i : i + 10] in src for i in range(0, len(q) - 10, 5)):
            continue
        suspicious.append(key)
    return suspicious


def check(contract: Contract, today: date | None = None) -> list[Issue]:
    today = today or date.today()
    issues: list[Issue] = []

    # --- 金额 ---
    if contract.amount_total is None:
        issues.append(Issue("AMOUNT_MISSING", Level.HIGH, "未识别到合同总金额，请人工确认", "amount_total"))
    elif contract.amount_uppercase:
        upper = parse_uppercase_amount(contract.amount_uppercase)
        if upper is not None and abs(upper - contract.amount_total) > 0.01:
            issues.append(
                Issue(
                    "AMOUNT_MISMATCH",
                    Level.HIGH,
                    f"大写金额（{upper:,.2f}）与小写金额（{contract.amount_total:,.2f}）不一致，"
                    f"差额 {abs(upper - contract.amount_total):,.2f} 元",
                    "amount_total",
                )
            )

    # --- 主体 ---
    if not contract.party_a or not contract.party_b:
        issues.append(Issue("PARTY_MISSING", Level.HIGH, "甲方或乙方名称缺失，无法确认签约主体", "party_a"))
    if not contract.contract_no:
        issues.append(Issue("NO_CONTRACT_NO", Level.LOW, "未标注合同编号，归档后不易检索", "contract_no"))

    # --- 日期逻辑 ---
    if contract.effective_date and contract.sign_date and contract.effective_date < contract.sign_date:
        issues.append(
            Issue("DATE_ORDER", Level.MEDIUM, "生效日期早于签订日期，请确认是否为追溯生效", "effective_date")
        )
    if contract.expire_date and contract.effective_date and contract.expire_date <= contract.effective_date:
        issues.append(
            Issue("DATE_INVALID", Level.HIGH, "到期日期不晚于生效日期，合同期限异常", "expire_date")
        )
    if contract.expire_date is None:
        issues.append(Issue("NO_EXPIRE_DATE", Level.MEDIUM, "未约定到期日期，属于无固定期限合同", "expire_date"))

    # --- 到期预警 ---
    days = contract.days_to_expiry(today)
    if days is not None:
        if days < 0:
            issues.append(Issue("EXPIRED", Level.HIGH, f"合同已于 {contract.expire_date} 到期，逾期 {-days} 天", "expire_date"))
        elif days <= 30:
            issues.append(Issue("EXPIRING_SOON", Level.HIGH, f"距到期仅 {days} 天，需立即启动续约或终止流程", "expire_date"))
        elif days <= EXPIRY_WARN_DAYS:
            issues.append(Issue("EXPIRING", Level.MEDIUM, f"距到期 {days} 天，建议纳入续约计划", "expire_date"))

    # --- 条款完整性 ---
    if not contract.breach_clause:
        issues.append(Issue("NO_BREACH", Level.MEDIUM, "未找到违约责任条款，发生纠纷时缺乏索赔依据", "breach_clause"))
    if not contract.dispute_clause:
        issues.append(Issue("NO_DISPUTE", Level.MEDIUM, "未找到争议解决条款，管辖法院不明确", "dispute_clause"))

    # --- 自动续约 ---
    if contract.auto_renew:
        issues.append(
            Issue("AUTO_RENEW", Level.MEDIUM, "含自动续约条款，到期未书面通知将自动延期，需提前设置提醒", "auto_renew")
        )

    return issues


def build_contract(parsed, extracted: Extracted, sha: str) -> Contract:
    contract = Contract(
        path=str(parsed.path),
        sha256=sha,
        title=extracted.title or parsed.path.stem,
        contract_no=extracted.contract_no,
        party_a=extracted.party_a,
        party_b=extracted.party_b,
        amount_total=extracted.amount_total,
        amount_uppercase=extracted.amount_uppercase,
        sign_date=parse_date(extracted.sign_date),
        effective_date=parse_date(extracted.effective_date),
        expire_date=parse_date(extracted.expire_date),
        payment_terms=extracted.payment_terms,
        auto_renew=extracted.auto_renew,
        breach_clause=extracted.breach_clause,
        dispute_clause=extracted.dispute_clause,
    )
    evidence = {item.field_name: item.quote for item in extracted.evidence}
    contract.unverified_fields = verify_evidence(evidence, parsed.text)
    if contract.unverified_fields:
        contract.issues.append(
            Issue(
                "UNVERIFIED",
                Level.MEDIUM,
                "以下字段的原文依据在合同中找不到，可能抽取有误：" + "、".join(contract.unverified_fields),
                None,
            )
        )
    contract.issues.extend(check(contract))
    return contract
