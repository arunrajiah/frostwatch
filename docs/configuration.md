# Configuration

FrostWatch is configured via `~/.frostwatch/config.yaml`. Every field can also be set via an environment variable prefixed `FROSTWATCH_` — environment variables take precedence over the YAML file.

## Full reference

```yaml
# ── Snowflake connection ──────────────────────────────────────────────────────
snowflake_account: "xy12345.us-east-1"     # Your Snowflake account identifier
snowflake_user: "your_username"
snowflake_password: "your_password"        # Or FROSTWATCH_SNOWFLAKE_PASSWORD
snowflake_warehouse: "COMPUTE_WH"
snowflake_database: "SNOWFLAKE"            # Built-in SNOWFLAKE database
snowflake_schema: "ACCOUNT_USAGE"          # Leave as-is
snowflake_role: "ACCOUNTADMIN"             # Needs SELECT on ACCOUNT_USAGE

# ── LLM configuration ────────────────────────────────────────────────────────
# Supported providers: anthropic | openai | gemini | ollama
llm_provider: "anthropic"
llm_model: ""                              # Leave empty to use provider default
llm_api_key: "sk-ant-..."                  # Or FROSTWATCH_LLM_API_KEY
llm_base_url: "http://localhost:11434"     # Only used for ollama provider

# ── Alerts ────────────────────────────────────────────────────────────────────
slack_webhook_url: ""                      # https://hooks.slack.com/services/...
email_smtp_host: ""                        # e.g. smtp.gmail.com
email_smtp_port: 587
email_smtp_user: ""
email_smtp_password: ""
email_recipients:
  - "data-team@yourcompany.com"

# ── Scheduling ────────────────────────────────────────────────────────────────
schedule_cron: "0 8 * * 1"    # Weekly digest (default: Monday 8am)
sync_cron: "0 */6 * * *"      # Data sync (default: every 6 hours)
snowflake_query_limit: 500    # Max queries fetched per sync

# ── Anomaly detection ─────────────────────────────────────────────────────────
alert_threshold_multiplier: 3.0  # Flag spend > 3× rolling baseline

# ── Cost ──────────────────────────────────────────────────────────────────────
credits_per_dollar: 3.0           # USD per credit (legacy name). Adjust for your contract rate

# ── Server ────────────────────────────────────────────────────────────────────
auth_token: ""                    # Access token for the UI and API. Set it whenever
                                  # FrostWatch is reachable beyond localhost.
                                  # Generate one with `frostwatch token`. Or FROSTWATCH_AUTH_TOKEN
read_only: false                  # Viewer mode: the UI and API refuse every change.
                                  # Or FROSTWATCH_READ_ONLY. See security.md
cors_origins:
  - "http://localhost:5173"
  - "http://127.0.0.1:5173"
  # Add your deployment URL for production:
  # - "https://frostwatch.yourcompany.com"

# ── Storage ───────────────────────────────────────────────────────────────────
data_dir: "~/.frostwatch"         # SQLite database and logs location

# ── Teams and cost centers (optional, see teams.md) ──────────────────────────
teams:
  - name: Data Platform
    users: [DBT_SVC, "LOADER_*"]  # user patterns win over role patterns
    daily_budget: 60              # credits per day, optional
  - name: Analytics
    roles: [ANALYST, REPORTER]
    slack_webhook_url: ""         # this team's weekly digest channel, optional
```

## LLM providers

| Provider | `llm_provider` | Default model | Notes |
|----------|---------------|---------------|-------|
| Anthropic | `anthropic` | `claude-sonnet-4-6` | Recommended |
| OpenAI | `openai` | `gpt-4o` | |
| Google Gemini | `gemini` | `gemini-2.0-flash` | |
| Ollama (local) | `ollama` | `llama3` | Set `llm_base_url` to your Ollama endpoint |

LLM is used for anomaly explanations and AI query rewrites (`POST /api/insights/rewrites`). FrostWatch functions without it — anomalies are still detected and all other insights (fingerprinting, regressions, forecasts) still work, just without LLM-generated summaries or rewrite suggestions.

## Environment variables

All config fields are available as env vars by uppercasing the field name and adding the `FROSTWATCH_` prefix:

```bash
export FROSTWATCH_SNOWFLAKE_ACCOUNT=xy12345.us-east-1
export FROSTWATCH_SNOWFLAKE_PASSWORD=secret
export FROSTWATCH_LLM_API_KEY=sk-ant-...
```

This is the recommended approach for Docker and Kubernetes deployments.

## Production deployment

Set an access token first. Without one, anyone who can reach the server can read your cost data and change settings. See [Securing your install](security.md).

```bash
frostwatch token                       # prints a random token
export FROSTWATCH_AUTH_TOKEN=<that token>
frostwatch serve --host 0.0.0.0        # serve listens on 127.0.0.1 unless told otherwise
```

Add your deployment URL to `cors_origins`:

```yaml
cors_origins:
  - "https://frostwatch.yourcompany.com"
```

Or via env var (comma-separated):

```bash
FROSTWATCH_CORS_ORIGINS=https://frostwatch.yourcompany.com
```

## Snowflake authentication

Password-only logins are being phased out by Snowflake (MFA enforcement). Use one of:

```yaml
# Reuse a named connection from ~/.snowflake/connections.toml (same file the Snowflake CLI uses)
snowflake_connection_name: my_conn

# SSO through your identity provider (opens a browser once; token is cached)
snowflake_authenticator: externalbrowser

# Key-pair auth, recommended for servers and service users
snowflake_private_key_path: /secrets/rsa_key.p8
snowflake_private_key_passphrase: ""   # or FROSTWATCH_SNOWFLAKE_PRIVATE_KEY_PASSPHRASE
```

Precedence: connection name, then private key, then authenticator, then password.

## Pricing

```yaml
credits_per_dollar: 3.0       # USD per credit (legacy name)
storage_price_per_tb: 23.0    # USD per TB-month, used by the Savings Advisor
```
