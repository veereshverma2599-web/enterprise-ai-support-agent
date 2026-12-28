"""Fixtures. Tests run offline: no model download, no LLM, no external database."""

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.core.config import Settings
from app.core.container import Container
from app.core.security import Principal, Role
from app.main import create_app

ALICE = Principal("alice.johnson", Role.EMPLOYEE)
BOB = Principal("bob.smith", Role.EMPLOYEE)
ERIN = Principal("erin.patel", Role.AGENT)
FRANK = Principal("frank.moore", Role.APPROVER)


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values = {
        "app_env": "test",
        "log_level": "WARNING",
        "storage_dir": tmp_path / "storage",
        "database_url": "",
        "embedding_provider": "hashing",
        "reranker_provider": "lexical",
        "min_relevance": 0.35,
        "llm_provider": "local",
        "auth_enabled": False,
        **overrides,
    }
    return Settings(_env_file=None, **values)


@pytest.fixture(scope="session")
def seeded_storage(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Demo data, loaded once. Each test works on its own copy."""
    path = tmp_path_factory.mktemp("seeded")
    built = Container(make_settings(path))
    built.bootstrap()
    built.close()
    return path / "storage"


@pytest.fixture
def container(tmp_path: Path, seeded_storage: Path) -> Iterator[Container]:
    shutil.copytree(seeded_storage, tmp_path / "storage")
    built = Container(make_settings(tmp_path))
    yield built
    built.close()


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container=container)) as test_client:
        yield test_client


def headers(principal: Principal) -> dict[str, str]:
    return {"X-User-Id": principal.user_id, "X-User-Role": principal.role.value}


class ScriptedModel(BaseChatModel):
    """Replays prepared replies, to test the code path of a real LLM."""

    replies: list[Any]
    received: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: list, **_: Any) -> "ScriptedModel":
        return self

    def _generate(self, messages, stop=None, run_manager=None, **_: Any) -> ChatResult:
        self.received.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ChatResult(generations=[ChatGeneration(message=reply)])


def tool_calls(*calls: tuple[str, dict]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"call-{i}-{name}"}
            for i, (name, args) in enumerate(calls)
        ],
    )


@pytest.fixture
def scripted(tmp_path: Path, seeded_storage: Path) -> Iterator[Any]:
    """Factory: scripted(reply, reply, ...) -> (container, model)."""
    built: list[Container] = []

    def factory(*replies: Any, **overrides: Any) -> tuple[Container, ScriptedModel]:
        shutil.copytree(seeded_storage, tmp_path / "storage")
        model = ScriptedModel(replies=list(replies), received=[])
        instance = Container(make_settings(tmp_path, **overrides), llm=model)
        built.append(instance)
        return instance, model

    yield factory
    for instance in built:
        instance.close()
