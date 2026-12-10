"""Authentication flows: login, rotation, reuse detection, reset and invitations."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.auth.enums import RoleName
from app.business.models import SalesRepresentative
from tests.conftest import TEST_PASSWORD, auth_headers, make_user


@pytest.mark.asyncio
async def test_signup_is_always_retailer_and_login_works(client, session, seeded):
    signup = await client.post(
        "/api/v1/auth/signup",
        json={
            "email": "shop@example.com",
            "password": TEST_PASSWORD,
            "full_name": "Shop Owner",
            "business_name": "Example Shop",
        },
    )
    assert signup.status_code == 201, signup.text
    tokens = signup.json()["data"]
    assert tokens["token_type"] == "bearer"

    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200, me.text
    assert me.json()["data"]["role"] == "RETAILER"
    assert me.json()["data"]["retailer_id"] is not None


@pytest.mark.asyncio
async def test_login_failure_does_not_issue_tokens(client, session, seeded):
    await make_user(session, seeded, RoleName.MANAGER, "boss@example.com")
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "boss@example.com", "password": "WrongPassword!123"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_FAILED"


@pytest.mark.asyncio
async def test_refresh_rotates_and_detects_reuse(client, session, seeded):
    await make_user(session, seeded, RoleName.MANAGER, "boss@example.com")
    login = (await client.post(
        "/api/v1/auth/login",
        json={"email": "boss@example.com", "password": TEST_PASSWORD},
    )).json()["data"]
    first_refresh = login["refresh_token"]
    rotated = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first_refresh}
    )
    assert rotated.status_code == 200, rotated.text
    second_refresh = rotated.json()["data"]["refresh_token"]
    assert second_refresh != first_refresh

    reused = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first_refresh}
    )
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "TOKEN_INVALID"

    # The whole family was revoked, including the legitimately rotated token.
    after_reuse = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": second_refresh}
    )
    assert after_reuse.status_code == 401


@pytest.mark.asyncio
async def test_password_reset_invalidates_existing_refresh_tokens(client, session, seeded):
    await make_user(session, seeded, RoleName.MANAGER, "boss@example.com")
    login = (await client.post(
        "/api/v1/auth/login",
        json={"email": "boss@example.com", "password": TEST_PASSWORD},
    )).json()["data"]
    forgot = await client.post(
        "/api/v1/auth/forgot-password", json={"email": "boss@example.com"}
    )
    assert forgot.status_code == 200
    reset_token = forgot.json()["data"]["dev_reset_token"]
    assert reset_token

    reset = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "password": "NewDemoPassword!2025"},
    )
    assert reset.status_code == 200, reset.text
    assert (await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
    )).status_code == 401
    assert (await client.post(
        "/api/v1/auth/login",
        json={"email": "boss@example.com", "password": "NewDemoPassword!2025"},
    )).status_code == 200


@pytest.mark.asyncio
async def test_manager_invites_representative_and_public_role_escalation_fails(
    client, session, seeded
):
    await make_user(session, seeded, RoleName.MANAGER, "boss@example.com")
    headers = await auth_headers(client, "boss@example.com")
    invite = await client.post(
        "/api/v1/users/invitations",
        headers=headers,
        json={"email": "rep@example.com", "role": "SALES_REP"},
    )
    assert invite.status_code == 201, invite.text
    token = invite.json()["data"]["invite_token"]

    manager_invite = await client.post(
        "/api/v1/users/invitations",
        headers=headers,
        json={"email": "newboss@example.com", "role": "MANAGER"},
    )
    assert manager_invite.status_code == 403

    accepted = await client.post(
        "/api/v1/auth/accept-invitation",
        json={
            "token": token,
            "password": TEST_PASSWORD,
            "full_name": "Field Rep",
        },
    )
    assert accepted.status_code == 201, accepted.text
    rep_headers = {
        "Authorization": f"Bearer {accepted.json()['data']['access_token']}"
    }
    assert (await client.get("/api/v1/users", headers=rep_headers)).status_code == 403
    assert (await client.get("/api/v1/users", headers=headers)).status_code == 200

    rep = await session.scalar(select(SalesRepresentative))
    assert rep is not None
