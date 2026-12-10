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

from leader.config.config import SUPPORTED_SUFFIXES

# 自定义异常：精准捕获，语义清晰，方便排查
class ParseError(RuntimeError):
    pass


@dataclass
class ParsedDoc:
    path: Path
    text: str
    """sha-256是一种密码学哈希函数，无论文件内容有多长，计算后都会是一串固定64位16进制的字符串"""
    sha256: str
    pages: int = 0

    @property
    def char_count(self) -> int:
        return len(self.text)


def sha256_of(path: Path) -> str:
    """计算文件的 sha-256 值"""
    # 选择一个哈希算法，这里使用 sha256
    digest = hashlib.sha256()
    """不同于 with open(path,"rb") as f:
    path是一个Path对象，里有内置的open方法，可以读取文件内容
    """
    # 这种写法要求 path 必须是一个 Path 对象
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            # update方法允许多次调用，每次都更新哈希值
            digest.update(block)
    # 返回最终的哈希值，以16进制字符串表示
    return digest.hexdigest()


def _read_text_file(path: Path) -> str:
    """读取文本文件，并将其内容解码为字符串返回"""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    #如果文件中存在出这三种外的编码，不会直接报错，而是utf-8 replace未知编码
    #作用：如果没有最后的return 错误时会返回None导致后续处理出错
    return raw.decode("utf-8", errors="replace")


def _read_docx(path: Path) -> str:
    try:
        import docx  # python-docx
    except ImportError as exc:  # pragma: no cover
        raise ParseError("读取 .docx 需要 python-docx，请执行 pip install python-docx") from exc
    #python_docx库希望获得一个str对象
    document = docx.Document(str(path))
    # 优化版：只计算一次 strip()，性能更好
    blocks: list[str] = [text for p in document.paragraphs if (text := p.text.strip())]
    # 合同金额、付款节点常常在表格里，只读段落会漏掉关键信息，获取文档中的表格
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                # 拼接成markdown的样式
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
        # extract_text 提取当前页面的文本内容。如果页面是纯图片或无法提取文本，该函数会返回None。
        # 如果无法提取返回空字符串
        pages.append((page.extract_text() or "").strip())
    return "\n".join(pages), len(pages)


def _normalize(text: str, merge_lines: bool = False) -> str:
    # 将回车和换行以及仅回车都换为换行
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # 用正则把Tab和全角空格（中文排版常用）都替换成了普通空格
    text = re.sub(r"[ \t\u3000]+", " ", text)
    if merge_lines:
        # 只对 PDF 做行合并：PDF 提取常在句中断行，导致"甲\n方"。
        # txt/docx 的换行是有意义的分段
        # (? <=...)是后向断言（Lookbehind），表示换行符的前面必须是中文字符。
        # (?=...)是前向断言（Lookahead），表示换行符的后面也必须是中文字符
        text = re.sub(r"(?<=[\u4e00-\u9fa5])\n(?=[\u4e00-\u9fa5])", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse(path: Path) -> ParsedDoc:
    if not path.exists():
        raise ParseError(f"文件不存在：{path}")
    # suffix：获取文件最后的后缀（.txt等），如果没有则返回""
    #要获得多重后缀要使用 suffixes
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
    #在这里进行判断，将判断与函数分离，解耦
    text = _normalize(text, merge_lines=(suffix == ".pdf"))
    if len(text) < 50:
        raise ParseError(f"{path.name} 提取到的正文过短（{len(text)} 字），可能是扫描件，需要先 OCR")

    return ParsedDoc(path=path, text=text, sha256=sha256_of(path), pages=pages)


def iter_files(folder: Path, recursive: bool = True) -> list[Path]:
    # 决定是否递归搜索
    pattern = "**/*" if recursive else "*"
    files = [
        p.resolve()#获取文件的绝对路径
        for p in folder.glob(pattern)#遍历文件夹中的所有文件和子文件夹
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES#过滤出文件并判断后缀
    ]
    # Word 的 ~$ 临时文件要跳过，否则会报解析失败
    return sorted(p for p in files if not p.name.startswith("~$"))
