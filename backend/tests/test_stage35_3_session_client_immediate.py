# Stage 35-3 会话客户端标识变化时即时更新（26-5/34-3 残留）：客户端标识
# 只在登录与 60 秒节流刷新时更新，节流期内换 IP/UA 最迟下一次刷新后可见；
# 本轮改为 current_user 在节流期内也比对当前 client_ip()/UA 与库里记录，
# 不同则立即更新（仍只在变化时写库，不增加无变化请求的写库次数；
# last_active_at 仍按 60 秒节流）。
from datetime import timedelta

from sqlalchemy import select

from model_platform.database import aware, utcnow
from model_platform.models import SessionToken, User


def _session_row(app):
    with app.state.sessions() as db:
        user = db.scalar(select(User).where(User.account == 'owner'))
        row = db.scalar(select(SessionToken).where(
            SessionToken.user_id == user.id).order_by(SessionToken.created_at.desc()))
        return row.id, row.last_active_at, row.client_ip, row.client_agent


def _seed_session(app, *, last_active_ago=30, client_ip='10.0.0.1', client_agent='old-agent'):
    session_id, _, _, _ = _session_row(app)
    with app.state.sessions() as db:
        row = db.get(SessionToken, session_id)
        row.last_active_at = utcnow() - timedelta(seconds=last_active_ago)
        row.client_ip = client_ip
        row.client_agent = client_agent
        db.commit()
    return session_id


def test_client_ip_change_updates_immediately_within_throttle(app, admin):
    """节流期内换 IP 立即更新：last_active_at 仍在 60 秒节流期内，换转发 IP
    请求后 client_ip 立即改为新 IP，last_active_at 不提前刷新。"""
    session_id = _seed_session(app, client_ip='10.0.0.1')
    _, before_active, _, _ = _session_row(app)
    assert admin.get('/api/v1/auth/session', headers={'X-Forwarded-For': '203.0.113.7'}).status_code == 200
    _, after_active, after_ip, _ = _session_row(app)
    assert after_ip == '203.0.113.7'
    assert aware(after_active) == aware(before_active)


def test_client_unchanged_within_throttle_writes_nothing(app, admin):
    """未换 IP/UA 时节流期内不写库：同 IP 同 UA 请求后 last_active_at 与
    客户端标识均保持原值（节流仍生效，不提前刷新活跃时间）。"""
    session_id = _seed_session(app, client_ip='203.0.113.7', client_agent='test-agent')
    _, before_active, _, _ = _session_row(app)
    assert admin.get('/api/v1/auth/session', headers={'X-Forwarded-For': '203.0.113.7',
                                                      'User-Agent': 'test-agent'}).status_code == 200
    _, after_active, after_ip, after_agent = _session_row(app)
    assert aware(after_active) == aware(before_active)
    assert after_ip == '203.0.113.7'
    assert after_agent == 'test-agent'


def test_client_agent_change_updates_immediately_within_throttle(app, admin):
    """UA 变化同样即时更新：只换 User-Agent、IP 不变，节流期内 client_agent
    立即改为新值，last_active_at 不提前刷新。"""
    session_id = _seed_session(app, client_ip='203.0.113.7', client_agent='old-agent')
    _, before_active, _, _ = _session_row(app)
    assert admin.get('/api/v1/auth/session', headers={'X-Forwarded-For': '203.0.113.7',
                                                      'User-Agent': 'new-agent'}).status_code == 200
    _, after_active, after_ip, after_agent = _session_row(app)
    assert after_agent == 'new-agent'
    assert after_ip == '203.0.113.7'
    assert aware(after_active) == aware(before_active)
