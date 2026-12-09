"""数据模型。

设计要点：抽取结果和校验结果分开。
模型只负责"从文本里读出了什么"，是否可信由 rules.py 用确定性逻辑判断，
这样出了问题能定位是"读错了"还是"条款本身有问题"。
"""
"""
如果模型定义比较多、互相引用，from __future__ import annotations 几乎是必备的。
1解决循环问题死锁
2解决前向引用问题，可以先引用后定义
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
"""
定义一组命名的不可变的常量集合
类似于全局变量，但提供了更好用的 repr()、分组、类型安全和一些其他特性。
它们最适用于当某个变量可选的值有限时。例如，从一周中选取一天
"""
from enum import Enum
"""
1自动数据校验：自动判断传入的类型，是否少传等，并且可以自定义规则
2自动类型转换:可以自动处理清洗数据
3完美的序列化与反序列化:
    反序列：能把杂乱的字典或json变成具有各种属性访问的python对象
    序列化：一行代码就能把对象变成干净的json字符串，方便存数据或发给前端
"""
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
    #提取结果的可信度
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
        """输出一个字典带有错误的代码和错误的等级，以及给人的提示的错误消息，以及具体字段"""
        return {
            "code": self.code,
            #由于level是个枚举类，直接传传入的level对象，需要使用value来获取枚举类的值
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
    """
    1 # 错误示范 issues: list[Issue] = [] 
      如果在类定义时写了 = []，那么这个空列表是在类定义时只创建一次的。所有实例化出来的对象都会共享同一个列表。
      当你给对象 A 的 issues 添加数据时，对象 B 的 issues 也会莫名其妙地多出相同的数据。
    2 field(default_factory=list) 告诉 dataclass，每次在创建新实例时，调用一下 list() 函数（即生成一个新的空列表）。
    这样每个对象都会拥有自己独立的列表
    """
    issues: list[Issue] = field(default_factory=list)
    risks: list[dict] = field(default_factory=list)
    unverified_fields: list[str] = field(default_factory=list)
    status: str = "pending"  # pending / accepted / rejected
    extracted_at: str | None = None

    @property#：将其变成一个属性，调用时不用加括号
    def party_pair(self) -> str:
        """拼接甲方和乙方"""
        return f"{self.party_a or '?'} / {self.party_b or '?'}"

    def days_to_expiry(self, today: date | None = None) -> int | None:
        """判断到期天数"""
        if not self.expire_date:
            return None
        return (self.expire_date - (today or date.today())).days

    def to_row(self) -> dict:
        # 将数据转换为字典形式，方便后面转换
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
            "自动续约": {True: "是", False: "否", None: "未识别"}[self.auto_renew],
            "付款方式": self.payment_terms or "",
            "问题数": len(self.issues),
            "高风险数": sum(1 for i in self.issues if i.level is Level.HIGH),
            "文件": self.path,
        }
