from typing import Annotated, Literal

from pydantic import Field, model_validator

from .job_schemas import TrainConfig
from .schemas import HfDatasetImport, Input


Id = Annotated[str, Field(min_length=1, max_length=40)]


class WorkflowHF(HfDatasetImport):
    # Branch names can resolve to different content between preview and execution.
    revision: str = Field(pattern=r"^[a-f0-9]{40}$")


class WorkflowInput(Input):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,64}$")
    name: str = Field(min_length=1, max_length=85)
    model_version_id: Id
    dataset_version_id: Id | None = None
    hf: WorkflowHF | None = None
    evaluation_version_id: Id | None = None
    clean: bool = False
    device_kind: Literal["cpu", "cuda"] = "cpu"
    node_id: Id | None = None
    device_id: Id | None = None
    config: TrainConfig = Field(default_factory=TrainConfig)
    service: bool = False

    @model_validator(mode="after")
    def validate_plan(self):
        self.name = self.name.strip()
        if not self.name or bool(self.dataset_version_id) == bool(self.hf):
            raise ValueError("填写实验名称，且只选择一个训练数据来源")
        if self.evaluation_version_id and self.evaluation_version_id == self.dataset_version_id:
            raise ValueError("评估须使用独立的数据版本")
        if self.config.preemptible or self.config.inference is not None:
            raise ValueError("工作流不接受自动抢占或自定义推理指令")
        if self.device_id and self.device_kind != "cuda":
            raise ValueError("仅 CUDA 可指定显卡")
        return self


class WorkflowDecision(Input):
    nonce: Id
    mode: Literal["once", "always", "deny"]


class WorkflowChange(Input):
    revision: int = Field(ge=1)
