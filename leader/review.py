"""条款风险审阅。

只做五类"签了会吃亏"的检查，不做泛泛的合规评论 —— 泛泛的结论法务不会看。
每条风险必须附原文引用，否则无法核对，也就无法采纳。
"""

from __future__ import annotations

from typing import Literal

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from .llm import get_llm

MAX_RISKS = 3


class RiskItem(BaseModel):
    level: Literal["high", "medium", "low"] = Field(description="high=可能造成实际损失")
    title: str = Field(description="风险点名称，不超过 12 字")
    quote: str = Field(description="合同原文引用，必须逐字摘录，不超过 100 字")
    advice: str = Field(description="一句话修改建议，可直接落到修订意见里")


class RiskReport(BaseModel):
    risks: list[RiskItem] = Field(default_factory=list, description="最多 3 条，按严重程度排序")


SYSTEM = """你是企业法务，审阅合同中的不利条款。只看这五类：

1. 单方解除权：一方可随时解除而另一方没有对等权利；
2. 责任无限：未约定赔偿上限，或约定"承担一切损失"；
3. 付款与验收脱钩：付款节点不绑定交付物，或验收标准由对方单方认定；
4. 知识产权归属不清：成果归属、使用权范围未明确；
5. 保密与竞业：保密期限过长、范围过宽，或限制一方正常经营。

要求：
- 没有上述问题就返回空列表，不要为了凑数编造风险；
- quote 必须是合同原文，逐字摘录，不允许改写；
- advice 要具体可执行，不要写"建议完善相关条款"。"""

HUMAN = """合同名称：{title}
甲乙方：{party_a} / {party_b}

正文：
{text}"""


def review_risks(contract, text: str, llm=None) -> list[dict]:
    llm = llm or get_llm()
    text = text[:16_000]
    chain = ChatPromptTemplate.from_messages([("system", SYSTEM), ("human", HUMAN)]) | llm.with_structured_output(
        RiskReport
    )
    report: RiskReport = chain.invoke(
        {
            "title": contract.title,
            "party_a": contract.party_a or "未知",
            "party_b": contract.party_b or "未知",
            "text": text,
        }
    )
    risks = sorted(report.risks, key=lambda r: {"high": 0, "medium": 1, "low": 2}[r.level])[:MAX_RISKS]
    return [r.model_dump() for r in risks]
