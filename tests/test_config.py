"""Tests for FrostWatchConfig."""


def test_db_path_defaults_under_data_dir(tmp_path, monkeypatch):
    """Regression: Path('') normalizes to '.', which used to skip the fallback."""
    monkeypatch.setenv("FROSTWATCH_DATA_DIR", str(tmp_path))
    from frostwatch.core.config import FrostWatchConfig

    cfg = FrostWatchConfig()
    assert str(cfg.db_path) not in ("", ".")
    assert cfg.db_path == tmp_path / "frostwatch.db"


def test_settings_update_keeps_existing_secrets():
    from frostwatch.api.routes.settings import merge_settings
    from frostwatch.core.config import FrostWatchConfig

    current = FrostWatchConfig(
        snowflake_password="pw",
        llm_api_key="sk-test",
        email_smtp_password="smtp",
        dbt_cloud_api_token="dbt",
        snowflake_private_key_passphrase="phrase",
        db_path="/tmp/frostwatch-test.db",
    )
    updated = merge_settings(current, {"credits_per_dollar": 2.5, "llm_model": "m"})
    assert updated.credits_per_dollar == 2.5
    assert updated.snowflake_password.get_secret_value() == "pw"
    assert updated.llm_api_key.get_secret_value() == "sk-test"
    assert updated.email_smtp_password.get_secret_value() == "smtp"
    assert updated.dbt_cloud_api_token.get_secret_value() == "dbt"
    assert updated.snowflake_private_key_passphrase.get_secret_value() == "phrase"
    assert str(updated.db_path) == "/tmp/frostwatch-test.db"

    rotated = merge_settings(current, {"llm_api_key": "sk-new"})
    assert rotated.llm_api_key.get_secret_value() == "sk-new"
