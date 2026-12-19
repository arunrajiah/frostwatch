# Several Snowflake accounts

One FrostWatch install can watch several Snowflake accounts, for example a
production and a development account, or one account per region or business
unit. Each account keeps its own data in its own SQLite database, gets its own
sync and weekly digest, and the dashboard has an account switcher plus an
**All accounts** page that puts them side by side.

With no `accounts:` list, nothing changes: FrostWatch uses the top-level
`snowflake_*` settings as a single account.

## Configure

Add an `accounts:` list to `~/.frostwatch/config.yaml`. Every setting an
account leaves out is inherited from the top level, so a second account
usually needs only its connection details.

```yaml
# Shared defaults for every account
snowflake_user: "FROSTWATCH_SVC"
snowflake_role: "FROSTWATCH_ROLE"
snowflake_warehouse: "FROSTWATCH_WH"
snowflake_authenticator: "SNOWFLAKE_JWT"
snowflake_private_key_path: "~/.ssh/frostwatch_key.p8"
credits_per_dollar: 3.0
slack_webhook_url: "https://hooks.slack.com/services/..."

accounts:
  - name: prod
    label: "Production (US)"
    snowflake_account: "acme-prod"

  - name: eu
    label: "Production (EU)"
    snowflake_account: "acme-eu"
    credits_per_dollar: 3.7          # different contract rate
    slack_webhook_url: "https://hooks.slack.com/services/..."  # EU team's channel

  - name: dev
    snowflake_connection_name: "acme_dev"   # from ~/.snowflake/connections.toml
```

The first account in the list is the default: the dashboard opens on it and
API requests that name no account use it.

### Account settings

| Key | Meaning |
|-----|---------|
| `name` | Short id used in the URL, CLI and API. Lowercase letters, digits, `-` and `_`. Required and unique. |
| `label` | Name shown in the UI and at the top of the account's digest. Defaults to the Snowflake account identifier. |
| `db_path` | Where this account's SQLite database lives. Defaults to `<data_dir>/accounts/<name>/frostwatch.db`. |
| `snowflake_account`, `snowflake_user`, `snowflake_password`, `snowflake_warehouse`, `snowflake_database`, `snowflake_schema`, `snowflake_role`, `snowflake_connection_name`, `snowflake_authenticator`, `snowflake_private_key_path`, `snowflake_private_key_passphrase` | Connection, same as the top-level keys. |
| `credits_per_dollar`, `storage_price_per_tb` | Pricing, for accounts on a different contract. |
| `snowflake_query_limit`, `alert_threshold_multiplier`, `user_credit_budgets`, `role_credit_budgets` | Sync size, anomaly sensitivity and budgets. |
| `teams` | [Team and cost-center rules](teams.md#several-accounts). Replaces the top-level list rather than adding to it. |
| `dbt_cloud_account_id`, `dbt_cloud_api_token`, `dbt_model_credit_threshold` | dbt Cloud, if each account has its own. |
| `slack_webhook_url`, `email_recipients` | Send this account's weekly digest somewhere else. |

The LLM provider, SMTP server, schedules and server settings are shared by all
accounts.

### Keep an existing install's history

An account named `default` uses the original database (`db_path`), so you can
turn a single-account install into a multi-account one without losing history:

```yaml
accounts:
  - name: default
    label: "Production"
    # no snowflake_* keys: uses the top-level connection as before
  - name: dev
    snowflake_account: "acme-dev"
```

### Secrets in environment variables

Each account's secrets can come from the environment instead of the YAML file.
The variable name is `FROSTWATCH_ACCOUNT_<NAME>_<SETTING>`, with the account
name in upper case and `-` turned into `_`:

```bash
export FROSTWATCH_ACCOUNT_EU_SNOWFLAKE_PASSWORD="..."
export FROSTWATCH_ACCOUNT_DEV_SNOWFLAKE_PRIVATE_KEY_PASSPHRASE="..."
```

This works for the `snowflake_*` connection settings, `dbt_cloud_api_token`
and `slack_webhook_url`. The whole list can also be set as JSON in
`FROSTWATCH_ACCOUNTS`, which is handy in containers.

## Use it

**Dashboard.** When more than one account is configured, the sidebar shows a
**Snowflake account** picker and an **All accounts** page with cost over 7 and
30 days, open anomalies, savings found and last sync for each account, plus the
totals. Every other page shows the account picked in the sidebar. The browser
remembers the choice.

**CLI.**

```bash
frostwatch accounts                # list configured accounts and their databases
frostwatch sync                    # sync every account, one after another
frostwatch sync --account eu       # sync one account
frostwatch audit --use eu          # run the Savings Advisor on one configured account
```

**Scheduler.** The scheduled sync and the weekly digest run for every account
that has a Snowflake connection. With more than one account, each digest starts
with the account's label.

**API.** Send the `X-FrostWatch-Account: <name>` header, or add
`?account=<name>` to the URL, to pick the account for any endpoint. Without it,
the first account is used. An unknown name returns `404`.

- `GET /api/accounts` returns every account with its headline numbers and the
  combined totals. It ignores the account header.
- `POST /api/accounts/sync` starts a sync of every account, one after another.

```bash
curl -H "X-FrostWatch-Account: eu" http://localhost:8000/api/dashboard
curl "http://localhost:8000/api/advisor/report.html?account=eu" > eu-audit.html
```

## Notes

- Settings saved from the UI change the shared top-level settings. Per-account
  connections are edited in `config.yaml`; restart FrostWatch after changing
  the `accounts:` list.
- `frostwatch demo` always runs as a single synthetic account and ignores the
  `accounts:` list.
