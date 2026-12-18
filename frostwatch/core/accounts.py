"""Several Snowflake accounts in one FrostWatch install.

Each configured account gets its own effective config (top-level settings with
the account's overrides applied) and its own SQLite database. The account a
piece of code works on is carried in a context variable, so the existing
analysis code and API routes stay account-agnostic: ``get_db()`` opens the
current account's database, and ``request_config()`` returns its config.

With no ``accounts:`` list, FrostWatch behaves exactly as before: one account
called ``default`` that uses the top-level snowflake_* settings and ``db_path``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import SecretStr

if TYPE_CHECKING:
    from frostwatch.core.config import FrostWatchConfig

DEFAULT_ACCOUNT = "default"
ACCOUNT_HEADER = "x-frostwatch-account"

_current: ContextVar[str | None] = ContextVar("frostwatch_account", default=None)

# Settings that can be overridden per account through environment variables,
# e.g. FROSTWATCH_ACCOUNT_EU_PROD_SNOWFLAKE_PASSWORD for an account named eu-prod.
_ENV_OVERRIDABLE = (
    "snowflake_account",
    "snowflake_user",
    "snowflake_password",
    "snowflake_warehouse",
    "snowflake_role",
    "snowflake_connection_name",
    "snowflake_authenticator",
    "snowflake_private_key_path",
    "snowflake_private_key_passphrase",
    "dbt_cloud_api_token",
    "slack_webhook_url",
)
_SECRET_FIELDS = {
    "snowflake_password",
    "snowflake_private_key_passphrase",
    "dbt_cloud_api_token",
}


@dataclass(frozen=True)
class Account:
    name: str
    label: str
    db_path: Path
    config: FrostWatchConfig

    @property
    def snowflake_account(self) -> str:
        return self.config.snowflake_connection_name or self.config.snowflake_account


def _env_overrides(name: str) -> dict[str, Any]:
    prefix = "FROSTWATCH_ACCOUNT_" + name.upper().replace("-", "_") + "_"
    out: dict[str, Any] = {}
    for field in _ENV_OVERRIDABLE:
        value = os.environ.get(prefix + field.upper())
        if value is not None:
            out[field] = SecretStr(value) if field in _SECRET_FIELDS else value
    return out


def _label(config: FrostWatchConfig, fallback: str) -> str:
    return config.snowflake_connection_name or config.snowflake_account or fallback


def list_accounts(config: FrostWatchConfig) -> list[Account]:
    """Every account this install watches, in config order. Never empty."""
    if not config.accounts:
        return [
            Account(
                name=DEFAULT_ACCOUNT,
                label=_label(config, DEFAULT_ACCOUNT),
                db_path=config.db_path,
                config=config,
            )
        ]

    accounts = []
    for acct in config.accounts:
        overrides = {**acct.overrides(), **_env_overrides(acct.name)}
        effective = config.model_copy(update={**overrides, "accounts": []})
        if acct.db_path:
            db_path = acct.db_path
        elif acct.name == DEFAULT_ACCOUNT:
            # Lets an existing single-account install keep its history.
            db_path = config.db_path
        else:
            db_path = config.data_dir / "accounts" / acct.name / "frostwatch.db"
        effective = effective.model_copy(update={"db_path": db_path})
        accounts.append(
            Account(
                name=acct.name,
                label=acct.label or _label(effective, acct.name),
                db_path=db_path,
                config=effective,
            )
        )
    return accounts


def default_account_name(config: FrostWatchConfig) -> str:
    return list_accounts(config)[0].name


def get_account(config: FrostWatchConfig, name: str | None = None) -> Account:
    """The named account, or the current/default one. Raises KeyError if unknown."""
    accounts = list_accounts(config)
    wanted = name or _current.get() or accounts[0].name
    for acct in accounts:
        if acct.name == wanted:
            return acct
    known = ", ".join(a.name for a in accounts)
    raise KeyError(f"Unknown account {wanted!r}. Configured accounts: {known}")


def account_config(config: FrostWatchConfig, name: str | None = None) -> FrostWatchConfig:
    return get_account(config, name).config


def current_account() -> str | None:
    """Name of the account the running code works on, if one was selected."""
    return _current.get()


def set_current_account(name: str | None) -> Token:
    return _current.set(name)


def reset_current_account(token: Token) -> None:
    _current.reset(token)


@contextmanager
def use_account(name: str | None) -> Iterator[None]:
    """Run a block against one account (its database and its config)."""
    token = _current.set(name)
    try:
        yield
    finally:
        _current.reset(token)


def request_config(request: Any) -> FrostWatchConfig:
    """Effective config for the account selected on this API request."""
    return account_config(request.app.state.config)
