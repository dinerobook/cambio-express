# Deployment guide

This file used to describe the very first upload of the app by hand. The
app has been live for a long time and none of those steps apply any more.

| You want to… | Read |
|---|---|
| Deploy, roll back, rotate a secret, handle an incident | [`docs/architecture/deployment.md`](docs/architecture/deployment.md) |
| Rebuild the Render service or database after a loss | [`RECOVERY.md`](RECOVERY.md) |
| Run the app on your own computer | [`README.md`](README.md) → "Quick start" |
| See what is still open before a wider launch | [`BACKLOG.md`](BACKLOG.md) → "Before going live" |

In one line: a merge to `main` on `dinerobook/cambio-express` deploys the
`dinerobook` service on Render, live at `https://www.dinerobook.com`.
