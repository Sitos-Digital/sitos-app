from __future__ import annotations

from dataclasses import replace

import httpx
import pytest

from app.main import app, get_repository, get_settings
from app.settings import Settings
from tests.fakes import FakeRepository


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def settings() -> Settings:
    return replace(Settings.from_env(), rate_limit_enabled=False)


@pytest.fixture
def repository(settings: Settings) -> FakeRepository:
    return FakeRepository(settings)


@pytest.fixture
async def client(settings: Settings, repository: FakeRepository):
    async def settings_override() -> Settings:
        return settings

    async def repository_override() -> FakeRepository:
        return repository

    app.dependency_overrides[get_settings] = settings_override
    app.dependency_overrides[get_repository] = repository_override
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()
