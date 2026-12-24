"""交互验证一个私有桶。凭据仅存在于本次进程，测试对象由桶管理员清理。"""
from getpass import getpass, GetPassWarning
from hashlib import sha256
from pathlib import Path
import re
import sys
from uuid import uuid4
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from model_platform.errors import Problem
from model_platform.services.obs_storage import ObsStorage


def main():
    if not sys.stdin.isatty():
        raise SystemExit("请在本机交互终端运行，禁止通过命令行参数或管道传入密钥。")
    bucket = input("北京四 OBS 桶名（回车取消）: ").strip()
    if not bucket:
        return
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise SystemExit("请输入项目桶名，不含协议或路径。")
    key = f"test/obs-check-{uuid4().hex}.txt"
    print(f"将写入并读回 {bucket}/{key}，测试文件保留在桶中。")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        ak = getpass("新 AK（输入隐藏）: ").strip()
        sk = getpass("新 SK（输入隐藏）: ").strip()
    if not ak or not sk:
        raise SystemExit("缺少凭据，已取消。")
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
