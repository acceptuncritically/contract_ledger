"""模型接入。只支持 OpenAI 兼容协议，覆盖 OpenAI / DeepSeek / 通义 / 本地 vLLM。"""

from __future__ import annotations

import os

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

DEFAULT_MODEL = "openai:gpt-4o-mini"


class ConfigError(RuntimeError):
    pass


def get_llm(temperature: float = 0.0) -> BaseChatModel:
    model = os.getenv("LLM_MODEL", DEFAULT_MODEL)
    provider = model.split(":", 1)[0] if ":" in model else ""

    kwargs: dict = {}
    if provider in ("", "openai"):
        api_key = os.getenv("OPENAI_API_KEY", "")
        if not api_key or api_key.startswith("sk-xxx"):
            raise ConfigError(
                "未配置 OPENAI_API_KEY。复制 .env.example 为 .env 并填入 Key；"
                "用本地模型则设置 LLM_MODEL=ollama:qwen2.5 并启动 Ollama。"
            )
        kwargs["api_key"] = api_key
        if base_url := os.getenv("OPENAI_BASE_URL"):
            kwargs["base_url"] = base_url

    return init_chat_model(model, temperature=temperature, **kwargs)
