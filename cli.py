"""命令行入口。

    python cli.py doctor
    python cli.py ingest samples --dry-run      # 只看解析结果，不调模型
    python cli.py ingest samples                # 正式抽取入库
    python cli.py list --expiring 90
    python cli.py accept --all
    python cli.py export
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

from leader.config.config import DATA_DIR, DB_PATH, EXPIRY_WARN_DAYS
from leader.export import export_markdown, export_xlsx
from leader.models.models import Contract, Level
from leader.parse import ParseError, iter_files, parse
from leader.store import Store


# ---------------------------------------------------------------- 输出工具
def _width(text: str) -> int:
    """中文字符占两列，按显示宽度算，表格才不会歪。"""
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def table(rows: list[list[str]], headers: list[str]) -> str:
    widths = [max(_width(h), *(_width(r[i]) for r in rows)) if rows else _width(h) for i, h in enumerate(headers)]
    line = "  ".join(_pad(h, w) for h, w in zip(headers, widths))
    out = [line, "  ".join("-" * w for w in widths)]
    for row in rows:
        out.append("  ".join(_pad(c, w) for c, w in zip(row, widths)))
    return "\n".join(out)


def money(value: float | None) -> str:
    return f"{value:,.2f}" if value is not None else "—"


def level_mark(contract: Contract) -> str:
    levels = [i.level for i in contract.issues]
    if Level.HIGH in levels:
        return "高"
    if Level.MEDIUM in levels:
        return "中"
    if levels:
        return "低"
    return ""


# ---------------------------------------------------------------- 命令
def cmd_doctor(args: argparse.Namespace) -> int:
    print(f"Python      {sys.version.split()[0]}")
    ok = True
    for module, hint in [
        ("langchain", "pip install langchain langchain-openai"),
        ("langgraph", "pip install langgraph"),
        ("langchain_deepseek", "pip install langchain-deepseek"),
        ("docx", "pip install python-docx"),
        ("pypdf", "pip install pypdf"),
        ("openpyxl", "pip install openpyxl"),
    ]:
        try:
            __import__(module)
            print(f"{_pad(module, 20)}已安装")
        except ImportError:
            ok = False
            print(f"{_pad(module, 20)}缺失  -> {hint}")

    try:
        from leader.llm import ConfigError, get_llm
    except ImportError as exc:
        print(f"模型配置    无法检查：{exc}")
        print(f"数据库      {DB_PATH}")
        return 1

    try:
        get_llm()
        print("模型配置    可用")
    except ConfigError as exc:
        ok = False
        print(f"模型配置    不可用：{exc}")
    except Exception as exc:  # noqa: BLE001  模型初始化可能抛各种校验错误，doctor 不该崩
        ok = False
        print(f"模型配置    不可用：{type(exc).__name__}: {exc}")

    print(f"数据库      {DB_PATH}{'' if DB_PATH.exists() else '（尚未创建）'}")
    return 0 if ok else 1


def cmd_ingest(args: argparse.Namespace) -> int:
    folder = Path(args.folder).expanduser()
    if not folder.exists():
        print(f"目录不存在：{folder}")
        return 2

    files = iter_files(folder)
    if not files:
        print(f"{folder} 下没有找到可处理的文件（支持 .docx/.pdf/.md/.txt）")
        return 1

    if args.dry_run:
        print(f"解析预演：{len(files)} 个文件\n")
        for path in files:
            try:
                doc = parse(path)
                head = doc.text[:60].replace("\n", " ")
                print(f"  {path.name:<40} {doc.char_count:>6} 字  {head}…")
            except ParseError as exc:
                print(f"  {path.name:<40} 失败：{exc}")
        print("\n预演结束，未调用模型、未写库。")
        return 0

    store = Store()
    known = store.known_hashes()
    todo = []
    for path in files:
        if not args.force and known.get(str(path)) and known[str(path)] == _sha(path):
            continue
        todo.append(path)

    skipped = len(files) - len(todo)
    if not todo:
        print(f"全部 {len(files)} 个文件已是最新，无需处理。加 --force 可强制重跑。")
        return 0

    print(f"待处理 {len(todo)} 个，跳过未变更 {skipped} 个，并发 {args.workers}\n")

    from leader.llm import ConfigError
    from leader.pipeline import run_one

    started = time.time()
    ok_count = 0
    failures: list[tuple[str, str]] = []

    def work(path: Path) -> Contract:
        return run_one(path, skip_review=not args.review)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(work, p): p for p in todo}
        for future in as_completed(futures):
            path = futures[future]
            try:
                contract = future.result()
                store.upsert(contract)
                ok_count += 1
                flag = f"  [{level_mark(contract)}]" if level_mark(contract) else ""
                print(f"  ✓ {path.name:<38} {money(contract.amount_total):>14}{flag}")
            except ConfigError as exc:
                print(f"\n{exc}")
                return 3
            except Exception as exc:  # noqa: BLE001
                failures.append((path.name, str(exc)))
                print(f"  ✗ {path.name:<38} {exc}")

    removed = store.remove_missing({str(p) for p in files})
    elapsed = time.time() - started

    print(f"\n完成：成功 {ok_count}，失败 {len(failures)}，耗时 {elapsed:.1f}s")
    if removed:
        print(f"清理已删除文件的记录 {removed} 条")
    if failures:
        print("\n失败明细：")
        for name, reason in failures:
            print(f"  {name}: {reason}")
    print(f"\n台账位置：{DB_PATH}")
    print("下一步：python cli.py list   或   python cli.py export")
    return 0 if not failures else 1


def _sha(path: Path) -> str:
    from leader.parse import sha256_of

    return sha256_of(path)


def cmd_list(args: argparse.Namespace) -> int:
    store = Store()
    contracts = store.expiring(args.expiring) if args.expiring else store.all(args.status)
    if not contracts:
        # 区分"库是空的"和"筛选条件没命中"，否则会让人误以为台账丢了
        if args.expiring:
            print(f"未来 {args.expiring} 天内没有到期的合同。")
        elif args.status:
            print(f"没有状态为 {args.status} 的合同。")
        else:
            print("台账为空。先执行 python cli.py ingest samples")
        return 0

    rows = []
    for c in contracts:
        days = c.days_to_expiry()
        rows.append(
            [
                c.title[:22],
                f"{c.party_a or '—'} / {c.party_b or '—'}",
                money(c.amount_total),
                c.expire_date.isoformat() if c.expire_date else "—",
                str(days) if days is not None else "—",
                level_mark(c) or "-",
                c.status,
            ]
        )
    headers = ["合同", "甲乙方", "金额(元)", "到期日", "剩余", "风险", "状态"]
    print(table(rows, headers))
    total = sum(c.amount_total or 0 for c in contracts)
    print(f"\n共 {len(contracts)} 份，合计 {total:,.2f} 元")
    return 0


def cmd_accept(args: argparse.Namespace) -> int:
    store = Store()
    pending = store.all("pending")
    if not pending:
        print("没有待确认的合同。")
        return 0

    if args.all:
        for c in pending:
            store.set_status(c.path, "accepted")
        print(f"已确认 {len(pending)} 份合同入库。")
        return 0

    for c in pending:
        print(f"\n{c.title}  ({c.party_pair})")
        if c.amount_total is not None:
            print(f"  金额：{money(c.amount_total)} 元")
        if c.expire_date:
            print(f"  到期：{c.expire_date}（剩余 {c.days_to_expiry()} 天）")
        for issue in c.issues:
            print(f"  [{issue.level.value}] {issue.message}")
        for risk in c.risks:
            print(f"  [{risk.get('level')}] {risk.get('title')}：{risk.get('advice')}")
        answer = input("  确认无误？[y]入库 / [n]标记存疑 / [s]跳过 / [q]退出 > ").strip().lower()
        if answer == "q":
            break
        if answer == "y":
            store.set_status(c.path, "accepted")
        elif answer == "n":
            store.set_status(c.path, "rejected")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = Store()
    contracts = store.all()
    if not contracts:
        print("台账为空，没有可导出的内容。")
        return 1

    stamp = date.today().strftime("%Y%m%d")
    xlsx = Path(args.xlsx) if args.xlsx else DATA_DIR / f"合同台账_{stamp}.xlsx"
    md = Path(args.md) if args.md else DATA_DIR / f"检查报告_{stamp}.md"

    export_xlsx(contracts, xlsx)
    export_markdown(contracts, md)
    print(f"Excel   {xlsx}")
    print(f"报告    {md}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="contract-ledger", description="合同台账与条款检查")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="检查依赖与配置")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("ingest", help="扫描目录，抽取并写入台账")
    p.add_argument("folder", help="合同所在目录")
    p.add_argument("--dry-run", action="store_true", help="只解析不调模型，用于验证格式支持")
    p.add_argument("--force", action="store_true", help="忽略文件哈希，强制重跑")
    p.add_argument("--workers", type=int, default=4, help="并发数，默认 4")
    p.add_argument("--review", dest="review", action="store_true", default=True, help="启用条款风险审阅（默认开）")
    p.add_argument("--no-review", dest="review", action="store_false", help="跳过条款风险审阅")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("list", help="查看台账")
    p.add_argument("--expiring", type=int, metavar="DAYS", help=f"只看 N 天内到期（默认窗口 {EXPIRY_WARN_DAYS} 天）")
    p.add_argument("--status", choices=["pending", "accepted", "rejected"], help="按状态筛选")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("accept", help="确认待复核的合同")
    p.add_argument("--all", action="store_true", help="全部确认")
    p.set_defaults(func=cmd_accept)

    p = sub.add_parser("export", help="导出台账 Excel 与检查报告")
    p.add_argument("--xlsx", help="Excel 输出路径")
    p.add_argument("--md", help="Markdown 报告输出路径")
    p.set_defaults(func=cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\n已中断。")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
