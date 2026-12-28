# Securing a FrostWatch install

The FrostWatch web UI and API show your Snowflake spend, users and query text. They can also change settings, such as where alerts and digests are sent. Anyone who can reach the server can do all of that unless you set an **access token**.

## Quick rule

- **Only on your laptop** (`frostwatch serve`, the default since 0.6): it listens on `127.0.0.1`, so nothing else on the network can reach it. A token is optional.
- **On a server, in Docker, or with `--host 0.0.0.0`**: set `auth_token`. FrostWatch prints a warning at startup if you don't.

## Set an access token

Generate a random token:

```bash
frostwatch token
```

Put it in `config.yaml`:

```yaml
auth_token: "paste-the-generated-token-here"
```

or pass it as an environment variable, which suits Docker and Kubernetes:

```bash
export FROSTWATCH_AUTH_TOKEN="paste-the-generated-token-here"
```

The token must be at least 16 characters. Restart FrostWatch after setting or changing it.

With a token set:

- **The browser UI** asks for the token once. The browser then keeps a session cookie for 30 days. The cookie is HttpOnly and SameSite=Strict, and it is marked Secure over HTTPS. It holds a signature of the token, not the token itself. Use **Sign out** at the bottom of the sidebar to end the session.
- **Scripts and CI** send the token as a bearer header:

  ```bash
  curl -H "Authorization: Bearer $FROSTWATCH_AUTH_TOKEN" http://frostwatch:8000/api/dashboard
  ```

- **Changing the token** signs out every browser.
- **Sign-in attempts** are limited to 10 a minute per IP address.

These paths stay open without a token: `GET /api/health` (for container health checks) and the sign-in endpoints under `/api/auth/`. Everything else under `/api`, including the API docs at `/api/docs`, needs the token.

There is one token for the whole install, shared by everyone who uses it. For per-person logins or SSO, put FrostWatch behind your company's login proxy, such as oauth2-proxy, Cloudflare Access, Google IAP or your ingress controller's auth. Keep a token set as well.

## Read-only viewer mode

Turn on read-only mode when people should see the dashboards but not change anything from the browser:

```yaml
read_only: true
```

Or set `FROSTWATCH_READ_ONLY=true`, or start with `frostwatch serve --read-only`.

In read-only mode the API refuses every `POST`, `PUT`, `PATCH` and `DELETE` under `/api` with `403`, except signing in and out. That turns off:

| Action | Why it is locked |
| --- | --- |
| Saving settings and testing connections | Changes the install's config |
| Sync now (one account or all) | Runs queries on Snowflake, which uses credits |
| Run the scheduled report now | Sends Slack and email messages |
| Generate a report, run the savings advisor, explain in plain English, query rewrites | Can call your LLM provider, which can cost money |
| Uploading a dbt manifest, syncing dbt Cloud | Changes stored data |

Every page still loads, with the same data. The UI shows a **Read-only** badge and disables the buttons above. The scheduler keeps syncing and sending digests on its own schedule.

The setting lives only in `config.yaml` or the environment. The settings API does not accept it, so nobody can turn it off from the browser. To change anything, edit `config.yaml` and restart FrostWatch.

Read-only mode is not a login. It applies to everyone who can open the install, so keep an access token set as well when FrostWatch is reachable beyond localhost. `frostwatch demo --read-only` is handy for a public demo.

## Other good practice

- Serve FrostWatch over HTTPS, for example behind a reverse proxy, whenever it is reachable beyond one machine. Otherwise the token and your data cross the network in plain text.
- Use a Snowflake user with read-only access to `SNOWFLAKE.ACCOUNT_USAGE`. FrostWatch never writes to Snowflake. See [Installation](installation.md#snowflake-permissions).
- Protect `config.yaml` with `chmod 600`. It holds your Snowflake, LLM and SMTP credentials, and the access token.
- Report vulnerabilities privately, as described in the repository's `SECURITY.md`.
