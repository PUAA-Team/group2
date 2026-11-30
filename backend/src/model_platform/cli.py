import argparse
import getpass
import json
import logging
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from .config import Settings
from .database import make_engine, make_session_factory
from .errors import Problem
from .models import User
from .schemas import UserCreate
from .services.identity import initialize_admin
from .services.sweep_alert import send_sweep_failure_alert
from .services.workspace_invites import (
    DEFAULT_INVITE_SWEEP_GRACE_DAYS, classify_sweep_failure, record_sweep_failure,
    sweep_expired_invites)


def alembic_config(connection):
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.attributes["connection"] = connection
    return config


def migrate(settings):
    settings.runtime_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.db_url)
    try:
        with engine.begin() as connection:
            command.upgrade(alembic_config(connection), "head")
    finally:
        engine.dispose()


def sweep_expired_invites_command(settings, grace_days=DEFAULT_INVITE_SWEEP_GRACE_DAYS):
    # 阶段 25-4：供 systemd 定时器调用。审计操作人取最早创建的管理员；
    # 库里没有管理员时仍执行清理，只是不记审计（不伪造操作人）。
    # 26-3：grace_days 透传（默认 7 天宽限期）；清理失败时记一条失败审计
    # （invitations.sweep_failed，独立会话写库、最佳努力），向 stderr 输出
    # 错误 JSON 并以非零码退出，systemd 定时器据此记录失败。
    # 37-4：失败时另经 WxPusher 告警（需 .env 配 MT_SWEEP_ALERT_WXPUSHER_*，
    # 未配不告警；告警失败不改变退出码）。
    if grace_days is None:
        grace_days = DEFAULT_INVITE_SWEEP_GRACE_DAYS
    engine = make_engine(settings.db_url)
    try:
        with make_session_factory(engine)() as db:
            try:
                actor = db.scalar(select(User).where(User.is_admin.is_(True)).order_by(User.created_at, User.id))
                result = sweep_expired_invites(db, actor, grace_days=grace_days)
            except Exception as exc:
                # 失败审计写在独立会话里（失败事务已回滚）；数据库本身不可用时
                # 审计也写不进去，只记日志，仍输出错误并以非零码退出。
                # 27-4：失败原因码由 classify_sweep_failure 归类，审计与 stderr 同步带上。
                db.rollback()
                code = classify_sweep_failure(exc)
                try:
                    with make_session_factory(engine)() as audit_db:
                        audit_actor = audit_db.scalar(select(User).where(
                            User.is_admin.is_(True)).order_by(User.created_at, User.id))
                        record_sweep_failure(audit_db, audit_actor, error_code=code)
                except Exception as error:
                    logging.getLogger("model_platform").warning(
                        "sweep_failure_audit_unavailable type=%s", type(error).__name__)
                # 37-4：定时器失败经 WxPusher 告警（原因码与审计同一口径）；
                # 告警只读失败记录、不另写审计，未配 appToken/UID 时不发；
                # 告警本身失败只记日志，绝不改变清理的退出码。
                try:
                    send_sweep_failure_alert(settings, code, str(exc)[:200])
                except Exception as error:
                    logging.getLogger("model_platform").warning(
                        "sweep_failure_alert_failed type=%s", type(error).__name__)
                print(json.dumps({"error": code, "type": type(exc).__name__,
                                  "message": str(exc)[:200]}, ensure_ascii=False), file=sys.stderr)
                raise SystemExit(1) from None
            print(json.dumps(result, ensure_ascii=False))
            return result
    finally:
        engine.dispose()


def bootstrap_admin(settings, account, display_name, password):
    payload = UserCreate(account=account, display_name=display_name, password=password, is_admin=True)
    engine = make_engine(settings.db_url)
    try:
        with make_session_factory(engine)() as db:
            try:
                user = initialize_admin(db, payload)
            except Problem as exc:
                if exc.status == 409:
                    raise ValueError(exc.message) from None
                raise
            return user.id
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="训练平台初始化工具")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("migrate")
    admin = sub.add_parser("bootstrap-admin")
    admin.add_argument("--account", required=True)
    admin.add_argument("--display-name", required=True)
    admin.add_argument("--password-stdin", action="store_true")
    export = sub.add_parser("export-openapi")
    export.add_argument("--output", type=Path, required=True)
    sweep = sub.add_parser("sweep-expired-invites")
    sweep.add_argument("--grace-days", type=int, default=DEFAULT_INVITE_SWEEP_GRACE_DAYS,
                       help="过期邀请保留宽限期（天），默认 7 天；过期超过宽限期才删除")
    args = parser.parse_args()
    settings = Settings()
    if args.action == "migrate":
        migrate(settings)
        print("数据库迁移完成")
    elif args.action == "sweep-expired-invites":
        if args.grace_days < 0:
            parser.error("--grace-days 不能为负数")
        sweep_expired_invites_command(settings, grace_days=args.grace_days)
    elif args.action == "bootstrap-admin":
        password = sys.stdin.readline().rstrip("\r\n") if args.password_stdin else getpass.getpass("管理员密码（至少12位）: ")
        try:
            bootstrap_admin(settings, args.account, args.display_name, password)
        except ValueError:
            parser.exit(1, "初始化未完成：请检查字段，或确认管理员是否已经存在。\n")
        print("管理员初始化完成")
    elif args.action == "export-openapi":
        from .main import create_app
        app = create_app(settings)
        args.output.write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding="utf-8")
        app.state.engine.dispose()
        print("OpenAPI 已导出")


if __name__ == "__main__":
    main()
