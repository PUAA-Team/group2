from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictFloat, StrictInt, TypeAdapter

from .schemas import DatasetTaskType, Input

Id = Annotated[str, Field(min_length=1, max_length=40)]
Task = Literal["text_classification", "image_classification", "image_segmentation", "llm_sft"]
Device = Literal["cpu", "cuda"]
Label = Annotated[str, Field(min_length=1, max_length=800)]


class ModelDelivery(Input):
    endpoint: str = Field(min_length=1, max_length=1000)
    model: str = Field(min_length=1, max_length=200)


class RunInput(Input):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,64}$")
    goal: Label
    connection_id: Id
    allow_experiment: StrictBool = False
    delivery: ModelDelivery | None = None


class RunDecision(Input):
    nonce: Id
    mode: Literal["once", "always", "deny"]


class RunChange(Input):
    revision: int = Field(ge=1)


class RunAnswer(RunChange):
    answer: Label


class RunFollowup(Input):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,64}$")
    message: Label
    delivery: ModelDelivery | None = None


class AgentChoice(Input):
    progress: str | None = Field(default=None, min_length=1, max_length=240)


class FindData(AgentChoice):
    tool: Literal["find_data"]
    query: str | None = Field(default=None, min_length=1, max_length=160)
    partition: Literal["train", "validation", "test", "unassigned"] | None = None
    task_type: DatasetTaskType | None = None
    page: StrictInt = Field(default=1, ge=1, le=1000)


class ListDatasets(AgentChoice):
    tool: Literal["list_datasets"]
    task_type: DatasetTaskType | None = None
    page: StrictInt = Field(default=1, ge=1, le=1000)


class LookupData(AgentChoice):
    tool: Literal["lookup_data"]
    partition: Literal["train", "validation", "test", "unassigned"] | None = None
    query: Annotated[str, Field(min_length=1, max_length=160)]
    version: StrictInt | None = Field(default=None, ge=1, le=2147483647)
    task_type: DatasetTaskType | None = None


class LookupModels(AgentChoice):
    tool: Literal["lookup_models"]
    query: Annotated[str, Field(min_length=1, max_length=160)]
    version: str | None = Field(default=None, min_length=1, max_length=64)
    task_type: Task | None = None


class FindModels(AgentChoice):
    tool: Literal["find_models"]
    task_type: Task


class FindResources(AgentChoice):
    tool: Literal["find_resources"]
    device: Device
    purpose: Literal["train", "evaluate", "service"] = "train"


class FindJobs(AgentChoice):
    tool: Literal["find_jobs"]
    status: Literal["active", "queued", "failed", "succeeded"]
    kind: Literal["train", "evaluate"] = "train"
    page: StrictInt = Field(default=1, ge=1, le=1000)


ReadJobRef = Annotated[str, Field(pattern=r"^R[0-9]{1,6}$")]


class LookupJobs(AgentChoice):
    tool: Literal["lookup_jobs"]
    query: Annotated[str, Field(min_length=1, max_length=160)]
    kind: Literal["train", "evaluate", "service"] | None = None


class ReadJobResult(AgentChoice):
    tool: Literal["read_job_result"]
    job: ReadJobRef


class CompareJobResults(AgentChoice):
    tool: Literal["compare_job_results"]
    jobs: list[ReadJobRef] = Field(min_length=2, max_length=6)


class ListRuns(AgentChoice):
    tool: Literal["list_training_runs", "list_services"]
    status: Literal["active", "draft", "queued", "preparing", "running", "ready", "stopping",
                    "succeeded", "failed", "stopped", "cancelled"] | None = None
    page: StrictInt = Field(default=1, ge=1, le=1000)


class LookupServices(AgentChoice):
    tool: Literal["lookup_services"]
    query: Annotated[str, Field(min_length=1, max_length=160)]


PlatformTopic = Literal["workspace", "workspaces", "profile", "permissions", "members", "users", "services", "failed"]


class PlatformInfo(AgentChoice):
    tool: Literal["platform_info"]
    topic: PlatformTopic
    limit: StrictInt = Field(default=5, ge=1, le=10)


