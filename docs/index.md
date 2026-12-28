# FrostWatch

**Free, open source Snowflake cost optimization and observability. Self-hosted.**

!!! success "Find your Snowflake savings in 60 seconds"
    ```bash
    pip install frostwatch
    frostwatch audit --connection <your_snowflake_connection>
    ```
    Read-only, no server, no LLM key. You get a ranked list of savings with dollar estimates and the SQL to fix each one.
    [See a sample report](sample-audit.html) · [No-install SQL version](quick-audit-sql.md) · [How it works](savings-advisor.md)

Then keep it fixed. FrostWatch connects to your Snowflake account, pulls from `SNOWFLAKE.ACCOUNT_USAGE`, and gives you a dark-themed web dashboard with:

- 💰 **Savings Advisor**: rule-based checks across warehouses, storage and cloud services with $ estimates and fix SQL
- 📊 **Cost breakdown** by warehouse, user, and query tag
- 🚨 **Anomaly detection** — spend spikes vs. a 21-day rolling baseline per warehouse
- 🤖 **AI explanations** — plain-English summaries for each anomaly (BYO LLM: Claude, GPT-4o, Gemini, or local Ollama)
- 🔍 **Query fingerprinting** — group near-identical queries by SQL pattern and surface the patterns driving the most spend
- 📉 **Week-over-week regression detection** — flag query patterns that became more expensive this week vs last (medium / high / critical)
- 📈 **Cost forecasting** — per-warehouse credit projections using linear regression on historical data
- ✏️ **AI query rewrites** — LLM-powered optimized SQL, root-cause analysis, and estimated savings for any expensive query
- 📦 **dbt model costs** — credits and performance per model, read from the comment dbt adds to every query
- 📬 **Weekly digest** delivered to Slack or email
- 🔌 **REST API** for integration with your own tooling

## Quick start

=== "pip"

    ```bash
    pip install frostwatch
    frostwatch config init    # creates ~/.frostwatch/config.yaml
    frostwatch serve          # starts on http://localhost:8000
    ```

=== "Docker"

    ```bash
    docker run -p 8000:8000 \
      -e FROSTWATCH_SNOWFLAKE_ACCOUNT=xy12345.us-east-1 \
      -e FROSTWATCH_SNOWFLAKE_USER=myuser \
      -e FROSTWATCH_SNOWFLAKE_PASSWORD=mypass \
      -e FROSTWATCH_LLM_API_KEY=sk-ant-... \
      ghcr.io/arunrajiah/frostwatch
    ```

=== "docker compose"

    ```bash
    curl -O https://raw.githubusercontent.com/arunrajiah/frostwatch/main/docker-compose.yml
    # Edit docker-compose.yml to set your env vars
    docker compose up
    ```

Then open [http://localhost:8000](http://localhost:8000).

## Links

- [GitHub](https://github.com/arunrajiah/frostwatch)
- [PyPI](https://pypi.org/project/frostwatch/)
- [Docker Image](https://ghcr.io/arunrajiah/frostwatch)
