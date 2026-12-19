# Cost per user

The **Users** page answers "who is spending the credits?". For the last 7, 14 or 30 days it shows each Snowflake user's cost, share of user spend, query count, run time, busiest warehouse, change against the previous period and budget use, plus a daily chart of the top spenders. Click a user to see their daily credits and which warehouses they ran on.

The same data is available from the [REST API](api.md#users) and works per account when you watch [several Snowflake accounts](multi-account.md). The dashboard's top users and the [user and role budgets](resource-monitors.md#per-user-and-per-role-budgets) use the same attribution, and so do [team and cost-center costs](teams.md).

## How credits are attributed

A user is charged for:

- **Compute**: the warehouse credits their queries used.
- **Cloud services**: the cloud services credits their queries used (metadata operations, compilation and so on), straight from `QUERY_HISTORY`.

FrostWatch syncs one row per user, role, warehouse and day covering **every** query, not only the most expensive ones, so small queries that add up are counted too. Failed queries are included, because they still keep a warehouse busy.

For compute there are two methods. The page tells you which one it used.

### Snowflake's attribution (preferred)

When FrostWatch can read `SNOWFLAKE.ACCOUNT_USAGE.QUERY_ATTRIBUTION_HISTORY`, each user gets the compute credits Snowflake itself attributes to their queries.

A running warehouse bills even when no query is executing (waiting to auto-suspend, or kept up between queries). Snowflake does not attribute that time to anyone, so FrostWatch shows it as **Idle warehouse time** instead of spreading it over users. A large idle figure usually means `AUTO_SUSPEND` is set too high: the [Savings Advisor](savings-advisor.md) flags those warehouses.

`QUERY_ATTRIBUTION_HISTORY` can lag by several hours. For a warehouse-day it has not caught up on yet, FrostWatch falls back to the estimate below and the page says the method is mixed.

### Estimate from execution time (fallback)

Without access to `QUERY_ATTRIBUTION_HISTORY`, each warehouse's metered credits for a day are split across the users who ran queries on it that day, in proportion to their execution time. Idle time cannot be told apart this way, so it is included in users' figures.

The `IMPORTED PRIVILEGES` grant from the [installation guide](installation.md#snowflake-permissions) includes `QUERY_ATTRIBUTION_HISTORY`. Accounts that grant narrower `SNOWFLAKE` database roles may need access to it added for exact figures.

## Budgets

Daily credit budgets from `user_credit_budgets` in `config.yaml` appear in the **Budget** column, scaled to the selected period (a 5 credit daily budget is 35 credits over 7 days). Budgeted users are listed even when they spent nothing.

```yaml
user_credit_budgets:
  ANALYST_ALICE: 5.0
  DBT_SVC: 50.0
```

## Trend

The **vs prior** column compares the period with the one before it, for example the last 7 days against the 7 days before. FrostWatch keeps 30 days of per-user history, so the comparison is shown for the 7 and 14 day views. A user with no spend in the previous period shows `n/a`.

## Try it

`frostwatch demo` loads a sample account with six users, including service accounts for dbt and loading, and some idle warehouse time.
