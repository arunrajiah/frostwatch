from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class FrostWatchConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FROSTWATCH_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    snowflake_account: str = ""
    snowflake_user: str = ""
    snowflake_password: SecretStr = SecretStr("")
    snowflake_warehouse: str = "COMPUTE_WH"
    snowflake_database: str = "SNOWFLAKE"
    snowflake_schema: str = "ACCOUNT_USAGE"
    snowflake_role: str = ""
    # Auth beyond passwords. Snowflake is phasing out single-factor password
    # logins, so prefer one of these:
    #   snowflake_connection_name: a named entry in ~/.snowflake/connections.toml
    #   snowflake_authenticator: "externalbrowser" (SSO), "SNOWFLAKE_JWT", "oauth", ...
    #   snowflake_private_key_path (+ passphrase): key-pair auth for service users
    snowflake_connection_name: str = ""
    snowflake_authenticator: str = ""
    snowflake_private_key_path: str = ""
    snowflake_private_key_passphrase: SecretStr = SecretStr("")

    llm_provider: Literal["anthropic", "openai", "gemini", "ollama"] = "anthropic"
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "http://localhost:11434"

    slack_webhook_url: str = ""
    email_smtp_host: str = ""
    email_smtp_port: int = 587
    email_smtp_user: str = ""
    email_smtp_password: SecretStr = SecretStr("")
    email_recipients: list[str] = []

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # USD price per credit (legacy name kept for config compatibility).
    credits_per_dollar: float = 3.0
    # USD per TB-month of storage (on-demand is roughly 23 to 40 depending on region).
    storage_price_per_tb: float = 23.0
    schedule_cron: str = "0 8 * * 1"
    sync_cron: str = "0 */6 * * *"
    snowflake_query_limit: int = 500
    alert_threshold_multiplier: float = 3.0
    # After each sync, ask the LLM for a plain-English summary of the top
    # Savings Advisor findings. Off by default: the audit itself needs no LLM.
    advisor_llm_summary: bool = False

    # ── dbt Cloud integration ─────────────────────────────────────────────────
    dbt_cloud_account_id: str = ""
    dbt_cloud_api_token: SecretStr = SecretStr("")
    # Daily credit limit per dbt model — 0.0 disables threshold alerts
    dbt_model_credit_threshold: float = 0.0

    # ── Resource monitor budgets ──────────────────────────────────────────────
    # Per-user and per-role daily credit budgets — empty dict disables tracking
    # Example: user_credit_budgets: {"ANALYST_ALICE": 5.0, "DBT_SVC": 50.0}
    user_credit_budgets: dict[str, float] = {}
    role_credit_budgets: dict[str, float] = {}

    data_dir: Path = Path("~/.frostwatch").expanduser()
    db_path: Path = Path("")

    @model_validator(mode="after")
    def set_db_path(self) -> FrostWatchConfig:
        # Path("") normalizes to Path("."), so compare against both sentinels.
        if not self.db_path or str(self.db_path) in ("", "."):
            self.db_path = self.data_dir / "frostwatch.db"
        return self

    @field_validator("data_dir", mode="before")
    @classmethod
    def expand_data_dir(cls, v: str | Path) -> Path:
        return Path(v).expanduser()


def load_config(config_path: Path | None = None) -> FrostWatchConfig:
    if config_path is None:
        config_path = Path("~/.frostwatch/config.yaml").expanduser()

    yaml_data: dict = {}
    if config_path.exists():
        with open(config_path) as f:
            raw = yaml.safe_load(f)
            if isinstance(raw, dict):
                yaml_data = raw

    env_overrides: dict = {}
    for key in FrostWatchConfig.model_fields:
        env_key = f"FROSTWATCH_{key.upper()}"
        if env_key in os.environ:
            env_overrides[key] = os.environ[env_key]

    merged = {**yaml_data, **env_overrides}
    config = FrostWatchConfig(**merged)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    return config


def save_config(config: FrostWatchConfig, path: Path | None = None) -> None:
    if path is None:
        path = Path("~/.frostwatch/config.yaml").expanduser()

    path.parent.mkdir(parents=True, exist_ok=True)

    data = config.model_dump(
        exclude={"db_path"},
        mode="json",
    )

    for secret_field in (
        "snowflake_password",
        "llm_api_key",
        "email_smtp_password",
        "dbt_cloud_api_token",
        "snowflake_private_key_passphrase",
    ):
        if secret_field in data and isinstance(data[secret_field], dict):
            data[secret_field] = data[secret_field].get("secret_value", "")

    data["data_dir"] = str(data["data_dir"])

    with open(path, "w") as f:
        yaml.safe_dump(data, f, default_flow_style=False, sort_keys=True)
