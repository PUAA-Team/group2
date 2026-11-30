# Stage 26-5 客户端标识随活跃刷新更新（24-4 残留）：
# 会话活跃时间 60 秒节流刷新时一并更新 client_ip/client_agent（此前只在
# 登录时记录），IP/UA 变化后管理端会话页能看到最新客户端；节流期内未变化
# 时不写库。35-3 起：节流期内客户端标识变化时即时更新（不等下一次刷新），
# 仍只在变化时写库，last_active_at 仍按 60 秒节流。
from datetime import timedelta

from sqlalchemy import select

from model_platform.database import aware, utcnow
from model_platform.models import SessionToken, User


def _own_session_id(app, account="owner"):
    with app.state.sessions() as db:
        user = db.scalar(select(User).where(User.account == account))
        return db.scalar(select(SessionToken).where(
            SessionToken.user_id == user.id).order_by(SessionToken.created_at.desc())).id


def _set_session(app, session_id, *, last_active_at, client_ip, client_agent):
    with app.state.sessions() as db:
        row = db.get(SessionToken, session_id)
        row.last_active_at = last_active_at
        row.client_ip = client_ip
        row.client_agent = client_agent
        db.commit()


def _read_session(app, session_id):
    with app.state.sessions() as db:
        row = db.get(SessionToken, session_id)
        return row.last_active_at, row.client_ip, row.client_agent


def test_client_refreshes_with_last_active(app, admin):
    session_id = _own_session_id(app)
    _set_session(app, session_id, last_active_at=utcnow() - timedelta(hours=2),
                 client_ip="10.0.0.1", client_agent="OldAgent/1.0")
    assert admin.get("/api/v1/auth/session",
                     headers={"User-Agent": "Stage26-5-Test/2.0"}).status_code == 200
    last_active, client_ip, client_agent = _read_session(app, session_id)
    assert (utcnow() - aware(last_active)).total_seconds() < 60
    assert client_ip == "testclient"
    assert client_agent == "Stage26-5-Test/2.0"


def test_client_not_written_within_throttle(app, admin):
    # 35-3 起：节流期内客户端标识变化时即时更新（不等下一次刷新），未变化
    # 时才不写库；本用例请求带了不同的 UA，标识应立即更新，活跃时间仍不刷新。
    session_id = _own_session_id(app)
    fresh = utcnow()
    _set_session(app, session_id, last_active_at=fresh,
                 client_ip="10.0.0.1", client_agent="OldAgent/1.0")
    assert admin.get("/api/v1/auth/session",
                     headers={"User-Agent": "Stage26-5-Test/2.0"}).status_code == 200
    last_active, client_ip, client_agent = _read_session(app, session_id)
    # 标识变化即时更新：IP 与 UA 都改为本次请求的最新值；活跃时间不应被推进
    # （与写入前的值在 1 秒内，即未被重写为本次请求时间）。
    assert client_ip == "testclient"
    assert client_agent == "Stage26-5-Test/2.0"
    assert abs((aware(last_active) - aware(fresh)).total_seconds()) < 1


def test_admin_session_list_shows_refreshed_client(app, admin):
    session_id = _own_session_id(app)
    _set_session(app, session_id, last_active_at=utcnow() - timedelta(hours=2),
                 client_ip="10.0.0.1", client_agent="OldAgent/1.0")
    assert admin.get("/api/v1/auth/session",
                     headers={"User-Agent": "Stage26-5-Test/2.0"}).status_code == 200
    # 第二次请求带同一 UA（35-3 起：节流期内 UA 变化会即时改写库里记录，
    # 不带同一 UA 时管理端列表会显示默认 UA 而非本次断言的 UA）。
    listed = admin.get("/api/v1/admin/sessions", headers={"User-Agent": "Stage26-5-Test/2.0"})
    assert listed.status_code == 200, listed.text
    items = {item["id"]: item for item in listed.json()["data"]}
    assert items[session_id]["client_ip"] == "testclient"
    assert items[session_id]["client_agent"] == "Stage26-5-Test/2.0"
