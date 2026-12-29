from datetime import timedelta

import jwt

from app.config import settings
from app.models import utcnow
from tests.conftest import PASSWORD

REG = {"email": "Erin@Example.com", "full_name": "Erin Example", "password": "long-enough-pass"}
WEB = {"X-Requested-With": "paystream-web"}


def register(anon, **overrides):
    return anon.post("/api/v1/auth/register", json={**REG, **overrides})


def use_refresh(anon, token):
    anon.cookies.clear()
    anon.cookies.set("ps_refresh", token, path="/api/v1/auth")


def login(anon, email="alice@test.example.com", password=PASSWORD):
    return anon.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_register_creates_user_wallet_and_session(anon):
    resp = register(anon)

    assert resp.status_code == 201
    body = resp.json()
    assert body["user"]["email"] == "erin@example.com"  # normalised
    assert body["user"]["handle"] == "erin"
    assert body["user"]["has_pin"] is False
    assert "ps_refresh" in resp.cookies
    assert resp.cookies["ps_has_session"] == "1"  # the web app's hint; holds no secret
    me = anon.get("/api/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["full_name"] == "Erin Example"
    wallet = anon.get("/api/v1/wallet", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert wallet.json()["balance_cents"] == 0


def test_register_rejects_duplicates_and_bad_input(anon):
    register(anon)
    assert register(anon).status_code == 409
    assert register(anon, email="new@example.com", handle="erin").status_code == 409
    assert register(anon, email="x@example.com", password="short").status_code == 422
    assert register(anon, email="not-an-email").status_code == 422
    assert register(anon, email="y@example.com", handle="admin").status_code == 422
    assert register(anon, email="z@example.com", handle="Bad Handle!").status_code == 422


def test_login_and_wrong_password(anon):
    assert login(anon).status_code == 200
    wrong = login(anon, password="nope")
    assert wrong.status_code == 401
    assert login(anon, email="nobody@example.com").json()["detail"] == wrong.json()["detail"]


def test_repeated_wrong_passwords_lock_the_account(anon):
    for _ in range(settings.login_max_attempts):
        assert login(anon, password="nope").status_code == 401
    locked = login(anon)  # even the right password is refused while locked
    assert locked.status_code == 429
    assert "Try again" in locked.json()["detail"]


def test_refresh_rotates_and_reuse_revokes_the_session(anon):
    login(anon)
    first = anon.cookies.get("ps_refresh")

    refreshed = anon.post("/api/v1/auth/refresh", headers=WEB)
    assert refreshed.status_code == 200
    second = anon.cookies.get("ps_refresh")
    assert second != first

    # Replaying the spent token looks like theft: it fails and revokes the newer one too.
    use_refresh(anon, first)
    assert anon.post("/api/v1/auth/refresh", headers=WEB).status_code == 401
    use_refresh(anon, second)
    assert anon.post("/api/v1/auth/refresh", headers=WEB).status_code == 401


def test_refresh_needs_the_web_app_header(anon):
    login(anon)
    assert anon.post("/api/v1/auth/refresh").status_code == 403


def test_logout_ends_the_session(anon):
    login(anon)
    token = anon.cookies.get("ps_refresh")
    assert anon.post("/api/v1/auth/logout", headers=WEB).status_code == 204
    anon.cookies.set("ps_refresh", token, path="/api/v1/auth")
    assert anon.post("/api/v1/auth/refresh", headers=WEB).status_code == 401


def test_protected_routes_need_a_valid_token(anon):
    assert anon.get("/api/v1/me").status_code == 401
    assert anon.get("/api/v1/me", headers={"Authorization": "Bearer junk"}).status_code == 401
    expired = jwt.encode(
        {"sub": "1", "type": "access", "exp": utcnow() - timedelta(minutes=1)},
        settings.jwt_secret,
        algorithm="HS256",
    )
    resp = anon.get("/api/v1/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401
    forged = jwt.encode(
        {"sub": "1", "type": "access", "exp": utcnow() + timedelta(minutes=5)},
        "someone-elses-secret-that-is-32-bytes+",
        algorithm="HS256",
    )
    assert anon.get("/api/v1/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_profile_password_and_pin(client):
    resp = client.patch("/api/v1/me", json={"full_name": "Alice A", "theme": "dark"})
    assert resp.json()["full_name"] == "Alice A"
    assert resp.json()["theme"] == "dark"
    assert client.get("/api/v1/wallet").json()["display_name"] == "Alice A"

    bad = client.post(
        "/api/v1/me/password", json={"current_password": "nope", "new_password": "x" * 12}
    )
    assert bad.status_code == 403
    ok = client.post(
        "/api/v1/me/password", json={"current_password": PASSWORD, "new_password": "y" * 12}
    )
    assert ok.status_code == 200
    # Every session ends, this tab's old access token included; the reply signs it back in.
    assert client.get("/api/v1/me").status_code == 401
    client.headers["Authorization"] = f"Bearer {ok.json()['access_token']}"
    assert client.get("/api/v1/me").status_code == 200

    assert client.put("/api/v1/me/pin", json={"pin": "12", "password": "y" * 12}).status_code == 422
    assert client.put("/api/v1/me/pin", json={"pin": "9999", "password": "z"}).status_code == 403
    assert (
        client.put("/api/v1/me/pin", json={"pin": "9999", "password": "y" * 12}).status_code == 204
    )
