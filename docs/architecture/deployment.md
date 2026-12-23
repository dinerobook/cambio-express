# DineroBook — Deployment Runbook

> Last updated: 2026-12-21
> Audience: anyone deploying to Render, rotating secrets, doing a
> trial restore, or debugging a prod incident.

DineroBook deploys to **Render** as a single web service (`dinerobook`)
backed by a managed Postgres (`dinerobook-db`). Every push to `main`
auto-deploys via `render.yaml`. The legacy `cashnet` service and
`cambio-db` are decommissioned — never reference them.

## 0. Repos, services, domains

| What | Where |
|---|---|
| Repo | `dinerobook/cambio-express` (GitHub) |
| Render service | `dinerobook` (web, Python) |
| Render DB | `dinerobook-db` (Postgres, plan `starter`; never `free`: Render deletes a free database after 90 days) |
| Production URL | `https://www.dinerobook.com` (`https://dinerobook.com` answers 301 to it) |
| Render-internal URL | `https://dinerobook.onrender.com` (no longer canonical; keep for emergencies) |
| Deploy trigger | `git push origin main` → Render reads `render.yaml` → builds + restarts |
| Build script | `scripts/build.sh` — installs Python deps, installs Node via `nodeenv`, builds SPA bundle |
| Boot command | `gunicorn asgi:asgi_app -k uvicorn.workers.UvicornWorker --workers 2 --timeout 120` |
| Gunicorn settings | `gunicorn.conf.py` (loaded by gunicorn itself): each worker is replaced after ~1,000 requests so memory never creeps. `GUNICORN_MAX_REQUESTS` / `GUNICORN_MAX_REQUESTS_JITTER` env vars change it, 0 turns it off. Each worker uses about 210–250 MB, so two workers need more than a 512 MB instance gives. |

## 1. First-time setup checklist

You **only do this once** when standing up a fresh environment. For
every-deploy work, jump to §2.

### a) Render dashboard

1. **Create the database first.** Render → New → Postgres. Region
   matching the web service. Plan `starter` or above, never `free`.
   - Database name: `dinerobook`
   - User: `dinerobook`
   - Region: same as web service
2. **Blueprint deploy the web service.** Render → New → Blueprint
   → select this repo. `render.yaml` declares the `dinerobook`
   service and binds `DATABASE_URL` to `dinerobook-db`.
   - **Don't** create the service manually; let Render's
     blueprint render fill in env vars from `render.yaml`.
3. **Wire the custom domain.** Settings → Custom Domains →
   `dinerobook.com`. Add the `A` / `CNAME` records Render gives
   you to your DNS provider (Cloudflare in our case). Issue +
   verify the Let's Encrypt cert.
4. **Set the secrets that `render.yaml` marks `sync: false`.**
   These are intentionally NOT in the repo. Render → service →
   Environment → add each by hand:

   | Key | Where to find it |
   |---|---|
   | `STRIPE_SECRET_KEY` | Stripe → Developers → API keys → Secret key. Starts `sk_test_` in test mode, `sk_live_` in live. |
   | `STRIPE_PUBLISHABLE_KEY` | Same Stripe page, Publishable key. Must pair with the matching secret (`pk_test_` ↔ `sk_test_`). |
   | `STRIPE_WEBHOOK_SECRET` | Stripe → Webhooks → your endpoint → Signing secret. Starts `whsec_`. |
   | `STRIPE_BASIC_PRICE_ID` / `STRIPE_PRO_PRICE_ID` | Stripe → Products → Basic or Pro → Pricing → copy the price ID. Starts `price_`. |
   | `STRIPE_BASIC_YEARLY_PRICE_ID` / `STRIPE_PRO_YEARLY_PRICE_ID` | Same flow, "add additional price → yearly". Optional — leave blank to hide the yearly toggle on `/subscribe`. |
   | `SMTP_HOST` / `SMTP_USER` / `SMTP_PASS` / `SMTP_FROM` | Gmail SMTP is the quickest option: `smtp.gmail.com`, your address, a 16-char App Password (NOT your login), and the same address as From. |
   | `SENTRY_DSN` (optional) | Sentry → Settings → Projects → DSN. Leave blank to disable (no-op import). |
   | `RESEND_API_KEY` / `RESEND_WEBHOOK_SECRET` (optional) | Alternative transactional-email vendor. Either Resend OR SMTP — having both wired is fine but only one path fires per email. |

