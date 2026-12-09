"""从合同正文抽取结构化字段。

几条来自真实踩坑的约束：
1. 不确定就留空，不许猜 —— 空的字段会被 rules 标成"缺失"，比编一个错的数字安全得多；
2. 每个字段必须给原文依据，后面由 verify_evidence 反查，编不出来就露馅；
3. 合同正文超过 1.6 万字时截断（关键条款几乎都在前半部分），
   完整版应当改成分段抽取再合并，这是已知的取舍。
"""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate

from .llm import get_llm
from leader.models.models import Extracted
from .parse import ParsedDoc

MAX_CHARS = 16_000

SYSTEM = """你是合同信息抽取员，服务于企业法务的合同台账。

规则：
1. 只抽取合同文本中明确写出的信息，不确定的字段一律填 null，绝对不要推测。
2. amount_total 只填数字（元），不要带货币符号和千分位；
   amount_uppercase 逐字照抄合同里的中文大写金额，一个字都不要改。
3. 日期统一输出 YYYY-MM-DD；合同只写"自签订之日起生效"这类相对表述时，
   effective_date 填 null。
4. breach_clause 与 dispute_clause 摘录条款原文，不超过 120 字，没有就填 null。
5. evidence 里为每个抽到的字段给出一条原文依据（field_name + quote），
   quote 必须逐字摘录（可截取片段），不要改写、不要总结、不要用省略号拼接。"""

HUMAN = """合同文件名：{filename}

合同正文：
{text}"""


def extract_contract(doc: ParsedDoc, llm=None) -> Extracted:
    llm = llm or get_llm()
    text = doc.text
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]

    chain = ChatPromptTemplate.from_messages([("system", SYSTEM), ("human", HUMAN)]) | llm.with_structured_output(
        Extracted
    )
    result: Extracted = chain.invoke({"filename": doc.path.name, "text": text})
    if not result.title:
        result.title = doc.path.stem
    return result
