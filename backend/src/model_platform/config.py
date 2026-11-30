import ipaddress
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    runtime_dir: Path = field(default_factory=lambda: Path(os.environ.get(
        "MT_RUNTIME_DIR") or "D:/model-training-demo/backend-runtime"))
    database_url: str | None = field(default_factory=lambda: os.environ.get("MT_DATABASE_URL"))
    # 允许的跨域来源（stage 41-3，40-5 残留）：默认值已去掉 8765 演示原型
    # 的两个源——原型不发任何后端请求，该 CORS 项当前无实际作用。
    allowed_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        value.strip() for value in os.environ.get(
            "MT_ALLOWED_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000").split(",") if value.strip()))
    secure_cookie: bool = field(default_factory=lambda: os.environ.get("MT_SECURE_COOKIE") == "1")
    csrf_secret: str = field(default_factory=lambda: os.environ.get("MT_CSRF_SECRET") or "")
    allow_browser_setup: bool = field(default_factory=lambda: os.environ.get("MT_ALLOW_BROWSER_SETUP") == "1")
    session_hours: int = 8
    login_failures: int = 5
    login_lock_seconds: int = 300
    # 账号维度全局滑动限流：阈值约为单 IP 的 3 倍，窗口与锁定时长 15 分钟。
    login_account_failures: int = 15
    login_account_lock_seconds: int = 900
    login_account_window_seconds: int = 900
    # 一次性密码重置码有效期（分钟），可通过 MT_PASSWORD_RESET_CODE_MINUTES 覆盖。
    password_reset_code_minutes: int = field(default_factory=lambda: int(os.environ.get("MT_PASSWORD_RESET_CODE_MINUTES") or 15))
    max_upload_bytes: int = 10 * 1024 * 1024
    max_samples: int = 10000
    node_timeout_seconds: int = 20
    heartbeat_seconds: int = 3
    enrollment_seconds: int = 600
    # Worker 凭据有效期（天），可通过 MT_WORKER_CREDENTIAL_DAYS 覆盖。
    worker_credential_days: int = field(default_factory=lambda: int(os.environ.get("MT_WORKER_CREDENTIAL_DAYS") or 90))
    enable_local_worker: bool = field(default_factory=lambda: os.environ.get("MT_ENABLE_LOCAL_WORKER") == "1")
    local_controller_url: str = field(default_factory=lambda: os.environ.get("MT_LOCAL_CONTROLLER_URL") or "http://127.0.0.1:8000")
    torch_python: str = field(default_factory=lambda: os.environ.get("MT_TORCH_PYTHON") or "D:/Anaconda/anzhuang/envs/torch_env/python.exe")
    llm_python: str = field(default_factory=lambda: os.environ.get("MT_LLM_PYTHON") or "D:/model-training-demo/worker-llm-runtime/.venv/Scripts/python.exe")
    local_model_cache: str = field(default_factory=lambda: os.environ.get("MT_MODEL_CACHE") or "D:/model-training-demo/worker-llm-runtime/cache/huggingface")
    # 存储对账扫描分批大小（stage 36-4，35-5 残留）：一次从磁盘迭代器取这么多条
    # 路径处理，批内比对记账、批间不持有全量清单；可通过 MT_STORAGE_SCAN_BATCH_SIZE 覆盖。
    storage_scan_batch_size: int = field(default_factory=lambda: int(os.environ.get("MT_STORAGE_SCAN_BATCH_SIZE") or 1000))
    # 可信代理链（stage 38-1，34-3 残留）：部署拓扑改为多级代理时，只有
    # 直连对端与 X-Forwarded-For 链上连续可信的代理才可信；逗号分隔的
    # IP 或 CIDR（如 "10.0.0.1, 10.0.1.0/24"），可通过 MT_TRUSTED_PROXIES
    # 覆盖；留空时保持 34-3 单跳口径（XFF 首项优先），本地直连与单跳
    # 行为不变；配错会误判来源 IP，见 docs/stage38-1/实施与验收.md。
    trusted_proxies: str = field(default_factory=lambda: os.environ.get("MT_TRUSTED_PROXIES") or "")
    # 邀请清理失败告警（stage 37-4，25-4/26-3 残留）：systemd 定时器清理失败时
    # 经 WxPusher 通知管理员；appToken 与接收人 UID 由部署方配在 .env 里，
    # 两项缺一即不告警（只记失败审计与日志）；密钥绝不写入仓库。
    sweep_alert_wxpusher_app_token: str = field(default_factory=lambda: os.environ.get("MT_SWEEP_ALERT_WXPUSHER_APP_TOKEN") or "")
    sweep_alert_wxpusher_uid: str = field(default_factory=lambda: os.environ.get("MT_SWEEP_ALERT_WXPUSHER_UID") or "")

    def __post_init__(self):
        if not self.runtime_dir.is_absolute():
            raise ValueError("MT_RUNTIME_DIR 必须是绝对路径")
        if "*" in self.allowed_origins:
            raise ValueError("不允许通配符来源")
        if not 1 <= self.storage_scan_batch_size <= 100000:
            raise ValueError("MT_STORAGE_SCAN_BATCH_SIZE 必须在 1 到 100000 之间")
        networks = []
        for value in self.trusted_proxies.split(","):
            value = value.strip()
            if not value:
                continue
            try:
                networks.append(ipaddress.ip_network(value, strict=False))
            except ValueError:
                raise ValueError(f"MT_TRUSTED_PROXIES 含非法 IP/CIDR：{value}")
        object.__setattr__(self, "_trusted_proxy_networks", tuple(networks))

    @property
    def trusted_proxy_networks(self) -> tuple:
        """MT_TRUSTED_PROXIES 解析后的网段元组（stage 38-1）；未配时为空元组。"""
        return getattr(self, "_trusted_proxy_networks", ())

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.runtime_dir / 'platform.sqlite3').as_posix()}"

    @property
    def storage_dir(self) -> Path:
        return self.runtime_dir / "storage"

    @property
    def resolved_csrf_secret(self) -> str:
        if self.csrf_secret:
            return self.csrf_secret
        import secrets
        key_dir = self.runtime_dir / "private"
        key_file = key_dir / "csrf.key"
        if key_file.is_file():
            return key_file.read_text(encoding="ascii").strip()
        key_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        generated = secrets.token_hex(32)
        try:
            with os.fdopen(os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as f:
                f.write(generated)
            return generated
        except FileExistsError:
            return key_file.read_text(encoding="ascii").strip()
