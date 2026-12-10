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

"""Unit tests for configuration and database DSN resolution."""

import pytest
from src.config import Settings


def test_default_development_dsn_has_sslmode_disable():
    cfg = Settings(ENVIRONMENT="development", DB_SSL=None, DATABASE_URL=None)
    dsn = cfg.get_database_dsn()
    assert "sslmode=disable" in dsn


def test_production_dsn_defaults_to_require():
    cfg = Settings(ENVIRONMENT="production", DB_SSL=None, DATABASE_URL=None)
    dsn = cfg.get_database_dsn()
    assert "sslmode=require" in dsn


@pytest.mark.parametrize("insecure_mode", ["disable", "allow", "prefer"])
def test_production_rejects_insecure_db_ssl_modes(insecure_mode: str):
    cfg = Settings(ENVIRONMENT="production", DB_SSL=insecure_mode, DATABASE_URL=None)
    with pytest.raises(ValueError, match="production requires TLS"):
        cfg.get_database_dsn()


@pytest.mark.parametrize("valid_mode", ["require", "verify-ca", "verify-full"])
def test_production_accepts_tls_db_ssl_modes(valid_mode: str):
    cfg = Settings(ENVIRONMENT="production", DB_SSL=valid_mode, DATABASE_URL=None)
    assert f"sslmode={valid_mode}" in cfg.get_database_dsn()


@pytest.mark.parametrize("insecure_url", [
    "postgresql://user:pass@localhost:5432/db?sslmode=disable",
    "postgresql://user:pass@localhost:5432/db?sslmode=allow",
    "postgresql://user:pass@localhost:5432/db?sslmode=prefer",
    "postgresql://user:pass@localhost:5432/db",
])
def test_production_rejects_insecure_database_url(insecure_url: str):
    cfg = Settings(ENVIRONMENT="production", DATABASE_URL=insecure_url)
    with pytest.raises(ValueError, match="production requires TLS"):
        cfg.get_database_dsn()


@pytest.mark.parametrize("valid_mode", ["require", "verify-ca", "verify-full"])
def test_production_accepts_tls_database_url(valid_mode: str):
    url = f"postgresql://user:pass@localhost:5432/db?sslmode={valid_mode}"
    cfg = Settings(ENVIRONMENT="production", DATABASE_URL=url)
    assert cfg.get_database_dsn() == url


def test_nonproduction_allows_custom_ssl_modes():
    cfg_ca = Settings(ENVIRONMENT="development", DB_SSL="verify-ca", DATABASE_URL=None)
    assert "sslmode=verify-ca" in cfg_ca.get_database_dsn()

    cfg_req = Settings(ENVIRONMENT="development", DB_SSL="require", DATABASE_URL=None)
    assert "sslmode=require" in cfg_req.get_database_dsn()

    insecure_url = "postgresql://user:pass@localhost:5432/db?sslmode=disable"
    cfg_url = Settings(ENVIRONMENT="development", DATABASE_URL=insecure_url)
    assert cfg_url.get_database_dsn() == insecure_url


def test_unsupported_ssl_mode_raises():
    cfg = Settings(ENVIRONMENT="development", DB_SSL="bogus_ssl", DATABASE_URL=None)
    with pytest.raises(ValueError, match="Unsupported DB_SSL mode"):
        cfg.get_database_dsn()


@pytest.mark.parametrize("insecure_url", [
    "postgresql://user:pass@localhost:5432/db?sslmode=verify-full&sslmode=disable",
    "postgresql://user:pass@localhost:5432/db?sslmode=verify-full&sslmode=require",
    "postgresql://user:pass@localhost:5432/db?sslmode=disable&sslmode=verify-full",
    "postgresql://user:pass@localhost:5432/db?sslmode=verify-full&sslmode=verify-full",
])
def test_production_rejects_duplicate_sslmode_in_database_url(insecure_url: str):
    cfg = Settings(ENVIRONMENT="production", DATABASE_URL=insecure_url)
    with pytest.raises(ValueError, match="duplicate sslmode parameters in DATABASE_URL are not permitted"):
        cfg.get_database_dsn()


def test_conflicting_environment_settings_rejected(monkeypatch):
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("ENVIRONMENT", "production")
    cfg = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=None)
    with pytest.raises(ValueError, match="Conflicting environment settings"):
        cfg.get_database_dsn()

    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("ENVIRONMENT", "development")
    cfg2 = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=None)
    with pytest.raises(ValueError, match="Conflicting environment settings"):
        cfg2.get_database_dsn()


def test_dotenv_production_with_process_env_development_raises_conflict(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("ENVIRONMENT=production\n")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    cfg = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=str(env_file))
    with pytest.raises(ValueError, match="Conflicting environment settings"):
        cfg.get_database_dsn()


def test_dotenv_development_with_process_env_production_raises_conflict(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("ENVIRONMENT=development\n")
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    cfg = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=str(env_file))
    with pytest.raises(ValueError, match="Conflicting environment settings"):
        cfg.get_database_dsn()


def test_env_production_alone_activates_tls(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    cfg = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=None)
    assert cfg.ENVIRONMENT == "production"
    dsn = cfg.get_database_dsn()
    assert "sslmode=require" in dsn


def test_environment_production_activates_tls_when_env_unset(monkeypatch):
    monkeypatch.delenv("ENV", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    cfg = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=None)
    dsn = cfg.get_database_dsn()
    assert "sslmode=require" in dsn


def test_unset_environment_and_validator_default_fail_closed(monkeypatch):
    """Verify unset ENVIRONMENT and TOKEN_VALIDATOR_ENABLED fail closed to production."""
    for key in ("ENVIRONMENT", "ENV", "APP_ENV", "TOKEN_VALIDATOR_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    cfg = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=None)
    assert cfg.ENVIRONMENT == "production"
    assert cfg.TOKEN_VALIDATOR_ENABLED is True
    assert "sslmode=require" in cfg.get_database_dsn()


def test_env_development_alone_allows_dev_mode(monkeypatch):
    monkeypatch.setenv("ENV", "development")
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    cfg = Settings(DB_SSL=None, DATABASE_URL=None, _env_file=None)
    assert cfg.ENVIRONMENT == "development"
    assert "sslmode=disable" in cfg.get_database_dsn()


def test_database_schema_validation():
    assert Settings(DB_SCHEMA=None, _env_file=None).get_database_schema() is None
    assert Settings(DB_SCHEMA="  ", _env_file=None).get_database_schema() is None
    assert (
        Settings(DB_SCHEMA="peopleops_vector_db", _env_file=None).get_database_schema()
        == "peopleops_vector_db"
    )


@pytest.mark.parametrize("bad_schema", ["public; DROP TABLE x;", "123bad", "bad-schema", "a.b"])
def test_database_schema_rejects_invalid_identifiers(bad_schema: str):
    cfg = Settings(DB_SCHEMA=bad_schema, _env_file=None)
    with pytest.raises(ValueError, match="Invalid DB_SCHEMA"):
        cfg.get_database_schema()
