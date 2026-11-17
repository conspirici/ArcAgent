# Deployment

Production runs as:

- **Web:** `web/` on Vercel.
- **Backend:** Docker Compose (`compose.prod.yml`) on an Oracle Cloud Ampere A1 VM (arm64, 2 OCPU / 12 GB), behind Caddy and Cloudflare.

```
Browser ──► Vercel (Next.js) ──fetch / WebSocket──► Cloudflare ──► Caddy :443 ──► api (uvicorn ×2)
                                                                                     │
                     ┌──────────── Redis (queues, run state, logs, pub/sub) ◄────────┤
                     ▼                                                                │
     worker (queue: default) · worker-browser (queue: browser, Chromium) · beat       │
                     │                                                                │
                     └──────────────────────► Postgres ◄──────────────────────────────┘
                                                 │
                                    backup ──► OCI Object Storage (nightly)
```

| Service | Image | Role |
|---|---|---|
| `api` | `arcagent-api` | FastAPI, 2 uvicorn workers. Every piece of shared state is in Redis, so running several workers is safe. |
| `worker` | `arcagent-api` | Celery `default` queue: orchestration, email, CRM, calendar and deliverables. |
| `worker-browser` | `arcagent-browser` | Celery `browser` queue: Competitor Intelligence scrapes and retries. This is the only image with Playwright and Chromium. |
| `beat` | `arcagent-api` | Celery scheduler (daily orchestration, watchers, weekly monitor). |
| `migrate` | `arcagent-api` | One-off `alembic upgrade head` before the app starts, on every deploy. |
| `postgres`, `redis` | official | Data and queues. Not published on the host. |
| `caddy` | `caddy:2-alpine` | TLS termination with a Cloudflare Origin Certificate; reverse proxy to `api`. |
| `backup` | built from `deploy/backup` | Nightly `pg_dump`, uploaded to OCI Object Storage. |

CI/CD (`.github/workflows/`):

- `ci.yml` runs on every pull request: ruff, Alembic migrations against a real Postgres, pytest, the Next.js build, and native arm64 builds of both images.
- `deploy.yml` runs on every push to `main`. It runs CI, builds both images on an `ubuntu-24.04-arm` runner, pushes them to GHCR tagged `<sha>` and `main`, then SSHes to the VM and runs `deploy/deploy.sh`.

---

## One-time VM setup

1. **Install Docker** (Ubuntu 24.04 arm64):
   ```bash
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker $USER   # log out and back in
   ```
2. **Firewall.** Allow only 80/443 from Cloudflare (and 22 from your own IP) in the OCI security list. Ubuntu images on OCI also ship iptables rules, so open 80/443 there as well:
   ```bash
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp -m multiport --dports 80,443 -j ACCEPT
   sudo netfilter-persistent save
   ```
3. **Check out the repo** at `/opt/arcagent`. A read-only deploy key is enough; the workflow only runs `git fetch` and `git checkout`.
   ```bash
   sudo mkdir -p /opt/arcagent && sudo chown $USER /opt/arcagent
   git clone git@github.com:conspirici/ArcAgent.git /opt/arcagent
   ```
4. **Secrets** (never committed):
   - `/opt/arcagent/.env`: copy `.env.example` and fill it in. Production needs at least `POSTGRES_PASSWORD`, `API_DOMAIN`, `PUBLIC_API_URL`, `PUBLIC_WEB_URL`, `ALLOWED_EMAILS` or `ALLOWED_EMAIL_DOMAINS`, `GROQ_API_KEY` and the Firebase settings.
   - `/opt/arcagent/config/`: credential JSON files. The containers run as uid 10001, and the Gmail token is rewritten on refresh:
     ```bash
     sudo chown -R 10001:10001 /opt/arcagent/config
     ```
5. **TLS:**
   1. In Cloudflare → SSL/TLS, set the mode to **Full (strict)**.
   2. Under Origin Server, create an Origin Certificate for `api.<domain>`.
   3. Save it as `deploy/caddy/certs/origin.pem` and `origin.key` (gitignored).
   4. Add a proxied (orange cloud) DNS record for `api.<domain>` pointing at the VM.
