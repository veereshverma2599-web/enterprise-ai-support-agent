"""LLM construction and a few provider-neutral helpers."""

import logging

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable

from app.core.config import Settings
from app.core.exceptions import LLMError
from app.llm.local_model import LocalSupportModel

logger = logging.getLogger(__name__)


def build_llm(settings: Settings) -> BaseChatModel:
    if settings.llm_provider == "local":
        return LocalSupportModel()

    from botocore.config import Config  # Imported here: local mode needs no AWS packages.
    from langchain_aws import ChatBedrockConverse

    # Credentials come from the standard AWS chain: environment, profile or IAM role.
    # No temperature is sent, because current Claude models reject sampling parameters.
    return ChatBedrockConverse(
        model=settings.bedrock_model_id,
        region_name=settings.aws_region,
        max_tokens=settings.llm_max_tokens,
        config=Config(
            connect_timeout=10, read_timeout=300, retries={"max_attempts": 3, "mode": "standard"}
        ),
    )


def call_model(model: Runnable, messages: list[BaseMessage]) -> AIMessage:
    """Invoke a model and turn any provider failure into one well-defined error."""
    try:
        return model.invoke(messages)
    except Exception as exc:
        logger.exception("LLM call failed")
        raise LLMError("The language model is unavailable. Please try again later.") from exc


def message_text(message: BaseMessage) -> str:
    """Text of a message. Providers may return a list of blocks that includes reasoning."""
    if isinstance(message.content, str):
        return message.content.strip()
    parts = [
        block if isinstance(block, str) else block.get("text", "")
        for block in message.content
        if isinstance(block, str) or block.get("type") == "text"
    ]
    return "".join(parts).strip()
