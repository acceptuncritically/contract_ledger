"""运行配置。所有路径和模型参数集中在这里，避免散落在各处。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("LEDGER_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "ledger.db"
SAMPLE_DIR = ROOT / "samples"

SUPPORTED_SUFFIXES = {".docx", ".pdf", ".md", ".txt"}

# 到期预警窗口（天）。法务通常提前 30~60 天开始谈续约，这里取 60。
EXPIRY_WARN_DAYS = int(os.getenv("LEDGER_EXPIRY_WARN_DAYS", "60"))


def load_env(path: Path | None = None) -> None:
    """读取 .env。不覆盖已有环境变量，方便 CI 注入。"""
    env_file = path or ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


def setup_console() -> None:
    """Windows 控制台默认 GBK，遇到生僻字会崩。统一成 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass


load_env()
setup_console()
