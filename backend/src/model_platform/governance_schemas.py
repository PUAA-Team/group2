from typing import Literal

from pydantic import Field, field_validator

from .schemas import Input

DevicePurpose = Literal["shared", "train_eval", "inference"]


class DevicePolicyInput(Input):
    revision: int = Field(ge=0)
    enabled: bool = True
    allow_users: list[str] = Field(default_factory=list, max_length=100)
    allow_groups: list[str] = Field(default_factory=list, max_length=100)
    deny_users: list[str] = Field(default_factory=list, max_length=100)
    deny_groups: list[str] = Field(default_factory=list, max_length=100)
    purpose: DevicePurpose = "shared"

    @field_validator("allow_users", "allow_groups", "deny_users", "deny_groups")
    @classmethod
    def identifiers(cls, values):
        if any(not value or len(value) > 40 for value in values) or len(values) != len(set(values)):
            raise ValueError("授权对象无效或重复")
        return values


class BudgetInput(Input):
    revision: int = Field(ge=0)
    gpu_count: int | None = Field(default=None, ge=0, le=100000)
    concurrent_jobs: int | None = Field(default=None, ge=0, le=100000)
    storage_gib: int | None = Field(default=None, ge=0, le=1000000)


class ArchiveInput(Input):
    revision: int = Field(ge=1)
    archived: bool


class ReconcileInput(Input):
    revision: int = Field(ge=1)
    process_exit_confirmed: Literal[True]
    reason: str = Field(min_length=5, max_length=1000)
    outcome: Literal["failed", "stopped"]


class StorageReconcileInput(Input):
    # 默认干跑：只预览孤儿文件，不删文件、不记审计；显式 dry_run=false 才清理。
    dry_run: bool = True
    # 孤儿列表分页（stage 28-4）：预览按 limit/offset 取页，默认每页 100；
    # 清理时只删排序后前 limit 个孤儿，offset 不参与清理，分批清理靠
    # 重复调用推进（每次都从剩余孤儿的头部取下一批）。
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)
    # 跳过上次失败的文件（stage 31-3，28-4 残留）：清理时不重试这些
    # storage_key，改由前端在确认弹窗勾选（默认勾选）后随请求传回；
    # 干跑预览时忽略，不影响预览结果；空串与超长项直接 422。
    skip_keys: list[str] = Field(default_factory=list, max_length=1000)

    @field_validator("skip_keys")
    @classmethod
    def skip_keys_valid(cls, values):
        if any(not value or len(value) > 1000 for value in values) or len(values) != len(set(values)):
            raise ValueError("跳过文件无效或重复")
        return values