6. **Google OAuth:** add `https://api.<domain>/auth/google/callback` as an authorized redirect URI on the OAuth client.
7. **First start:**
   ```bash
   cd /opt/arcagent
   echo "$GHCR_PAT" | docker login ghcr.io -u <github-user> --password-stdin   # only if packages are private
   IMAGE_TAG=main bash deploy/deploy.sh
   curl https://api.<domain>/health
   ```
   Then call `GET /api/health/browser` once while signed in. It renders a page in a real Chromium on the browser worker, which proves the arm64 browser works and that the `browser` queue is being consumed.

> **Existing data volume:** `compose.prod.yml` sets the project name to `arcagent`, so volumes are named `arcagent_postgres_data` and so on. If a stack was started earlier from a directory with a different name, check `docker volume ls` first and migrate the data (backup, then restore) before the first deploy.

## GitHub configuration (for `deploy.yml`)

Under Settings → Secrets and variables → Actions:

| Name | Kind | Value |
|---|---|---|
| `DEPLOY_HOST` | secret | VM public IP or hostname |
| `DEPLOY_USER` | secret | SSH user (e.g. `ubuntu`) |
| `DEPLOY_SSH_KEY` | secret | Private ed25519 key whose public half is in that user's `authorized_keys` |
| `DEPLOY_KNOWN_HOSTS` | secret | Output of `ssh-keyscan <host>` (pins the host key) |
| `API_DOMAIN` | variable | `api.<domain>`, used for the post-deploy health check |
| `DEPLOY_PATH` | variable | Optional; defaults to `/opt/arcagent` |

Create an environment named `production` (Settings → Environments) if you want deploys to need an approval.

Each deploy logs in to GHCR with the job's short-lived `GITHUB_TOKEN`, passed over stdin, and logs out again, so no registry credential stays on the VM. Making the two packages public removes the login step entirely.

## Routine operations

```bash
cd /opt/arcagent
C="docker compose -f compose.prod.yml"

$C ps                                  # status
$C logs -f api worker-browser          # logs
IMAGE_TAG=<older-sha> bash deploy/deploy.sh   # roll back to an older image
$C exec backup backup.sh once          # take a backup now
$C run --rm migrate alembic -c db/alembic.ini current   # schema version
```

**Scaling scrapes.** Concurrency comes from `.env`, not from adding containers:
- `MAX_CONCURRENT_RENDERS` (default 2) caps live Chromium instances across every process, through a Redis semaphore.
- `MAX_CONCURRENT_EXTRACTIONS` (default 8) caps products in flight per run.
- `GROQ_MAX_CALLS_PER_MINUTE` is one budget shared by all processes.

## Backups and restore

The `backup` service runs `pg_dump --format=custom` daily at `BACKUP_TIME` (UTC):
- It verifies each archive with `pg_restore --list`.
- It keeps `BACKUP_KEEP_LOCAL_DAYS` days of dumps in `./backups`.
- It uploads each dump to `s3://$OCI_BACKUP_BUCKET/postgres/` through OCI's S3-compatible endpoint.

OCI setup:
1. Create a private bucket (e.g. `arcagent-backups`).
2. Create a **Customer Secret Key** (Profile → Customer secret keys). Its access key and secret go into `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`.
3. Set `OCI_S3_ENDPOINT=https://<namespace>.compat.objectstorage.<region>.oraclecloud.com` and `OCI_S3_REGION=<region>`.
4. Add a **lifecycle rule** on the bucket that deletes objects under `postgres/` after, say, 30 days. That handles remote retention.

To restore (this **overwrites** the database):
```bash
$C stop api worker worker-browser beat
$C exec backup backup.sh restore arcagent-20261117T023000Z.dump   # a local file or an object key
$C up -d
```

Test a restore occasionally, for example into a scratch database or VM. A backup that has never been restored is unproven.