class MakeExperiment(AgentChoice):
    tool: Literal["propose_experiment"]
    dataset: str = Field(pattern=r"^D[0-9]{1,6}$")
    model: str = Field(pattern=r"^M[0-9]{1,6}$")
    evaluation: str | None = Field(default=None, pattern=r"^D[0-9]{1,6}$")
    device: Device = "cpu"
    epochs: StrictInt = Field(default=3, ge=1, le=20)
    batch_size: StrictInt = Field(default=8, ge=1, le=64)
    clean: StrictBool = False


class ObserveExperiment(AgentChoice):
    tool: Literal["observe_experiment"]


DataRef = Annotated[str, Field(pattern=r"^D[0-9]{1,6}$")]
ModelRef = Annotated[str, Field(pattern=r"^M[0-9]{1,6}$")]
JobRef = Annotated[str, Field(pattern=r"^J[0-9]{1,6}$")]
PrepRef = Annotated[str, Field(pattern=r"^P[0-9]{1,6}$")]
Seed = Annotated[StrictInt, Field(ge=0, le=2147483647)]


class SplitData(AgentChoice):
    tool: Literal["split_data"]
    dataset: DataRef
    seed: Seed = 42


class CleanData(AgentChoice):
    tool: Literal["clean_data"]
    dataset: DataRef
    deduplicate: StrictBool = True
    trim: StrictBool = True
    drop_unlabeled: StrictBool = False


class AugmentData(AgentChoice):
    tool: Literal["augment_data"]
    dataset: DataRef
    methods: list[Literal["flip", "brightness", "noise", "rotate", "contrast", "punctuation"]] = Field(min_length=1, max_length=5)
    seed: Seed = 42


class PublishData(AgentChoice):
    tool: Literal["publish_data"]
    preparation: PrepRef


class ObserveData(AgentChoice):
    tool: Literal["observe_data"]
    preparation: PrepRef


class CreateTrain(AgentChoice):
    tool: Literal["create_train"]
    dataset: DataRef
    model: ModelRef
    device: Device = "cpu"
    gpu: str | None = Field(default=None, pattern=r"^G[0-9]{1,6}$")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    epochs: StrictInt = Field(default=3, ge=1, le=100)
    batch_size: StrictInt = Field(default=8, ge=1, le=64)
    learning_rate: StrictFloat = Field(default=0.01, gt=0, le=1, allow_inf_nan=False)
    validation_ratio: StrictFloat = Field(default=0.2, ge=0.1, le=0.5, allow_inf_nan=False)
    max_length: StrictInt = Field(default=128, ge=32, le=512)
    lora_rank: Literal[4, 8, 16] = 4
    preemptible: StrictBool = False
    min_memory_mb: StrictInt = Field(default=0, ge=0, le=1048576)
    seed: Seed = 42


class SubmitJob(AgentChoice):
    tool: Literal["submit_job"]
    job: JobRef


class ObserveJob(AgentChoice):
    tool: Literal["observe_job"]
    job: Annotated[str, Field(pattern=r"^[JR][0-9]{1,6}$")]


class CreateEval(AgentChoice):
    tool: Literal["create_eval"]
    training: JobRef
    dataset: DataRef


AnyJobRef = Annotated[str, Field(pattern=r"^[JR][0-9]{1,6}$")]
CallRef = Annotated[str, Field(pattern=r"^C[0-9]{1,6}$")]


class CreateService(AgentChoice):
    tool: Literal["create_service"]
    model: ModelRef
    device: Device = "cpu"
    name: str = Field(min_length=1, max_length=100)


class ManageRun(AgentChoice):
    tool: Literal["deploy_service", "observe_service", "stop_run", "retry_run", "submit_draft"]
    job: AnyJobRef


class InvokeService(AgentChoice):
    tool: Literal["invoke_service"]
    job: AnyJobRef
    text: str = Field(min_length=1, max_length=1000)


class ObserveCall(AgentChoice):
    tool: Literal["observe_call"]
    call: CallRef


class ProfileChange(AgentChoice):
    tool: Literal["update_profile"]
    display_name: str = Field(min_length=1, max_length=100)


class SpaceChange(AgentChoice):
    tool: Literal["create_workspace", "rename_workspace"]
    name: str = Field(min_length=1, max_length=100)


