# DineroBook — Secrets Audit

> Audit run: 2026-05-12. Checked against the code again: 2026-12-21
> (the repository is public now; Flask is gone).
> Audience: anyone reviewing the repo for accidentally-committed
> secrets, or evaluating "Before going live" gate from BACKLOG.md.

## Scope

This audit covers the **public Git history** of the
`cambio-express` repository. Goal: confirm no real production
credentials (Stripe live keys, SMTP passwords, JWT secrets, OAuth
tokens, etc.) have been committed, and document the few
known-default fallback values + the prod safety gates that
protect against them.

## Audit run — what was scanned

* All tracked files (`git ls-files`).
* All file types — Python, TypeScript, HTML, YAML, JSON, Markdown.
* Patterns scanned:
  - Stripe live keys: `sk_live_*`, `pk_live_*`, `whsec_live_*`
  - AWS access keys: `AKIA*`
  - Bearer tokens with high entropy: `Bearer [a-zA-Z0-9_-]{20+}`
  - Generic high-entropy secrets: `api_key|secret = "[a-zA-Z0-9]{16+}"`
  - Hardcoded password literals (matched against known defaults)
  - Anything that looks like a JWT signature (3 base64 segments)

## Findings

### ✅ No live production credentials committed

* Stripe `sk_live_` / `pk_live_` / `whsec_*` never appear except
  in comments, docstrings, and test fixtures using stub strings
  (`"sk_live_real"`, `"sk_live_x"`).
* AWS keys: zero matches.
* High-entropy hardcoded secrets: zero matches.
* JWT secrets: only `SECRET_KEY` env var; no hardcoded HS256 key.

All real secrets are sourced from environment variables (see
`render.yaml` — every `sync: false` value gets entered in the
Render dashboard, never committed).

### ⚠️ Known default values (for development only)

Everyone can read these in the repo, so production must never depend on
them:

| Default | Where | Set instead | When production runs without it |
|---|---|---|---|
| Signing secret for sign-in tokens | `api/Core/Config/settings.py` | `SECRET_KEY` (Render generates it) or `AUTH_JWT_SECRET` | CRITICAL log at boot (`warn_default_signing_secret`). It does **not** refuse to boot, so look for the line after changing the environment. |
| First superadmin password | `api/Core/Boot.py` `init_db()` | `SUPERADMIN_PASSWORD` | CRITICAL log at boot (`warn_default_seed_passwords`). |

`SUPERADMIN_PASSWORD` is read once, when the database has no superadmin.
Changing it afterwards does not change the login's password; the person
changes that in the app, or `python -m scripts.reset_superadmin` does.
`ADMIN_PASSWORD` creates no login any more; only the boot warning reads
it.

### ⚠️ render.yaml still holds first-boot values

`render.yaml` gives `SUPERADMIN_PASSWORD` and `ADMIN_PASSWORD` a value in
the file, meant only for the very first boot. The boot warning does not
fire for them, because the variables are set. Still to do:

1. Make sure the live superadmin's password was changed since the first
   boot.
2. Change both to `sync: false` in `render.yaml`, so Render keeps the
   value and the repo has none.

## Recurring audit checklist

When reviewing a PR that touches secrets management:

* [ ] Any new `os.environ.get("KEY", "literal-default")` — confirm
  the literal is safe to ship (low-entropy placeholder, NOT a
  real credential). If the default is sensitive, gate behind the
  same `APP_BASE_URL` HTTPS check `api/Core/Boot.py` uses.
* [ ] No `sk_live_*` / `pk_live_*` / `whsec_*` strings in the
  diff (test fixtures using stubs like `sk_live_x` are fine).
* [ ] No `Bearer <real-token>` in test fixtures or docs.
* [ ] If render.yaml adds an env var, default it to `sync: false`
  unless it's truly public (e.g. `PYTHON_VERSION`).
* [ ] If the diff adds a new model field that stores a
  credential or token (API key, refresh token, etc.), confirm
  it's stored encrypted or hashed — never plaintext. See
  `User.totp_secret` for the trust-boundary rationale; same
  reasoning applies to any new secret column.

## Sign-off

No real key was found in the 2026-05 audit. The two steps under
"render.yaml still holds first-boot values" are the only open part.
