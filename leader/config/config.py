"""运行配置。所有路径和模型参数集中在这里，避免散落在各处。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
#获取当前项目的根目录
ROOT = Path(__file__).resolve().parents[2]
#数据目录，默认为根目录下的data文件夹
DATA_DIR = Path(os.getenv("LEDGER_DATA_DIR", ROOT / "data"))
#数据库路径，默认为数据目录下的ledger.db文件
DB_PATH = DATA_DIR / "ledger.db"
#样本文件目录，默认为根目录下的samples文件夹
SAMPLE_DIR = ROOT / "samples"
#支持的格式
SUPPORTED_SUFFIXES = {".docx", ".pdf", ".md", ".txt"}

# 到期预警窗口（天）。法务通常提前 30~60 天开始谈续约，这里取 60。
EXPIRY_WARN_DAYS = int(os.getenv("LEDGER_EXPIRY_WARN_DAYS", "60"))


def load_env(path: Path | None = None) -> None:
    """读取 .env。不覆盖已有环境变量，方便 CI 注入。"""
    env_file = path or ROOT / ".env"
    if not env_file.exists():
        return
    #按行读取 .env 文件
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        #过滤
        if not line or line.startswith("#") or "=" not in line:
            continue
        # 把行按照=切分成键和值并限制切分一次
        key, value = line.split("=", 1)
        #去掉收尾的空格，以及可能存在的单引号或双引号
        value = value.strip().strip('"').strip("'")
        if value:
            #过滤掉无效空值，如果环境变量名不存在就设置为value，如果存在就不做
            os.environ.setdefault(key.strip(), value)


def setup_console() -> None:
    """Windows 控制台默认 GBK，遇到生僻字会崩。统一成 UTF-8。"""
    # 遍历标准输出和标准错误流
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass


load_env()
setup_console()
