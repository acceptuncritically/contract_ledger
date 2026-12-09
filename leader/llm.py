"""模型接入。只支持 OpenAI 兼容协议，覆盖 OpenAI / DeepSeek / 通义 / 本地 vLLM。"""

from __future__ import annotations

import os

from langchain_deepseek import ChatDeepSeek
from langchain_core.language_models import BaseChatModel

DEFAULT_MODEL = "deepseek-flash"


class ConfigError(RuntimeError):
    pass


def get_llm(temperature: float = 0.0) -> BaseChatModel:
    model =DEFAULT_MODEL


    kwargs = {
        "api_key": os.getenv("DEEPSEEK_API_KEY", ""),
        "base_url": os.getenv("DEEPSEEK_BASE_URL", ""),
    }

    return ChatDeepSeek(temperature=temperature, **kwargs)
