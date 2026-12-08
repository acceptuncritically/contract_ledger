"""把合同文件读成纯文本。

真实场景里最烦的不是解析，是格式差异：
- Word 里金额经常放在表格里，只读段落会漏
- PDF 提取出来会带页眉页脚和断行
- 老合同可能是 GBK 编码的 txt

这里把这些都处理掉，后面的抽取才有干净输入。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from .config import SUPPORTED_SUFFIXES


class ParseError(RuntimeError):
    pass


@dataclass
class ParsedDoc:
    path: Path
    text: str
    sha256: str
    pages: int = 0

    @property
    def char_count(self) -> int:
        return len(self.text)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_docx(path: Path) -> str:
    try:
        import docx  # python-docx
    except ImportError as exc:  # pragma: no cover
        raise ParseError("读取 .docx 需要 python-docx，请执行 pip install python-docx") from exc

    document = docx.Document(str(path))
    blocks: list[str] = [p.text.strip() for p in document.paragraphs if p.text.strip()]

    # 合同金额、付款节点常常在表格里，只读段落会漏掉关键信息
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))
    return "\n".join(blocks)


def _read_pdf(path: Path) -> tuple[str, int]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ParseError("读取 .pdf 需要 pypdf，请执行 pip install pypdf") from exc

    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        pages.append((page.extract_text() or "").strip())
    return "\n".join(pages), len(pages)


def _normalize(text: str, merge_lines: bool = False) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u3000]+", " ", text)
    if merge_lines:
        # 只对 PDF 做行合并：PDF 提取常在句中断行，导致"甲\n方"。
        # txt/docx 的换行是有意义的分段，合并会把"甲方：X公司"和
        # "地址：..."粘成一行，反而破坏字段边界。
        text = re.sub(r"(?<=[\u4e00-\u9fa5])\n(?=[\u4e00-\u9fa5])", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse(path: Path) -> ParsedDoc:
    if not path.exists():
        raise ParseError(f"文件不存在：{path}")
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ParseError(f"不支持的格式：{path.suffix}（支持 {' '.join(sorted(SUPPORTED_SUFFIXES))}）")

    pages = 0
    suffix = path.suffix.lower()
    if suffix == ".docx":
        text = _read_docx(path)
    elif suffix == ".pdf":
        text, pages = _read_pdf(path)
    else:
        text = _read_text_file(path)

    text = _normalize(text, merge_lines=(suffix == ".pdf"))
    if len(text) < 50:
        raise ParseError(f"{path.name} 提取到的正文过短（{len(text)} 字），可能是扫描件，需要先 OCR")

    return ParsedDoc(path=path, text=text, sha256=sha256_of(path), pages=pages)


def iter_files(folder: Path, recursive: bool = True) -> list[Path]:
    pattern = "**/*" if recursive else "*"
    files = [
        p.resolve()
        for p in folder.glob(pattern)
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
    ]
    # Word 的 ~$ 临时文件要跳过，否则会报解析失败
    return sorted(p for p in files if not p.name.startswith("~$"))
