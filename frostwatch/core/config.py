from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ACCOUNT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


# Spend that matches no team's rules.
UNASSIGNED_TEAM = "Unassigned"


class TeamConfig(BaseModel):
    """A team or cost center, matched by Snowflake user and role name patterns.

    Patterns are case-insensitive shell-style globs (``DBT_*``, ``*_SVC``). A query
    belongs to the first team listing its user; if no team lists the user, to the
    first team listing its role; otherwise to "Unassigned". See docs/teams.md.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    users: list[str] = []
    roles: list[str] = []
    # Daily credit budget for the whole team (optional).
    daily_budget: float | None = None
    # Slack incoming webhook for this team's weekly digest (optional).
    slack_webhook_url: str = ""

    @field_validator("name")
    @classmethod
    def check_team_name(cls, v: str) -> str:
        v = v.strip()
        if not v or len(v) > 64:
            raise ValueError("Team name must be 1 to 64 characters")
        if v.lower() == UNASSIGNED_TEAM.lower():
            raise ValueError(f"{UNASSIGNED_TEAM!r} is reserved for spend that matches no team")
        return v

    @field_validator("users", "roles")
    @classmethod
    def clean_patterns(cls, v: list[str]) -> list[str]:
        return [p.strip() for p in v if p and p.strip()]

    @field_validator("slack_webhook_url")
    @classmethod
    def check_webhook(cls, v: str) -> str:
        v = v.strip()
        if v and not v.startswith("https://"):
            raise ValueError("slack_webhook_url must be an https:// Slack incoming webhook URL")
        return v

    @field_validator("daily_budget")
    @classmethod
    def check_budget(cls, v: float | None) -> float | None:
        if v is not None and v < 0:
            raise ValueError("daily_budget cannot be negative")
        return v

    @model_validator(mode="after")
    def check_has_patterns(self) -> TeamConfig:
        if not self.users and not self.roles:
            raise ValueError(f"Team {self.name!r} needs at least one users or roles pattern")
        return self


def _parse_teams(v: Any) -> Any:
    # FROSTWATCH_TEAMS may hold the list as a JSON string.
    if isinstance(v, str):
        return json.loads(v) if v.strip() else []
    return v


def _check_unique_teams(teams: list[TeamConfig] | None) -> None:
    names = [t.name.lower() for t in teams or []]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ValueError(f"Duplicate team name(s) in teams: {', '.join(dupes)}")


class AccountConfig(BaseModel):
    """One Snowflake account watched by this FrostWatch install.

    Any setting left unset inherits the top-level value, so a second account
    usually needs only its own connection details. Each account keeps its data
    in its own SQLite database.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    label: str = ""
    db_path: Path | None = None

    snowflake_account: str | None = None
    snowflake_user: str | None = None
    snowflake_password: SecretStr | None = None
    snowflake_warehouse: str | None = None
    snowflake_database: str | None = None
    snowflake_schema: str | None = None
    snowflake_role: str | None = None
    snowflake_connection_name: str | None = None
    snowflake_authenticator: str | None = None
    snowflake_private_key_path: str | None = None
    snowflake_private_key_passphrase: SecretStr | None = None

    credits_per_dollar: float | None = None
    storage_price_per_tb: float | None = None
    snowflake_query_limit: int | None = None
    alert_threshold_multiplier: float | None = None
    user_credit_budgets: dict[str, float] | None = None
    role_credit_budgets: dict[str, float] | None = None
    # Replaces the top-level teams for this account (users differ per account).
    teams: list[TeamConfig] | None = None

    dbt_cloud_account_id: str | None = None
    dbt_cloud_api_token: SecretStr | None = None
    dbt_model_credit_threshold: float | None = None

    # Route this account's weekly digest somewhere else (e.g. its team's channel).
    slack_webhook_url: str | None = None
    email_recipients: list[str] | None = None

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        v = v.strip().lower()
        if not ACCOUNT_NAME_RE.match(v):
            raise ValueError(
                f"Invalid account name {v!r}: use lowercase letters, digits, '-' or '_' "
                "(up to 63 characters, starting with a letter or digit)"
            )
        return v

    @field_validator("db_path", mode="before")
    @classmethod
    def expand_db_path(cls, v: Any) -> Any:
        return Path(v).expanduser() if v else None

    @field_validator("teams", mode="before")
    @classmethod
    def parse_account_teams(cls, v: Any) -> Any:
        return _parse_teams(v)

    @model_validator(mode="after")
    def check_unique_account_teams(self) -> AccountConfig:
        _check_unique_teams(self.teams)
        return self

    def overrides(self) -> dict[str, Any]:
        """Settings this account sets explicitly, to apply over the top-level config."""
        skip = {"name", "label", "db_path"}
        return {
            k: getattr(self, k)
            for k in type(self).model_fields
            if k not in skip and getattr(self, k) is not None
        }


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
    # Access token for the web UI and API. Empty leaves them open to anyone who
    # can reach the port: set one whenever FrostWatch listens beyond localhost.
    # Generate one with `frostwatch token`. See docs/security.md.
    auth_token: SecretStr = SecretStr("")
    # Viewer mode: the API refuses every change (settings, syncs, reports, LLM
    # calls). Set it in config.yaml or FROSTWATCH_READ_ONLY; the UI cannot turn
    # it off. See docs/security.md.
    read_only: bool = False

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

    # ── Teams / cost centers (v0.6) ───────────────────────────────────────────
    # Ordered list; see docs/teams.md. Empty: all spend shows as "Unassigned".
    teams: list[TeamConfig] = []

    # ── Several Snowflake accounts in one install (v0.6) ──────────────────────
    # Leave empty for a single account configured by the snowflake_* settings
    # above. See docs/multi-account.md.
    accounts: list[AccountConfig] = []

    data_dir: Path = Path("~/.frostwatch").expanduser()
    db_path: Path = Path("")

    @field_validator("auth_token")
    @classmethod
    def check_auth_token(cls, v: SecretStr) -> SecretStr:
        value = v.get_secret_value().strip()
        if value and len(value) < 16:
            raise ValueError("auth_token must be at least 16 characters (try `frostwatch token`)")
        return SecretStr(value)

    @field_validator("accounts", mode="before")
    @classmethod
    def parse_accounts(cls, v: Any) -> Any:
        # FROSTWATCH_ACCOUNTS may hold the list as a JSON string.
        if isinstance(v, str):
            return json.loads(v) if v.strip() else []
        return v or []

    @field_validator("teams", mode="before")
    @classmethod
    def parse_teams(cls, v: Any) -> Any:
        return _parse_teams(v) or []

    @model_validator(mode="after")
    def check_unique_teams(self) -> FrostWatchConfig:
        _check_unique_teams(self.teams)
        return self

    @model_validator(mode="after")
    def check_unique_accounts(self) -> FrostWatchConfig:
        names = [a.name for a in self.accounts]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"Duplicate account name(s) in accounts: {', '.join(dupes)}")
        return self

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

    def plain(value: Any) -> Any:
        if isinstance(value, SecretStr):
            return value.get_secret_value()
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, list):
            return [plain(v) for v in value]
        return value

    data = plain(config.model_dump(exclude={"db_path"}))
    # Unset per-account overrides would only clutter the file.
    data["accounts"] = [
        {k: v for k, v in acct.items() if v not in (None, "")} for acct in data["accounts"]
    ]

    with open(path, "w") as f:
        yaml.safe_dump(data, f, default_flow_style=False, sort_keys=True)
