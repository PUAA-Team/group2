# Stage 24-4 会话管理面：
# 管理员查看全部在线会话（用户/登录时间/最后活跃/客户端标识）与踢出指定
# 会话（踢出后立即失效、不能踢自己当前会话）；登录记录客户端标识，
# 经鉴权的请求节流刷新最后活跃时间。
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import PASSWORD, create_user, login
from model_platform.database import aware, utcnow
from model_platform.models import AuditEvent, SessionToken, User


def test_migration_0020_round_trip_and_backfill(tmp_path):
    from alembic import command
    from sqlalchemy import inspect, text

    from model_platform.cli import alembic_config
    from model_platform.database import make_engine

    engine = make_engine(f"sqlite:///{tmp_path / 'mig.sqlite3'}")
    try:
        with engine.begin() as connection:
            config = alembic_config(connection)
            command.upgrade(config, "0019_invitation_revoked_at")
            connection.execute(text(
                "INSERT INTO users (id, account, display_name, password_hash, is_admin, active, revision,"
                " allow_actions, deny_actions, quota, created_at)"
                " VALUES ('usr_old', 'old', '旧用户', 'x', 0, 1, 1, '[]', '[]', '{}', '2026-11-27 00:00:00+00:00')"))
            connection.execute(text(
                "INSERT INTO sessions (id, user_id, token_digest, expires_at, created_at)"
                " VALUES ('ses_old', 'usr_old', 'd', '2027-01-01 00:00:00+00:00', '2026-11-27 00:00:00+00:00')"))
            command.upgrade(config, "head")
            assert {"last_active_at", "client_ip", "client_agent"} <= {
                column["name"] for column in inspect(connection).get_columns("sessions")}
            backfilled = connection.execute(
                text("SELECT last_active_at FROM sessions WHERE id = 'ses_old'")).scalar_one()
            assert backfilled is not None
            command.downgrade(config, "0019_invitation_revoked_at")
            assert not {"last_active_at", "client_ip", "client_agent"} & {
                column["name"] for column in inspect(connection).get_columns("sessions")}
            command.upgrade(config, "head")
            assert {"last_active_at", "client_ip", "client_agent"} <= {
                column["name"] for column in inspect(connection).get_columns("sessions")}
    finally:
        engine.dispose()


def _own_session_id(app, account="owner"):
    with app.state.sessions() as db:
        user = db.scalar(select(User).where(User.account == account))
        return db.scalar(select(SessionToken).where(
            SessionToken.user_id == user.id).order_by(SessionToken.created_at.desc())).id


def test_login_records_client_and_last_active(app):
    with TestClient(app) as client:
        result = client.post("/api/v1/auth/login", json={"account": "owner", "password": PASSWORD},
                             headers={"User-Agent": "Stage24-4-Test/1.0"})
        assert result.status_code == 200, result.text
    with app.state.sessions() as db:
        user = db.scalar(select(User).where(User.account == "owner"))
        row = db.scalar(select(SessionToken).where(SessionToken.user_id == user.id))
        assert row.client_ip
        assert row.client_agent == "Stage24-4-Test/1.0"
        assert row.last_active_at is not None


def test_last_active_refreshes_after_stale(app, admin):
    session_id = _own_session_id(app)
    with app.state.sessions() as db:
        row = db.get(SessionToken, session_id)
        row.last_active_at = utcnow() - timedelta(hours=2)
        db.commit()
    assert admin.get("/api/v1/auth/session").status_code == 200
    with app.state.sessions() as db:
        row = db.get(SessionToken, session_id)
        assert (utcnow() - aware(row.last_active_at)).total_seconds() < 60


def test_admin_session_list(app, admin):
    member = create_user(admin, account="session_member")
    with TestClient(app) as member_client:
        login(member_client, member["account"])
        member_session = _own_session_id(app, member["account"])
        listed = admin.get("/api/v1/admin/sessions")
        assert listed.status_code == 200, listed.text
        items = {item["id"]: item for item in listed.json()["data"]}
        assert member_session in items and _own_session_id(app) in items
        own = items[_own_session_id(app)]
        assert own["current"] is True and own["user_account"] == "owner"
        other = items[member_session]
        assert other["current"] is False and other["user_account"] == "session_member"
        assert other["user_display_name"] == "session_member"
        assert other["created_at"] and other["last_active_at"] and other["expires_at"]
        assert other["client_ip"] and other["client_agent"]
        assert listed.json()["pagination"]["total"] >= 2

        # 普通成员无权查看管理端会话列表。
        assert member_client.get("/api/v1/admin/sessions").status_code == 403

        # 已过期会话不出现在在线列表里。
        with app.state.sessions() as db:
            row = db.get(SessionToken, member_session)
            row.expires_at = utcnow() - timedelta(seconds=1)
            db.commit()
        items = {item["id"]: item for item in admin.get("/api/v1/admin/sessions").json()["data"]}
        assert member_session not in items


def test_admin_revoke_session(app, admin):
    member = create_user(admin, account="revoke_member")
    with TestClient(app) as member_client:
        login(member_client, member["account"])
        member_session = _own_session_id(app, member["account"])
        own_session = _own_session_id(app)
        # 非管理员不能踢人。
        assert member_client.delete(f"/api/v1/admin/sessions/{own_session}").status_code == 403
        # 不存在的会话 404。
        assert admin.delete("/api/v1/admin/sessions/ses_missing").status_code == 404
        # 不能踢自己的当前会话。
        denied = admin.delete(f"/api/v1/admin/sessions/{own_session}")
        assert denied.status_code == 409
        assert denied.json()["error"]["code"] == "CANNOT_REVOKE_CURRENT_SESSION"
        assert admin.get("/api/v1/auth/session").status_code == 200
        # 踢出他人会话：立即失效并记审计。
        assert admin.delete(f"/api/v1/admin/sessions/{member_session}").status_code == 200
        assert member_client.get("/api/v1/auth/session").status_code == 401
        with app.state.sessions() as db:
            assert db.scalar(select(AuditEvent).where(
                AuditEvent.action == "auth.session.admin_revoke",
                AuditEvent.target_id == member_session)) is not None