5. **First deploy.** Push `main` (or click "Manual Deploy" in
   Render). Watch the build log; failures here are usually:
   - **`scripts/build.sh` fails** → check the Node version. The
     script pins via `nodeenv`; if upstream Node changed a major
     line, bump the version in `scripts/build.sh`.
   - **`alembic upgrade head` refuses to run** → two migration heads
     on `main`; see [`migrations.md`](migrations.md) "One head, always".
6. **The first login.** On an empty database the first boot creates one
   login, `superadmin`, with the password in `SUPERADMIN_PASSWORD`. Set
   that variable to a strong random value in the Render dashboard
   **before** the first boot. It is read only when no superadmin exists;
   changing it later changes nothing. If the login was ever created with
   a value written in this repo, reset it on the Render shell with
   `python -m scripts.reset_superadmin`. No store login is created.
7. **Stripe webhook endpoint.** Stripe → Webhooks → Add endpoint
   → `https://www.dinerobook.com/webhooks/stripe`. Keep the `www`: the
   address without it answers 301, and Stripe counts a redirect as a
   failed delivery. Subscribe to the five events the app handles:
     - `checkout.session.completed`
     - `customer.subscription.updated`
     - `customer.subscription.deleted`
     - `financial_connections.account.refreshed_transactions`
       (new bank rows arrive without pressing Sync)
     - `financial_connections.account.refreshed_balance`
       (each account's daily balance is saved the same minute; without
       it, the next bank sync saves it)
   Copy the signing secret into `STRIPE_WEBHOOK_SECRET` (step 4)
   and re-deploy if it changed.
8. **Resend webhook endpoint (optional).** Resend → Webhooks →
   `https://www.dinerobook.com/webhooks/resend`. Subscribe to
   `email.delivered`, `email.bounced`, `email.complained`.
   Copy the signing secret to `RESEND_WEBHOOK_SECRET`.

## 2. Routine deploy

A normal feature deploy:

```bash
git checkout main
git pull --ff-only
# (Branch + PR work happens off-platform; merge the green PR.)
# Render auto-deploys on push to main.
```

Watch the Render → Events tab. A green deploy shows the build log
ending with `==> Your service is live 🎉`. If it shows yellow
(degraded), grep the runtime logs for the error.

### Roll back

First look at what the bad deploys brought:

- **No file under `alembic/versions/`:** Render → service → Manual
  Deploy → pick the last good deploy. One click, no Git revert.
- **A migration came with them:** do **not** roll back. The database
  already carries the new revision, the older code does not know it, and
  the boot stops at "Can't locate revision". Ship a fix instead: a PR
  that reverts the code but **keeps the migration file**. Migrations
  here are additive, so the reverted code runs on the newer schema.

## 3. Secrets rotation

* **Stripe live mode swap** (test → live):
  1. Verify the `dinerobook` Stripe account is in **Live mode**
     in the dashboard (top-right toggle).
  2. Pull live values for the five `STRIPE_*` env vars (step 4 in
     §1) and update them in Render → Environment.
  3. Add a webhook in **Live mode** Stripe → Developers →
     Webhooks → `https://www.dinerobook.com/webhooks/stripe`. Copy
     its signing secret into `STRIPE_WEBHOOK_SECRET`.
  4. Restart the service (env-var change → auto-restart).
  5. In Stripe → Webhooks, check that the endpoint's latest deliveries
     answered 200.
  6. Test the round-trip: take a fresh test Store off-trial,
     pick a plan at `/subscribe`, run a real card through, watch
     `/superadmin/stores` (Customers → Stores) show the new `plan` =
     `basic` or `pro`.

* **SECRET_KEY**: don't rotate unless compromised. Rotating
  invalidates every active session (logs everyone out) AND every
  password-reset token in flight. If you must:
  1. Generate a new value (`python -c "import secrets;
     print(secrets.token_urlsafe(48))"`).
  2. Render → Environment → replace `SECRET_KEY`.
  3. Restart. Announce the forced re-login to all stores.

