from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, TypeAdapter

from .schemas import Input

Id = Annotated[str, Field(min_length=1, max_length=40)]
Task = Literal["text_classification", "image_classification", "llm_sft"]
Device = Literal["cpu", "cuda"]
Label = Annotated[str, Field(min_length=1, max_length=800)]


class RunInput(Input):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,64}$")
    goal: Label
    connection_id: Id
    allow_experiment: StrictBool = False


class RunDecision(Input):
    nonce: Id
    mode: Literal["once", "always", "deny"]


class RunChange(Input):
    revision: int = Field(ge=1)


class RunAnswer(RunChange):
    answer: Label


class FindData(Input):
    tool: Literal["find_data"]
    task_type: Task


class FindModels(Input):
    tool: Literal["find_models"]
    task_type: Task


class FindResources(Input):
    tool: Literal["find_resources"]
    device: Device


class FindJobs(Input):
    tool: Literal["find_jobs"]
    status: Literal["active", "queued", "failed", "succeeded"]


class MakeExperiment(Input):
    tool: Literal["propose_experiment"]
    dataset: str = Field(pattern=r"^D[0-9]{1,3}$")
    model: str = Field(pattern=r"^M[0-9]{1,3}$")
    evaluation: str | None = Field(default=None, pattern=r"^D[0-9]{1,3}$")
    device: Device = "cpu"
    epochs: StrictInt = Field(default=3, ge=1, le=20)
    batch_size: StrictInt = Field(default=8, ge=1, le=64)
    clean: StrictBool = False


class ObserveExperiment(Input):
    tool: Literal["observe_experiment"]


DataRef = Annotated[str, Field(pattern=r"^D[0-9]{1,3}$")]
ModelRef = Annotated[str, Field(pattern=r"^M[0-9]{1,3}$")]
JobRef = Annotated[str, Field(pattern=r"^J[0-9]{1,3}$")]
PrepRef = Annotated[str, Field(pattern=r"^P[0-9]{1,3}$")]
Seed = Annotated[StrictInt, Field(ge=0, le=2147483647)]


class SplitData(Input):
    tool: Literal["split_data"]
    dataset: DataRef
    seed: Seed = 42


class PublishData(Input):
    tool: Literal["publish_data"]
    preparation: PrepRef


class ObserveData(Input):
    tool: Literal["observe_data"]
    preparation: PrepRef


class CreateTrain(Input):
    tool: Literal["create_train"]
    dataset: DataRef
    model: ModelRef
    device: Device = "cpu"
    epochs: StrictInt = Field(default=3, ge=1, le=20)
    batch_size: StrictInt = Field(default=8, ge=1, le=64)
    seed: Seed = 42


class JobTool(Input):
    tool: Literal["submit_job", "observe_job"]
    job: JobRef


class CreateEval(Input):
    tool: Literal["create_eval"]
    training: JobRef
    dataset: DataRef


class Navigate(Input):
    tool: Literal["navigate"]
    destination: Literal["local_import", "hf_import", "models", "jobs", "resources"]


class Ask(Input):
    tool: Literal["ask"]
    question: Label


class Finish(Input):
    tool: Literal["finish"]
    note: Label


PlannerChoice = TypeAdapter(Annotated[
    FindData | FindModels | FindResources | FindJobs | MakeExperiment | ObserveExperiment | Navigate | Ask | Finish
    | SplitData | PublishData | ObserveData | CreateTrain | JobTool | CreateEval,
    Field(discriminator="tool"),
])


class RunModelConfirm(Input):
    request_id: Id
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
