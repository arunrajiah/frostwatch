# Teams and cost centers

The **Teams** page answers "which team is spending the credits?". You map Snowflake users and roles to teams or cost centers in the config. FrostWatch then rolls [per-user spend](user-costs.md) up to those teams. For the last 7, 14 or 30 days it shows each team's:

- cost and share of user spend
- query count and number of members
- change against the previous period
- use of the team's budget

A daily chart stacks every team. Click a team to see its biggest spenders.

Spend that matches no team is shown as **Unassigned**, so the teams and Unassigned always add up to the total on the Users page.

## Configure teams

Add a `teams:` list to `config.yaml`:

```yaml
teams:
  - name: Data Platform
    users: [DBT_SVC, "LOADER_*"]
    daily_budget: 60        # credits per day, optional
  - name: Analytics
    roles: [ANALYST, REPORTER]
    daily_budget: 40
  - name: Data Science
    roles: [DATA_SCIENTIST]
```

Each team needs a `name` and at least one `users` or `roles` pattern.

- Patterns match Snowflake user and role names, ignoring case. `*` matches any run of characters and `?` matches one character, so `LOADER_*` covers `LOADER_EU` and `LOADER_US`.
- The role is the one the query ran under (`QUERY_HISTORY.ROLE_NAME`), not every role the user was granted. A user who switches roles can spend for more than one team.
- Team names must be unique (ignoring case), and `Unassigned` is reserved.

### Which team a query belongs to

Each query is charged to exactly one team, chosen like this:

1. A team that lists the **user** wins over a team that only lists the **role**. Use this to pin a service account to a team whatever role it runs as.
2. If several teams match the same way, the first one in the list wins.
3. A query that matches no team goes to **Unassigned**.

In the example, a query by `DBT_SVC` under the `ANALYST` role counts for Data Platform, because Data Platform names the user.

### From an environment variable

`FROSTWATCH_TEAMS` takes the same list as JSON, which is handy for Docker and Kubernetes:

```bash
export FROSTWATCH_TEAMS='[{"name": "Analytics", "roles": ["ANALYST", "REPORTER"]}]'
```

### Several accounts

When you watch [several Snowflake accounts](multi-account.md), every account uses the top-level `teams:` list unless it sets its own. An account's `teams:` replaces the top-level list entirely, it is not merged with it.

```yaml
teams:
  - name: Analytics
    roles: [ANALYST]
accounts:
  - name: prod
  - name: eu
    teams:
      - name: EU Analytics
        roles: [ANALYST]
```

## How credits are attributed

Team costs are the sum of their members' costs, using the same attribution as the [Users page](user-costs.md#how-credits-are-attributed). Each member is charged warehouse compute plus cloud services credits. Compute comes from Snowflake's `QUERY_ATTRIBUTION_HISTORY` when FrostWatch can read it, and is otherwise estimated from execution time. Idle warehouse time is not charged to any team.

Teams can be added or changed at any time. Sync stores spend per user, role, warehouse and day, so new rules apply to the full 30 days of history straight away, without a re-sync.

## Budgets

`daily_budget` is in credits per day. The **Budget** column scales it to the selected period (a 40 credit daily budget is 280 credits over 7 days) and turns amber above 80% and red above 100%.

## Trend

The **vs prior** column compares the period with the one before it. It works the same way as on the [Users page](user-costs.md#trend), so it is shown for the 7 and 14 day views.

## Weekly digest per team

Each team can get its own weekly cost summary in its own Slack channel. Add a Slack [incoming webhook](https://api.slack.com/messaging/webhooks) for the team's channel:

```yaml
teams:
  - name: Data Platform
    users: [DBT_SVC, "LOADER_*"]
    daily_budget: 60
    slack_webhook_url: https://hooks.slack.com/services/T000/B000/XXXX
  - name: Analytics
    roles: [ANALYST, REPORTER]
    slack_webhook_url: https://hooks.slack.com/services/T000/B000/YYYY
```

The digest covers the last 7 days and shows the team's:

- credits and estimated cost
- change against the week before
- share of the account's user spend
- use of its weekly budget (7 times `daily_budget`), flagged when over
- top 5 users

A team only ever sees its own users. Idle warehouse time and Unassigned spend are not sent to any team; they stay in the account-wide report.

The digests go out on the same schedule as the weekly report (`schedule_cron`, Monday 8am by default), right after its sync, while `frostwatch serve` is running. Teams without a `slack_webhook_url` get no digest. If one team's webhook fails, the others are still sent, and the failure is logged without the webhook URL.

To check the messages before the first run, or to send them now from the data already synced:

```bash
frostwatch team-digest --dry-run   # print each team's message, send nothing
frostwatch team-digest             # send them now
frostwatch team-digest -a prod     # one account only
```

Webhook URLs are secrets: anyone who has one can post to that channel. Keep `config.yaml` private, or pass the teams through `FROSTWATCH_TEAMS`.

## API

`GET /api/teams?days=30` returns the same data. See the [API reference](api.md#teams).

## Try it

`frostwatch demo` comes with three teams: Data Platform (matched by user), Analytics and Data Science (matched by role). `ENGINEER_BOB` runs as `SYSADMIN`, which no team lists, so his spend shows as Unassigned.