* **SMTP creds**: swap any time. No data dependency. New mail
  sends use the new creds on next request; in-flight resets
  remain valid (token lifetime is 1 hour and the token itself
  isn't tied to SMTP).

* **WEBAUTHN_RP_ID**: **don't rotate**. Passkeys are
  cryptographically bound to the rpId active at registration
  time. Changing this invalidates every existing passkey. If
  it's truly necessary (domain change), warn users in advance
  and provision a TOTP fallback before flipping.

## 4. Database

### Schema migrations

Alembic only: `init_db()` runs `alembic upgrade head` at every boot, so
a merged revision is applied by the next deploy. Before merging a branch
with a revision, check there is one head on branch + `main`
([`migrations.md`](migrations.md)).

### Backups

Render's managed Postgres takes daily snapshots automatically
(retention varies by plan). Verify via Render → Database →
Backups. **Before paid launch:**

1. Confirm snapshots are enabled on the current plan.
2. **Do a trial restore at least once.** Render → Database →
   Backups → restore to a new staging DB. Bring up a staging
   service pointed at it, log in, confirm the seeded data + a
   real transfer round-trip.
3. If restoring fails, escalate to Render support BEFORE going
   live. A backup you've never restored from is not a backup.

### Data-retention purge

```bash
python -m scripts.purge_expired_stores
```

`render.yaml` declares it as the daily cron
`dinerobook-data-retention-purge` (03:15 UTC). It first starts the
180-day clock for trials that ended without a subscription, then deletes
the stores whose clock has run out, table by table
(`_STORE_OWNED_MODELS`). `dinerobook-daily-summary` is the second cron.
**Both are suspended by hand in the Render dashboard** (as of
2026-12-21), so no clock starts and nothing is deleted until they are
resumed.

## 5. Incident playbook

| Symptom | First check | Likely fix |
|---|---|---|
| `502 Bad Gateway` from Render | Render → Logs → look for `WORKER TIMEOUT` | Restart the service. If it recurs, increase `--timeout 120` in the start command (already set). |
| `502` right after a deploy, log says "Multiple head revisions" | `alembic heads` on `main` | Two PRs each added a migration. Merge a revision that joins them (as #1167 did). |
| `500` on every page | Sentry → most recent issue | Almost always a missed env var or a DB-schema drift after a release. |
| `503` when connecting a bank | Render → Environment | Either `STRIPE_SECRET_KEY` or `STRIPE_PUBLISHABLE_KEY` is missing/wrong. |
| Stripe webhook → no plan change | Stripe → Webhooks → Recent deliveries → 4xx/5xx? | 301: the endpoint is missing the `www`. 400: `STRIPE_WEBHOOK_SECRET` is stale after a webhook rotation. Copy the current signing secret from Stripe and re-deploy. |
| 429 when signing in | Logs show the limit and the address | Someone is trying too often from one address. A false alarm (a shared address): raise that route's `@_rate_limiter.limit(...)`; the limiter is `api/Core/RateLimit.py`. |
| The superadmin cannot sign in | Lost password or 2FA | `python -m scripts.reset_superadmin` on the Render shell; add `--reset-2fa` when the recovery codes are lost too. |

### When you don't know what changed

1. Render → Events → see the most recent deploy + its commit
   SHA.
2. `git log <prev-sha>..<deploy-sha>` shows what just shipped.
3. Sentry → filter by `release` if release tracking is set, OR
   filter by "first seen" within the deploy window.
4. If the change is small and clearly the trigger → roll back
   as §2 "Roll back" says (not when it carried a migration). DON'T edit prod
   files directly.

## 6. Pre-launch checklist (canonical copy)

The list lives in one place: [`BACKLOG.md`](../../BACKLOG.md) "Before
going live". It is not copied here, because the copy went stale.

## 7. Local prod-parity dev

```bash
uvicorn asgi:asgi_app --reload --port 5000
```

This is the same entry point production runs. See
[`api/CLAUDE.md`](../../api/CLAUDE.md) "Running locally".

## 8. Doc maintenance contract

Update this doc when you:

* Change `render.yaml` env-var layout
* Rotate any service (Sentry, Resend, Stripe) at the
  infrastructure level
* Change the boot command in `render.yaml`
* Hit a new incident class — add a row to §5

An out-of-date runbook is worse than no runbook. Keep this
honest.
