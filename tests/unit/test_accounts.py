"""Several Snowflake accounts in one install."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from frostwatch.core.accounts import (
    DEFAULT_ACCOUNT,
    account_config,
    get_account,
    list_accounts,
    use_account,
)
from frostwatch.core.config import FrostWatchConfig, load_config, save_config
from frostwatch.core.db import (
    AnomalyRecord,
    CachedWarehouseMetric,
    get_db,
    init_account_dbs,
)


def _config(tmp_path, **kwargs) -> FrostWatchConfig:
    return FrostWatchConfig(data_dir=tmp_path, **kwargs)


def test_single_account_by_default(tmp_path):
    config = _config(tmp_path, snowflake_account="acme-prod")
    accounts = list_accounts(config)
    assert [a.name for a in accounts] == [DEFAULT_ACCOUNT]
    assert accounts[0].db_path == config.db_path
    assert accounts[0].label == "acme-prod"
    assert accounts[0].config is config


def test_accounts_inherit_top_level_settings(tmp_path):
    config = _config(
        tmp_path,
        snowflake_user="svc_frostwatch",
        snowflake_role="FROSTWATCH",
        credits_per_dollar=3.0,
        accounts=[
            {"name": "Prod", "label": "Production", "snowflake_account": "acme-prod"},
            {"name": "eu", "snowflake_account": "acme-eu", "credits_per_dollar": 4.0},
        ],
    )
    prod, eu = list_accounts(config)
    assert prod.name == "prod"  # names are normalised to lowercase
    assert prod.label == "Production"
    assert eu.label == "acme-eu"
    assert prod.config.snowflake_user == "svc_frostwatch"
    assert eu.config.snowflake_role == "FROSTWATCH"
    assert prod.config.credits_per_dollar == 3.0
    assert eu.config.credits_per_dollar == 4.0
    assert prod.db_path == tmp_path / "accounts" / "prod" / "frostwatch.db"
    assert eu.config.db_path == tmp_path / "accounts" / "eu" / "frostwatch.db"
    assert prod.config.accounts == []
    # The top-level config is left untouched.
    assert config.snowflake_account == ""


def test_account_named_default_keeps_existing_database(tmp_path):
    config = _config(tmp_path, accounts=[{"name": "default"}, {"name": "dev"}])
    default, dev = list_accounts(config)
    assert default.db_path == config.db_path
    assert dev.db_path != config.db_path


def test_account_secrets_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("FROSTWATCH_ACCOUNT_EU_PROD_SNOWFLAKE_PASSWORD", "s3cret")
    config = _config(tmp_path, accounts=[{"name": "eu-prod", "snowflake_account": "acme-eu"}])
    acct = get_account(config, "eu-prod")
    assert acct.config.snowflake_password.get_secret_value() == "s3cret"


@pytest.mark.parametrize(
    "accounts",
    [
        [{"name": "prod"}, {"name": "PROD"}],
        [{"name": "has space"}],
        [{"name": "prod", "not_a_setting": 1}],
    ],
)
def test_invalid_accounts_rejected(tmp_path, accounts):
    with pytest.raises(ValidationError):
        _config(tmp_path, accounts=accounts)


def test_unknown_account_raises(tmp_path):
    config = _config(tmp_path, accounts=[{"name": "prod"}])
    with pytest.raises(KeyError):
        account_config(config, "staging")


def test_current_account_selects_config(tmp_path):
    config = _config(tmp_path, accounts=[{"name": "prod"}, {"name": "dev"}])
    assert get_account(config).name == "prod"
    with use_account("dev"):
        assert get_account(config).name == "dev"
    assert get_account(config).name == "prod"


def test_accounts_from_environment_json(tmp_path, monkeypatch):
    monkeypatch.setenv("FROSTWATCH_ACCOUNTS", '[{"name": "prod", "snowflake_account": "a"}]')
    monkeypatch.setenv("FROSTWATCH_DATA_DIR", str(tmp_path))
    config = load_config(tmp_path / "missing.yaml")
    assert [a.name for a in config.accounts] == ["prod"]


def test_save_config_keeps_account_secrets(tmp_path):
    config = _config(
        tmp_path,
        snowflake_password="top",
        accounts=[{"name": "prod", "snowflake_password": "acct-secret"}],
    )
    path = tmp_path / "config.yaml"
    save_config(config, path)
    data = yaml.safe_load(path.read_text())
    assert data["snowflake_password"] == "top"
    assert data["accounts"] == [{"name": "prod", "snowflake_password": "acct-secret"}]
    reloaded = load_config(path)
    assert reloaded.accounts[0].snowflake_password.get_secret_value() == "acct-secret"


async def test_each_account_has_its_own_database(tmp_path):
    config = _config(tmp_path, accounts=[{"name": "prod"}, {"name": "dev"}])
    await init_account_dbs(config)

    with use_account("prod"):
        async with get_db() as session:
            session.add(
                CachedWarehouseMetric(
                    warehouse_name="WH",
                    date=date.today(),
                    credits_used=10.0,
                    cost_usd=30.0,
                    synced_at=datetime.now(UTC),
                )
            )

    async with get_db("dev") as session:
        rows = (await session.execute(select(CachedWarehouseMetric))).scalars().all()
        assert rows == []
    async with get_db() as session:  # no account selected: the first one
        rows = (await session.execute(select(CachedWarehouseMetric))).scalars().all()
        assert len(rows) == 1


@pytest.fixture
def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".frostwatch").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    data_dir = tmp_path / "data"
    (home / ".frostwatch" / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "data_dir": str(data_dir),
                "credits_per_dollar": 2.0,
                "accounts": [
                    {"name": "prod", "label": "Production", "snowflake_account": "acme-prod"},
                    {"name": "dev", "snowflake_account": "acme-dev"},
                ],
            }
        )
    )
    for key in ("FROSTWATCH_ACCOUNTS", "FROSTWATCH_DATA_DIR", "FROSTWATCH_DB_PATH"):
        monkeypatch.delenv(key, raising=False)

    from frostwatch.api.app import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def _seed(test_client, account: str, credits: float, anomalies: int) -> None:
    async def _add() -> None:
        async with get_db(account) as session:
            session.add(
                CachedWarehouseMetric(
                    warehouse_name="WH",
                    date=date.today(),
                    credits_used=credits,
                    cost_usd=credits * 2,
                    synced_at=datetime.now(UTC),
                )
            )
            for _ in range(anomalies):
                session.add(
                    AnomalyRecord(
                        detected_at=datetime.now(UTC),
                        anomaly_type="credit_spike",
                        warehouse_name="WH",
                        severity="high",
                    )
                )

    test_client.portal.call(_add)  # run on the app's own event loop


def test_api_selects_account_per_request(client):
    _seed(client, "prod", 10.0, 1)
    _seed(client, "dev", 4.0, 0)

    prod = client.get("/api/dashboard").json()  # first account when none is chosen
    dev = client.get("/api/dashboard", headers={"X-FrostWatch-Account": "dev"}).json()
    dev_qs = client.get("/api/dashboard?account=dev").json()
    assert prod["total_credits_7d"] == 10.0
    assert dev["total_credits_7d"] == 4.0
    assert dev_qs["total_credits_7d"] == 4.0

    missing = client.get("/api/dashboard", headers={"X-FrostWatch-Account": "staging"})
    assert missing.status_code == 404


def test_accounts_overview_combines_accounts(client):
    _seed(client, "prod", 10.0, 2)
    _seed(client, "dev", 4.0, 1)

    # A stale account header must not break the combined view.
    body = client.get("/api/accounts", headers={"X-FrostWatch-Account": "gone"}).json()
    assert body["default_account"] == "prod"
    names = [a["name"] for a in body["accounts"]]
    assert names == ["prod", "dev"]
    prod = body["accounts"][0]
    assert prod["label"] == "Production"
    assert prod["snowflake_account"] == "acme-prod"
    assert prod["total_credits_30d"] == 10.0
    assert prod["total_cost_30d"] == 20.0
    assert prod["open_anomalies"] == 2
    assert body["total_credits_30d"] == 14.0
    assert body["open_anomalies"] == 3