class MemberRoleChange(AgentChoice):
    tool: Literal["change_member_role"]
    account: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}$")
    role: Literal["editor", "viewer", "annotator"]


class CopyDataset(AgentChoice):
    tool: Literal["copy_uploaded_dataset"]
    dataset: DataRef
    name: str = Field(min_length=1, max_length=100)


class PublicDatasetImport(AgentChoice):
    tool: Literal["import_public_dataset"]
    repo_id: str = Field(min_length=3, max_length=193)
    file_path: str = Field(min_length=1, max_length=240)
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    name: str = Field(min_length=1, max_length=100)
    task_type: DatasetTaskType
    column_mapping: dict[str, str | None] | None = Field(default=None, max_length=16)


class InvokeImage(AgentChoice):
    tool: Literal["invoke_image"]
    job: AnyJobRef
    dataset: DataRef
    index: StrictInt = Field(ge=0, le=49999)


class AnnotationLookup(AgentChoice):
    tool: Literal["find_annotation_sources", "find_annotation_batches"]
    query: str = Field(min_length=1, max_length=100)
    version: StrictInt | None = Field(default=None, ge=1, le=2147483647)


BatchRef = Annotated[str, Field(pattern=r"^A[0-9]{1,6}$")]


class CreateAnnotation(AgentChoice):
    tool: Literal["create_annotation"]
    dataset: DataRef
    name: str = Field(min_length=1, max_length=100)
    labels: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(default_factory=list, max_length=32)
    limit: StrictInt = Field(default=20, ge=1, le=1000)


class LabelSample(AgentChoice):
    tool: Literal["label_sample"]
    batch: BatchRef
    index: StrictInt = Field(ge=0, le=10000)
    value: str = Field(min_length=1, max_length=4000)
    submit: StrictBool = False


class ReviewAnnotation(AgentChoice):
    tool: Literal["review_annotation"]
    batch: BatchRef
    indices: list[StrictInt] = Field(min_length=1, max_length=100)
    decision: Literal["approved", "rejected"]


class PublishAnnotation(AgentChoice):
    tool: Literal["publish_annotation"]
    batch: BatchRef


class ManageMemberLifecycle(AgentChoice):
    tool: Literal["add_workspace_member", "remove_workspace_member"]
    account: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}$")
    role: Literal["editor", "viewer", "annotator"] | None = None


class ReviewWorkspaceJoin(AgentChoice):
    tool: Literal["review_workspace_join"]
    account: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}$")
    decision: Literal["approve", "reject"]


class ListWorkspaceJoins(AgentChoice):
    tool: Literal["list_workspace_joins"]


class Navigate(AgentChoice):
    tool: Literal["navigate"]
    destination: Literal["local_import", "hf_import", "models", "jobs", "resources", "data_process",
                         "manage_members", "manage_users", "manage_workspace"]


class Ask(AgentChoice):
    tool: Literal["ask"]
    question: Label


class TrainingAdvice(Input):
    epochs: StrictInt = Field(ge=1, le=100)
    batch_size: StrictInt | None = Field(default=None, ge=1, le=64)


class Finish(AgentChoice):
    tool: Literal["finish"]
    note: Label
    training_advice: TrainingAdvice | None = None


PlannerChoice = TypeAdapter(Annotated[
    FindData | ListDatasets | LookupData | LookupModels | FindModels | FindResources | FindJobs | LookupJobs | LookupServices | ListRuns | ReadJobResult | CompareJobResults | PlatformInfo | MakeExperiment | ObserveExperiment | Navigate | Ask | Finish
    | SplitData | CleanData | AugmentData | PublishData | ObserveData | CreateTrain | SubmitJob | ObserveJob | CreateEval
    | CreateService | ManageRun | InvokeService | ObserveCall | ProfileChange | SpaceChange | MemberRoleChange | CopyDataset | PublicDatasetImport | InvokeImage | AnnotationLookup | CreateAnnotation | LabelSample | ReviewAnnotation | PublishAnnotation | ManageMemberLifecycle | ReviewWorkspaceJoin | ListWorkspaceJoins,
    Field(discriminator="tool"),
])


class RunModelConfirm(Input):
    request_id: Id
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
