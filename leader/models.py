"""数据模型。

设计要点：抽取结果和校验结果分开。
模型只负责"从文本里读出了什么"，是否可信由 rules.py 用确定性逻辑判断，
这样出了问题能定位是"读错了"还是"条款本身有问题"。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum

from pydantic import BaseModel, Field


class Level(str, Enum):
    HIGH = "high"      # 必须处理，否则可能造成损失
    MEDIUM = "medium"  # 需要确认
    LOW = "low"        # 提示


class EvidenceItem(BaseModel):
    """字段的原文依据。用列表而不是 dict，是因为多数模型的
    structured output 对 additionalProperties 支持不一致。"""

    field_name: str = Field(description="字段名，如 amount_total")
    quote: str = Field(description="合同中的原句，逐字摘录")


class Extracted(BaseModel):
    """LLM 的结构化抽取结果。字段全部允许为空 —— 合同千奇百怪，缺项是常态。"""

    title: str = Field(description="合同名称，如'软件开发合同'")
    contract_no: str | None = Field(default=None, description="合同编号，没有则 null")
    party_a: str | None = Field(default=None, description="甲方全称")
    party_b: str | None = Field(default=None, description="乙方全称")
    amount_total: float | None = Field(default=None, description="合同总金额，单位元，只要数字")
    amount_uppercase: str | None = Field(default=None, description="金额的中文大写原文，如'贰拾叁万肆仟伍佰元整'")
    sign_date: str | None = Field(default=None, description="签订日期，YYYY-MM-DD")
    effective_date: str | None = Field(default=None, description="生效日期，YYYY-MM-DD")
    expire_date: str | None = Field(default=None, description="到期/终止日期，YYYY-MM-DD")
    payment_terms: str | None = Field(default=None, description="付款方式，一句话概括")
    auto_renew: bool | None = Field(default=None, description="是否约定自动续约")
    breach_clause: str | None = Field(default=None, description="违约责任条款原文，没有则 null")
    dispute_clause: str | None = Field(default=None, description="争议解决条款原文，没有则 null")
    evidence: list[EvidenceItem] = Field(
        default_factory=list,
        description="每个字段的原文依据，一项对应一个字段",
    )


@dataclass
class Issue:
    """一条待处理问题。code 用于统计，message 给人看。"""

    code: str
    level: Level
    message: str
    field_name: str | None = None

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "level": self.level.value,
            "message": self.message,
            "field": self.field_name,
        }


@dataclass
class Contract:
    """落库的合同。"""

    path: str
    sha256: str
    title: str
    contract_no: str | None = None
    party_a: str | None = None
    party_b: str | None = None
    amount_total: float | None = None
    amount_uppercase: str | None = None
    sign_date: date | None = None
    effective_date: date | None = None
    expire_date: date | None = None
    payment_terms: str | None = None
    auto_renew: bool | None = None
    breach_clause: str | None = None
    dispute_clause: str | None = None
    issues: list[Issue] = field(default_factory=list)
    risks: list[dict] = field(default_factory=list)
    unverified_fields: list[str] = field(default_factory=list)
    status: str = "pending"  # pending / accepted / rejected
    extracted_at: str | None = None

    @property
    def party_pair(self) -> str:
        return f"{self.party_a or '?'} / {self.party_b or '?'}"

    def days_to_expiry(self, today: date | None = None) -> int | None:
        if not self.expire_date:
            return None
        return (self.expire_date - (today or date.today())).days

    def to_row(self) -> dict:
        return {
            "合同名称": self.title,
            "合同编号": self.contract_no or "",
            "甲方": self.party_a or "",
            "乙方": self.party_b or "",
            "金额(元)": self.amount_total,
            "签订日期": self.sign_date.isoformat() if self.sign_date else "",
            "生效日期": self.effective_date.isoformat() if self.effective_date else "",
            "到期日期": self.expire_date.isoformat() if self.expire_date else "",
            "剩余天数": self.days_to_expiry(),
            "自动续约": "是" if self.auto_renew else "否",
            "付款方式": self.payment_terms or "",
            "问题数": len(self.issues),
            "高风险数": sum(1 for i in self.issues if i.level is Level.HIGH),
            "文件": self.path,
        }
