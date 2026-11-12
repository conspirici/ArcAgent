# config/

Credential files referenced by `.env`. Everything in this directory except
this README is gitignored and excluded from Docker images. `docker-compose.yml`
mounts the directory into the containers at `/app/config`.

| File | Env var | Used for |
|---|---|---|
| `firebase-service-account.json` | `FIREBASE_SERVICE_ACCOUNT_JSON` | Verifying Firebase ID tokens (API auth) |
| `client_secret_*.json` | `GMAIL_CLIENT_SECRET_JSON` | Gmail/Calendar/Drive OAuth client |
| `gmail_token.json` | `GMAIL_TOKEN_JSON` | Legacy Gmail token fallback (rewritten on refresh) |
| `<gcp-service-account>.json` | `GOOGLE_SERVICE_ACCOUNT_JSON` | Google Sheets CRM export |

On the server, copy these over out-of-band (e.g. `scp`) and `chmod 600` them.
Never commit them. If one ever lands in git, revoke and reissue the key;
deleting the file does not remove it from history.
