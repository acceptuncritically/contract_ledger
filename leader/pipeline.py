"""单份合同的处理流水线。

为什么值得用图而不是一个函数：

    parse ──> extract ──> validate ──┬──(关键字段读不出来，且未超过重试次数)──> extract
                                     └──(通过)──> review ──> finalize ──> END

"抽取质量不达标就带着失败原因重抽一次"这个回边，用 while 写当然也行，
但它一旦嵌进批量循环里就会变成三层嵌套加一堆标志位。画成图之后，
每个节点的职责和退出条件都是显式的，以后加一个"人工复核"节点只是加条边。
"""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import rules
from .extract import extract_contract
from leader.models.models import Contract, Extracted, Issue, Level
from .parse import ParsedDoc, parse
from .review import review_risks

MAX_ATTEMPTS = 2


class DocState(TypedDict, total=False):
    path: str
    filename: str
    text: str
    sha: str
    extracted: Extracted | None
    contract: Contract | None
    attempts: int
    need_retry: bool
    skip_review: bool
    error: str


def parse_node(state: DocState) -> dict:
    doc: ParsedDoc = parse(Path(state["path"]))
    return {"text": doc.text, "sha": doc.sha256, "filename": doc.path.name}


def extract_node(state: DocState) -> dict:
    doc = ParsedDoc(path=Path(state["path"]), text=state["text"], sha256=state["sha"])
    extracted = extract_contract(doc)
    return {"extracted": extracted, "attempts": state.get("attempts", 0) + 1}


def validate_node(state: DocState) -> dict:
    extracted = state.get("extracted")
    if extracted is None:
        return {"need_retry": False, "error": "抽取结果为空"}

    doc = ParsedDoc(path=Path(state["path"]), text=state["text"], sha256=state["sha"])
    contract = rules.build_contract(doc, extracted, state["sha"])

    # 只有"关键字段读不出来"才值得重抽。金额大小写不一致这类问题，
    # 重抽一百次也还是不一致 —— 那是合同本身的问题，应该交给人工。
    # 另外：合同通篇没出现"元"字，多半本来就不是金额合同（如保密协议），
    # 这种情况重抽也是白花钱。
    missing_amount = contract.amount_total is None and "元" in state["text"]
    missing_party = not contract.party_a or not contract.party_b
    can_retry = state.get("attempts", 1) < MAX_ATTEMPTS
    return {"contract": contract, "need_retry": (missing_amount or missing_party) and can_retry}


def review_node(state: DocState) -> dict:
    contract = state.get("contract")
    if contract is None or state.get("skip_review"):
        return {}
    try:
        contract.risks = review_risks(contract, state["text"])
    except Exception as exc:  # noqa: BLE001
        contract.issues.append(Issue("REVIEW_FAILED", Level.LOW, f"条款审阅未完成：{exc}"))
    return {"contract": contract}


def finalize_node(state: DocState) -> dict:
    contract = state.get("contract")
    if contract is None:
        return {}
    contract.extracted_at = datetime.now().isoformat(timespec="seconds")
    # 有任何问题或风险就停在待确认状态，不自动入库 —— 台账宁可多一步人工，
    # 也不能把读错的金额当成事实沉淀下去。
    contract.status = "pending" if (contract.issues or contract.risks) else "accepted"
    return {"contract": contract}


def after_validate(state: DocState) -> str:
    return "extract" if state.get("need_retry") else "review"


@lru_cache(maxsize=1)
def get_pipeline():
    graph = StateGraph(DocState)
    graph.add_node("parse", parse_node)
    graph.add_node("extract", extract_node)
    graph.add_node("validate", validate_node)
    graph.add_node("review", review_node)
    graph.add_node("finalize", finalize_node)

    graph.add_edge(START, "parse")
    graph.add_edge("parse", "extract")
    graph.add_edge("extract", "validate")
    graph.add_conditional_edges("validate", after_validate, {"extract": "extract", "review": "review"})
    graph.add_edge("review", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


def run_one(path: Path, skip_review: bool = False) -> Contract:
    result = get_pipeline().invoke(
        {"path": str(path), "skip_review": skip_review},
        {"recursion_limit": 12},
    )
    contract = result.get("contract")
    if contract is None:
        raise RuntimeError(result.get("error") or "抽取失败")
    return contract
