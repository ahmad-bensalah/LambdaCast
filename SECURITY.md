# Security

## Reporting a problem

Please report security issues privately through GitHub's
**Security → Report a vulnerability** on this repository, not in a public issue.

## Secrets

No credentials are stored in this repository. Each service reads them from a
git-ignored file:

| File | Used by |
|---|---|
| `platform/.env` | Gateway, grabber and PostgreSQL (template: `platform/.env.example`) |
| `platform/.env.isolarcloud` | iSolarCloud OAuth bridge |
| `platform/data/isolarcloud_token.json` | OAuth token written by the bridge at runtime |
| `agent/.env` | Agent (template: `agent/.env.example`) |

Before exposing the platform beyond your machine, set strong values for
`PG_PASSWORD`, `SUNALYZER_SECRET_KEY`, `SUNALYZER_ADMIN_PASSWORD`,
`MCP_SERVICE_TOKEN` and `INTERNAL_TOKEN`, and change the read-only database
user's password set in `platform/v2/database/schema.sql`.
