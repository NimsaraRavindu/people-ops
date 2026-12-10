# Copyright (c) 2026 WSO2 LLC. (https://www.wso2.com).
#
# WSO2 LLC. licenses this file to you under the Apache License,
# Version 2.0 (the "License"); you may not use this file except
# in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Unit tests for Policy MCP database pool initialization and DML-only production mode."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.db import client as db_client


@pytest.fixture(autouse=True)
def reset_db_pool():
    """Ensures module-level pool state is isolated between tests."""
    db_client._pool = None
    db_client._pool_lock = None
    db_client._pool_loop = None
    yield
    db_client._pool = None
    db_client._pool_lock = None
    db_client._pool_loop = None


@pytest.mark.asyncio
async def test_init_connection_auto_detects_custom_vector_schema(monkeypatch):
    """Verify pool init detects pgvector installed in a non-public schema and sets search_path."""
    monkeypatch.setattr(db_client.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(db_client.settings, "DB_SSL", "require")
    monkeypatch.setattr(db_client.settings, "DB_SCHEMA", "peopleops_vector_db")

    captured_kwargs = {}

    async def fake_create_pool(**kwargs):
        captured_kwargs.update(kwargs)
        fake_conn = AsyncMock()
        fake_conn.fetchval = AsyncMock(
            side_effect=[
                "peopleops_vector_db",  # _resolve_vector_schema
                ["public"],  # current_schemas(false)
            ]
        )
        fake_conn.execute = AsyncMock()
        await kwargs["init"](fake_conn)
        captured_kwargs["conn"] = fake_conn
        return MagicMock()

    with patch("src.db.client.asyncpg.create_pool", side_effect=fake_create_pool), patch(
        "src.db.client.register_vector", new=AsyncMock()
    ) as mock_register:
        await db_client.get_db_pool()

    assert captured_kwargs["server_settings"] == {"search_path": "peopleops_vector_db, public"}
    mock_register.assert_awaited_once_with(captured_kwargs["conn"], schema="peopleops_vector_db")
    captured_kwargs["conn"].execute.assert_awaited_once_with(
        'SET search_path TO "peopleops_vector_db", "public";'
    )


@pytest.mark.asyncio
async def test_init_db_production_skips_ddl_and_verifies_dml_access(monkeypatch):
    """Verify production init_db skips schema.sql DDL and verifies vector + tables in DML-only mode."""
    monkeypatch.setattr(db_client.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(db_client.settings, "ENV", None)
    monkeypatch.setattr(db_client.settings, "_explicit_env", False)
    monkeypatch.setattr(db_client.settings, "_explicit_environment", True)

    fake_conn = AsyncMock()
    fake_conn.fetchval = AsyncMock(return_value=1)

    @asynccontextmanager
    async def fake_acquire():
        yield fake_conn

    fake_pool = MagicMock()
    fake_pool.acquire = fake_acquire

    with patch("src.db.client.asyncpg.connect", new=AsyncMock()) as mock_connect, patch(
        "src.db.client.get_db_pool", new=AsyncMock(return_value=fake_pool)
    ), patch("src.db.client.close_db_pool", new=AsyncMock()):
        await db_client.init_db()

    mock_connect.assert_not_called()
    executed_queries = [call.args[0] for call in fake_conn.fetchval.await_args_list]
    assert executed_queries == [
        "SELECT '[1]'::vector;",
        "SELECT 1 FROM policy_documents LIMIT 1;",
        "SELECT 1 FROM policy_chunks LIMIT 1;",
    ]


@pytest.mark.asyncio
async def test_init_db_development_executes_schema_sql(monkeypatch):
    """Verify non-production init_db still executes schema.sql migrations."""
    monkeypatch.setattr(db_client.settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(db_client.settings, "ENV", None)
    monkeypatch.setattr(db_client.settings, "DB_SSL", "disable")
    monkeypatch.setattr(db_client.settings, "DB_SCHEMA", "peopleops_vector_db")
    monkeypatch.setattr(db_client.settings, "_explicit_env", False)
    monkeypatch.setattr(db_client.settings, "_explicit_environment", True)

    fake_conn = AsyncMock()
    fake_conn.execute = AsyncMock()
    fake_conn.close = AsyncMock()

    with patch(
        "src.db.client.asyncpg.connect", new=AsyncMock(return_value=fake_conn)
    ) as mock_connect, patch("src.db.client.close_db_pool", new=AsyncMock()), patch(
        "src.db.client.get_db_pool", new=AsyncMock()
    ):
        await db_client.init_db()

    mock_connect.assert_awaited_once()
    calls = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert calls[0] == 'CREATE SCHEMA IF NOT EXISTS "peopleops_vector_db";'
    assert calls[1] == 'SET search_path TO "peopleops_vector_db", public;'
    assert "CREATE TABLE IF NOT EXISTS policy_documents" in calls[2]
    fake_conn.close.assert_awaited_once()
