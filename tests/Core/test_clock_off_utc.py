"""Unix timestamps on a computer that is not on UTC.

Stored datetimes are naive UTC (``utc_now()``), and Python's
``datetime.timestamp()`` reads a naive value as the computer's LOCAL
time. Render runs on UTC, so production never saw it; on a computer
in Austin every passkey challenge token carried an ``iat`` six hours
in the future and PyJWT refused it ("The token is not yet valid").
``utc_timestamp`` (api/Core/Clock.py) reads naive as UTC.

The checks run in a child process started on Austin's zone (``TZ``
is read at interpreter start on Linux and by the Windows C runtime),
and the child first proves the zone took hold.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 2026-10-10 02:30:00 UTC.
_SCRIPT = r'''
import base64, hashlib, hmac, time
from datetime import datetime, timezone

moment = datetime(2026, 10, 10, 2, 30)
assert moment.timestamp() != 1791599400, "the child is not off UTC"

from api.Core.Clock import utc_timestamp
assert utc_timestamp(moment) == 1791599400
assert utc_timestamp(moment.replace(tzinfo=timezone.utc)) == 1791599400

from api.Modules.TimeClock.Services import passkey
for issue, decode in (
    (passkey.issue_register_token, passkey.decode_register_token),
    (passkey.issue_assert_token, passkey.decode_assert_token),
):
    claims = decode(issue(store_id=1, store_employee_id=2, challenge_b64="abc"))
    assert abs(claims["iat"] - time.time()) < 60, claims
    assert claims["exp"] > claims["iat"]

from api.Modules.Auth.Services import jwt_issuer
claims = jwt_issuer.decode_pending_2fa_token(jwt_issuer.issue_pending_2fa_token(1))
assert abs(claims["iat"] - time.time()) < 60, claims

from api.Modules.Webhooks.Services.resend import verify_resend_signature
secret = "whsec_" + base64.b64encode(b"k" * 24).decode()
ts = str(int(time.time()))
body = b'{"type":"email.bounced"}'
sig = base64.b64encode(hmac.new(
    b"k" * 24, f"msg_1.{ts}.".encode() + body, hashlib.sha256,
).digest()).decode()
assert verify_resend_signature(secret, "msg_1", ts, f"v1,{sig}", body)
print("ok")
'''


def test_tokens_and_webhook_window_hold_on_austin_time():
    env = {
        **os.environ,
        "TZ": "CST6CDT",
        "DATABASE_URL": "sqlite:///:memory:",
        "PYTHONPATH": str(ROOT),
    }
    res = subprocess.run(
        [sys.executable, "-c", _SCRIPT], cwd=ROOT, env=env,
        capture_output=True, text=True, timeout=120,
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().endswith("ok")
