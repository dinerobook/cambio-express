"""The invited person's side of a store invite.

Mounted at ``/auth`` (``api/main.py``). Rules:
``Auth/Services/invites.py``; the store's side:
``Admin/Controllers/invites.py``.

* ``GET /invites``, ``POST /invites/{id}/accept|decline`` — the
  invites made to the signed-in login (the bell's). ``POST
  /invites/accept-link`` — accept with the email's token while signed
  in. Only the person: a "Sign in as" session may look, never answer.
* ``POST /invites/look-up``, ``POST /invites/join`` — the sign-up
  link, PUBLIC (``tests/Core/test_route_auth.py``) and rate limited.
  The token is the proof; it travels in the body, never in a URL the
  server logs.

Joining makes a store login (no 2FA: ``needs_totp`` covers the
superadmin only) and signs it in the way sign-up does.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Core.RateLimit import limiter as _rate_limiter
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Requests.invites import (
    InviteAcceptResponse, InviteJoinRequest, InviteLookupResponse,
    InviteTokenRequest, MyInviteRow, MyInvitesResponse,
)
from api.Modules.Auth.Requests.login import SignupResponse

router = APIRouter()


def _signed_in_user(db: Session, claims: dict[str, Any]) -> Any:
    from api.Modules.Tenancy.Models import User
    sub = claims.get("sub")
    user = db.get(User, int(sub)) if sub is not None else None
    if user is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    return user


def _only_the_person(claims: dict[str, Any]) -> None:
    if claims.get("impersonated_by") is not None:
        raise HTTPException(
            status_code=403,
            detail="Only the person can answer their own invites.",
        )


def _http(exc: Any) -> HTTPException:
    field = getattr(exc, "field", None)
    if field:
        return HTTPException(
            status_code=exc.status,
            detail={"field": field, "message": exc.message},
        )
    return HTTPException(status_code=exc.status, detail=exc.message)


def _role_name(db: Session, invite: Any) -> str:
    from api.Modules.Tenancy.Models import StoreRole
    if invite.store_role_id is None:
        return ""
    role = db.get(StoreRole, int(invite.store_role_id))
    return str(role.name) if role is not None else ""


def _store_name(db: Session, store_id: int) -> str:
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, int(store_id))
    return str(getattr(store, "name", "") or "")


@router.get("/invites", response_model=MyInvitesResponse)
def my_invites_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MyInvitesResponse:
    """Open invites to the signed-in person's email from stores they
    are not in yet."""
    from api.Modules.Auth.Services.invites import inviter_label, my_invites
    from api.Modules.Tenancy.Models import User
    user = _signed_in_user(db, claims)
    rows = []
    for invite in my_invites(db, user):
        inviter = (
            db.get(User, int(invite.invited_by))
            if invite.invited_by is not None else None
        )
        rows.append(MyInviteRow(
            id=int(invite.id),
            store_name=_store_name(db, int(invite.store_id)),
            role=str(invite.role), role_name=_role_name(db, invite),
            invited_by_name=inviter_label(inviter),
            expires_at=invite.expires_at.isoformat(),
        ))
    return MyInvitesResponse(rows=rows)


@router.post("/invites/{invite_id}/accept", response_model=InviteAcceptResponse)
def accept_invite_route(
    invite_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InviteAcceptResponse:
    """Join the store with the invite's role. The store joins the
    person's list (``/auth/my-stores``); their own store and current
    session are untouched."""
    from api.Core.Audit import audit_operator
    from api.Modules.Auth.Services.invites import InviteError, accept_invite
    _only_the_person(claims)
    user = _signed_in_user(db, claims)
    try:
        invite = accept_invite(db, invite_id, user)
    except InviteError as exc:
        raise _http(exc)
    store_name = _store_name(db, int(invite.store_id))
    role_name = _role_name(db, invite) or "Admin"
    audit_operator(
        db, claims, action="invite_accepted", target_type="user",
        target_id=str(user.id),
        target_label=str(user.full_name or user.username or ""),
        summary=f"Accepted the invite to {invite.email} as {role_name}",
        store_id=int(invite.store_id), actor=user,
    )
    db.commit()
    return InviteAcceptResponse(
        store_id=int(invite.store_id), store_name=store_name,
    )


@router.post("/invites/accept-link", response_model=InviteAcceptResponse)
@_rate_limiter.limit("20/minute;200/day")
def accept_invite_link_route(
    request: Request,
    body: InviteTokenRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InviteAcceptResponse:
    """Accept with the email's link while signed in: the token proves
    the mailbox, and the signed-in login's email must be the invite's
    (403 otherwise). The same result as accepting from the bell."""
    from api.Core.Audit import audit_operator
    from api.Modules.Auth.Services.invites import (
        InviteError, accept_invite_link,
    )
    _only_the_person(claims)
    user = _signed_in_user(db, claims)
    try:
        invite = accept_invite_link(db, body.token, user)
    except InviteError as exc:
        raise _http(exc)
    role_name = _role_name(db, invite) or "Admin"
    audit_operator(
        db, claims, action="invite_accepted", target_type="user",
        target_id=str(user.id),
        target_label=str(user.full_name or user.username or ""),
        summary=f"Accepted the invite to {invite.email} as {role_name}",
        store_id=int(invite.store_id), actor=user,
    )
    db.commit()
    return InviteAcceptResponse(
        store_id=int(invite.store_id),
        store_name=_store_name(db, int(invite.store_id)),
    )


@router.post("/invites/{invite_id}/decline", response_model=OkResponse)
def decline_invite_route(
    invite_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    from api.Core.Audit import audit_operator
    from api.Modules.Auth.Services.invites import InviteError, decline_invite
    _only_the_person(claims)
    user = _signed_in_user(db, claims)
    try:
        invite = decline_invite(db, invite_id, user)
    except InviteError as exc:
        raise _http(exc)
    audit_operator(
        db, claims, action="invite_declined", target_type="invite",
        target_id=str(invite.id), target_label=str(invite.email),
        summary=f"Declined the invite to {invite.email}",
        store_id=int(invite.store_id), actor=user,
    )
    db.commit()
    return OkResponse(ok=True)


@router.post("/invites/look-up", response_model=InviteLookupResponse)
@_rate_limiter.limit("20/minute;200/day")
def look_up_invite_route(
    request: Request,
    body: InviteTokenRequest,
    db: Session = Depends(get_db),
) -> InviteLookupResponse:
    """What a sign-up link is for. An unknown token is a 404 (nothing
    about any store or email leaks without the token)."""
    from api.Modules.Auth.Services.invites import (
        invite_by_token, live_login_for_email, status_of,
    )
    invite = invite_by_token(db, body.token)
    if invite is None:
        raise HTTPException(
            status_code=404, detail="This invite link is not valid.",
        )
    from api.Modules.Auth.Services.invites import invite_record
    record = invite_record(db, invite) if status_of(invite) == "pending" else None
    return InviteLookupResponse(
        status=status_of(invite),
        store_name=_store_name(db, int(invite.store_id)),
        role=str(invite.role), role_name=_role_name(db, invite),
        email=str(invite.email),
        has_login=live_login_for_email(db, str(invite.email)) is not None,
        full_name=str(record.name or "") if record is not None else "",
        phone=str(record.phone or "") if record is not None else "",
        address_line1=(
            str(record.address_line1 or "") if record is not None else ""
        ),
        address_line2=(
            str(record.address_line2 or "") if record is not None else ""
        ),
        city=str(record.city or "") if record is not None else "",
        state=str(record.state or "") if record is not None else "",
        zip_code=str(record.zip_code or "") if record is not None else "",
    )


@router.post("/invites/join", response_model=SignupResponse, status_code=201)
@_rate_limiter.limit("5/hour;20/day")
def join_route(
    request: Request,
    body: InviteJoinRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> SignupResponse:
    """The sign-up link: make the person's login in the inviting store
    with the invite's role, then sign it in (the way ``/auth/signup``
    does)."""
    from api.Core.Audit import audit_operator
    from api.Modules.Auth.Services.login import permissions_for
    from api.Modules.Auth.Controllers import (
        _client_ip_address, _client_user_agent, _set_access_token_cookie,
        _set_refresh_token_cookie,
    )
    from api.Modules.Auth.Services.invites import (
        InviteError, join_with_new_login,
    )
    from api.Modules.Auth.Services.jwt_issuer import (
        DEFAULT_ACCESS_TOKEN_TTL_SECONDS, JWTIssuer, issue_access_token,
    )
    from api.Modules.Auth.Services.refresh import (
        DEFAULT_REFRESH_TOKEN_TTL_SECONDS, issue as _issue_refresh,
    )
    if body.password != body.confirm_password:
        raise HTTPException(
            status_code=422,
            detail={"field": "confirm_password",
                    "message": "The passwords don't match."},
        )
    try:
        invite, user = join_with_new_login(
            db, body.token, full_name=body.full_name, phone=body.phone,
            password=body.password, address=body.address,
            address_line2=body.address_line2, city=body.city,
            state=body.state, zip_code=body.zip_code,
        )
    except InviteError as exc:
        raise _http(exc)
    store_id = int(invite.store_id)
    audit_operator(
        db, {}, action="invite_accepted", target_type="user",
        target_id=str(user.id),
        target_label=str(user.full_name or user.username or ""),
        summary=(
            f"Made a login from the invite to {invite.email} as "
            f"{_role_name(db, invite) or 'Admin'}"
        ),
        store_id=store_id, actor=user,
    )
    db.commit()

    perms = permissions_for(
        str(user.role), db, store_id=store_id, user_id=int(user.id),
    )
    issued_rt = _issue_refresh(
        db, user_id=int(user.id),
        user_agent=_client_user_agent(request),
        ip_address=_client_ip_address(request),
    )
    token = issue_access_token(JWTIssuer(
        sub=int(user.id), role=str(user.role), store_id=store_id,
        permissions=perms, full_name=str(user.full_name or ""),
        username=str(user.username), session_id=issued_rt.session_id,
    ))
    _set_access_token_cookie(response, token)
    db.commit()
    _set_refresh_token_cookie(
        response, issued_rt.jti,
        max_age_seconds=DEFAULT_REFRESH_TOKEN_TTL_SECONDS,
    )
    return SignupResponse(
        access_token=token, expires_in=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        user_id=int(user.id), username=str(user.username),
        full_name=str(user.full_name or ""), role=str(user.role),
        store_id=store_id, permissions=perms,
    )
