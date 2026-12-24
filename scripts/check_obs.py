"""交互验证一个私有桶。凭据仅存在于本次进程，测试对象由桶管理员清理。"""
import argparse
from getpass import getpass, GetPassWarning
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from model_platform.errors import Problem
from model_platform.services.obs_storage import ObsStorage


def require_success(step, response):
    if not response.is_success:
        try:
            code = response.json()["error"]["code"]
        except (KeyError, TypeError, ValueError):
            code = "REQUEST_FAILED"
        raise SystemExit(f"{step}失败，HTTP {response.status_code}，{code}")
    return response


def verify_version(client, password):
    login = require_success("登录", client.post("/api/v1/auth/login", json={
        "account": "obscheck", "password": password}))
    client.headers["X-CSRF-Token"] = login.json()["data"]["csrf_token"]
    space = require_success("创建临时空间", client.post("/api/v1/workspaces", json={
        "name": "OBS 联调"})).json()["data"]["id"]
    base = f"/api/v1/workspaces/{space}"
    sample = "text,label\n送达及时,positive\n物流延迟,negative\n".encode()
    data = require_success("导入 CSV", client.post(f"{base}/dataset-imports",
        data={"name": "物流评价样例", "task_type": "text_classification"},
        files={"file": ("check.csv", sample, "text/csv")})).json()["data"]
    dataset, version = data["dataset"]["id"], data["version"]
    vid = version["id"]
    versions = f"{base}/datasets/{dataset}/versions"
    remote = f"{versions}/{vid}/obs-backup"
    local = require_success("本地下载", client.get(f"{base}/dataset-versions/{vid}/download")).content
    print(f"导入成功，共 {version['sample_count']} 条样本。")
    print(f"OBS 对象键  workspaces/{space}/datasets/{dataset}/{vid}.{version['format']}")
    backup = require_success("云端备份", client.post(remote)).json()["data"]
    rows = require_success("查询校验记录", client.get(versions)).json()["data"]
    if not any(row["id"] == vid and row.get("obs_verified_at") for row in rows):
        raise SystemExit("未找到该版本的 OBS 校验记录")
    downloaded = require_success("云端下载", client.get(remote)).content
    digest = sha256(local).hexdigest()
    if not (local == downloaded and digest == version["sha256"] == backup["sha256"]):
        raise SystemExit("本地版本与云端副本不一致")
    print(f"平台导入、OBS 备份、校验记录和云端下载通过。共 {len(local)} 字节。")
    print(f"SHA-256  {digest}")


def platform_check():
    from fastapi.testclient import TestClient
    from model_platform.cli import bootstrap_admin, migrate
    from model_platform.config import Settings
    from model_platform.database import new_id
    from model_platform.main import create_app
    from model_platform.models import User, UserGroup

    with TemporaryDirectory(prefix="obs-check-") as root:
        settings = Settings(runtime_dir=Path(root), database_url=None, enable_local_worker=False,
                            secure_cookie=False, hf_proxy_url=None, csrf_secret=secrets.token_hex(32))
        migrate(settings)
        password = secrets.token_urlsafe(24)
        uid = bootstrap_admin(settings, "obscheck", "临时联调用户", password)
        app = create_app(settings)
        try:
            with app.state.sessions() as db:
                group = UserGroup(id=new_id("grp"), name="临时额度", quota={"storage_gib": 1})
                db.add(group)
                db.flush()
                db.get(User, uid).group_id = group.id
                db.commit()
            with TestClient(app, raise_server_exceptions=False) as client:
                verify_version(client, password)
        finally:
            app.state.engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", action="store_true", help="通过临时平台验证工作空间备份与下载")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit("请在本机交互终端运行，禁止通过命令行参数或管道传入密钥。")
    bucket = input("北京四 OBS 桶名（回车取消）: ").strip()
    if not bucket:
        return
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise SystemExit("请输入项目桶名，不含协议或路径。")
    key = f"test/obs-check-{uuid4().hex}.txt"
    if args.platform:
        print(f"将通过临时平台向 {bucket}/workspaces/ 写入并读回合成 CSV，文件保留在桶中。")
    else:
        print(f"将写入并读回 {bucket}/{key}，测试文件保留在桶中。")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        ak = getpass("新 AK（输入隐藏）: ").strip()
        sk = getpass("新 SK（输入隐藏）: ").strip()
    if not ak or not sk:
        raise SystemExit("缺少凭据，已取消。")
    if args.platform:
        os.environ.update(MT_OBS_BUCKET=bucket, MT_OBS_REGION="cn-north-4", MT_OBS_AK=ak, MT_OBS_SK=sk)
        return platform_check()
    content = b"OBS private bucket read/write check\n"
    digest = sha256(content).hexdigest()
    try:
        ObsStorage(bucket, "cn-north-4", ak, sk).verified_copy(key, len(content), digest, upload=content)
    except Problem as error:
        raise SystemExit(f"{error.code}  {error.message}") from None
    print(f"上传、读回和 SHA-256 校验通过。共 {len(content)} 字节。")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt, GetPassWarning):
        raise SystemExit("输入已取消，请在支持隐藏输入的本机终端运行。") from None
