"""模型接入。DeepSeek / 通义 / 本地 vLLM。"""

from __future__ import annotations

import os

from langchain_deepseek import ChatDeepSeek
from langchain_core.language_models import BaseChatModel

DEFAULT_MODEL = "deepseek-flash"


class ConfigError(RuntimeError):
    pass


def get_llm(temperature: float = 0.0) -> BaseChatModel:
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise ConfigError("未配置 DEEPSEEK_API_KEY，请复制 .env.example 为 .env 并填写")

    kwargs = {
        "model": os.getenv("DEEPSEEK_MODEL", DEFAULT_MODEL),
        "api_key": api_key,
        "temperature": temperature,
    }
    # 网关地址留空时交给 SDK 用默认地址，传空串反而会覆盖成非法 URL
    base_url = os.getenv("DEEPSEEK_BASE_URL", "").strip()
    if base_url:
        kwargs["base_url"] = base_url

    return ChatDeepSeek(**kwargs)
