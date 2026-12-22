from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, field_validator, model_validator

from .config import DEFAULT_DATASET_SAMPLES, MAX_DATASET_SAMPLES, MAX_DATASET_UPLOAD_MIB
from .schemas import Input, UserCreate


class PlatformConfig(Input):
    platform_name: str = Field(default="模训平台", min_length=1, max_length=40)
    invitations_enabled: bool = True
    self_registration_enabled: bool = False
    default_group_id: str | None = None
    max_upload_mib: int = Field(default=MAX_DATASET_UPLOAD_MIB, ge=1, le=MAX_DATASET_UPLOAD_MIB)
    max_samples: int = Field(default=DEFAULT_DATASET_SAMPLES, ge=2, le=MAX_DATASET_SAMPLES)
    password_reset_code_minutes: int | None = Field(default=None, ge=5, le=30)
    worker_credential_days: int | None = Field(default=None, ge=1, le=365)
    global_concurrent_jobs: int = Field(default=16, ge=1, le=100)
    max_queued_jobs: int = Field(default=10000, ge=1, le=1000000)
    user_submit_limit_per_minute: int = Field(default=60, ge=1, le=10000)
    inference_reserved_jobs: int = Field(default=2, ge=0, le=100)


class EffectivePlatformLimits(Input):
    max_upload_bytes: int
    max_samples: int
    sample_ceiling: int
    upload_ceiling_mib: int
    archive_entry_ceiling: int
    password_reset_code_minutes: int
    worker_credential_days: int


class PlatformConfigUpdate(PlatformConfig):
    # Clients may round-trip GET; the computed view is never a writable setting.
    effective: EffectivePlatformLimits | None = Field(default=None, exclude=True)


class CloudModelInput(Input):
    endpoint: str = Field(min_length=1, max_length=1000)
    model: str = Field(min_length=1, max_length=200)
    secret: str | None = Field(default=None, min_length=1, max_length=512)

    @field_validator("endpoint")
    @classmethod
    def endpoint_format(cls, value):
        url = urlsplit(value)
        if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
                or url.query or url.fragment or url.port == 0 or any(c.isspace() for c in value) or "\\" in value):
            raise ValueError("模型地址需要不含凭据、查询参数与片段的HTTPS地址")
        return value.rstrip("/")

    @field_validator("secret")
    @classmethod
    def secret_format(cls, value):
        if value is not None and any(ord(char) < 33 or ord(char) > 126 for char in value):
            raise ValueError("密钥包含无效字符")
        return value


class ConnectionInput(CloudModelInput):
    name: str = Field(min_length=1, max_length=100)
    capabilities: list[Literal["text", "vision", "json"]] = Field(default_factory=lambda: ["text"], min_length=1, max_length=3)
    active: bool = True


class PersonalModelInput(CloudModelInput):
    secret: str = Field(min_length=1, max_length=512)
    revision: int = Field(ge=0)


class InviteInput(Input):
    workspace_id: str
    group_id: str | None = None
    role: Literal["editor", "viewer"] = "editor"
    days: int = Field(default=3, ge=1, le=7)


class RegisterInput(Input):
    account: str
    display_name: str
    password: str
    invitation: str | None = Field(default=None, min_length=20, max_length=200)

    @model_validator(mode="after")
    def validate_credentials(self):
        try:
            self.user_payload()
        except ValidationError:
            raise ValueError("账号、姓名或密码不符合要求") from None
        return self

    def user_payload(self):
        return UserCreate(account=self.account, display_name=self.display_name, password=self.password)

    model_config = {"extra": "forbid", "str_strip_whitespace": False}


class PasswordInput(Input):
    password: str = Field(min_length=12, max_length=256)
    current_password: str | None = Field(default=None, max_length=256)
    model_config = {"extra": "forbid", "str_strip_whitespace": False}


class ProfileInput(Input):
    display_name: str = Field(min_length=1, max_length=100)


class WorkspaceInviteInput(Input):
    role: Literal["editor", "viewer"] = "editor"
    require_approval: bool = False
    days: int = Field(default=7, ge=1, le=30)
    max_uses: int | None = Field(default=None, ge=1, le=1000)


class WorkspaceJoinInput(Input):
    code: str = Field(min_length=12, max_length=200)


class WorkspaceJoinReviewInput(Input):
    decision: Literal["approve", "reject"]


class WorkspaceDeleteInput(Input):
    confirm_name: str = Field(min_length=1, max_length=100)
