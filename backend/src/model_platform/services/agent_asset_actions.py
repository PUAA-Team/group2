"""Consent-bound platform intake and image inputs. No external model receives object bytes."""
from base64 import b64encode
from datetime import timedelta
from hashlib import sha256
from pathlib import PurePosixPath

from sqlalchemy import update

from ..assistant_models import AdaptiveAgentRun as Run
from ..database import new_id, utcnow
from ..errors import Problem
from ..job_models import ServiceCall
from ..job_schemas import CallInput
from ..models import Dataset, DatasetVersion, User
from ..schemas import HfDatasetImport
from . import agent_annotation_actions, agent_authorization, agent_membership_actions, workflow_hf
from .common import audit, commit
from .data_samples import image_sample, read_source
from .datasets import store_versions
from .hf_datasets import source_url
from .platform_settings import dataset_limits
from .service_calls import create_call

DATA_READ = ("datasets.read",)
DATA_WRITE = (*DATA_READ, "datasets.write")
ACTIONS = {
    "copy_uploaded_dataset": DATA_WRITE,
    "import_public_dataset": DATA_WRITE,
    "invoke_image": (*DATA_READ, "services.read", "services.invoke"),
    **agent_annotation_actions.ACTIONS, **agent_membership_actions.ACTIONS,
}
WRITE = {"copy_uploaded_dataset", "import_public_dataset", "invoke_image"} | agent_annotation_actions.WRITE | agent_membership_actions.WRITE
TOOLS = {
    "copy_uploaded_dataset": {"dataset": "已上传且校验的本空间数据版本 D", "name": "新数据集名称"},
    "import_public_dataset": {"repo_id": "公开 HF 数据集 org/name", "file_path": "仓库内 CSV/JSONL/ZIP 文件",
        "revision": "用户指定的 40 位小写提交 SHA", "name": "新数据集名称", "task_type": "数据任务类型",
        "column_mapping": "可选列映射，不传数据内容"},
    "invoke_image": {"job": "本人已就绪图像服务 R/J", "dataset": "本空间图像版本 D", "index": "用户选择的从0起样本下标"},
    **agent_annotation_actions.TOOLS, **agent_membership_actions.TOOLS,
}


def _done_data(db, actor, run, tool, dataset, version, *, fingerprint=None):
    from .adaptive_agent import _alias, _observe
    part = (version.provenance or {}).get("partition")
    part = part if part in {"train", "test", "validation"} else "unassigned"
    binding = {"id": version.id, "sha256": version.sha256, "task_type": dataset.task_type, "partition": part}
    ref = _alias(run, "D", binding)
    if fingerprint:
        links = dict(run.memory.get("intake_receipts", {}))
        links[fingerprint] = version.id
        run.memory = {**run.memory, "intake_receipts": dict(list(links.items())[-32:])}
    row = {"ref": ref, "task_type": dataset.task_type, "version": version.number,
           "partition": part, "samples": version.sample_count}
    _observe(run, tool, {"status": "available", **row}, card={
        "kind": "datasets", "title": "已入库数据版本",
        "rows": [{**row, "title": dataset.name, "path": "/datasets/" + dataset.id}],
    })
    audit(db, actor, "agent.adaptive.tool." + tool, run.id, run.workspace_id)


def _receipt(db, actor, run, tool, key):
    found = run.memory.get("intake_receipts", {}).get(key)
    version = db.get(DatasetVersion, found) if found else None
    asset = db.get(Dataset, version.dataset_id) if version else None
    if asset and not asset.archived and asset.workspace_id == run.workspace_id and version.status == "available":
        _done_data(db, actor, run, tool, asset, version)
        commit(db)
        return True
    return False


def _copy(db, settings, actor, run, choice):
    from .direct_agent_tools import _approve, _data, _data_info
    asset, version = _data(db, run, choice.dataset)
    key = "local:" + version.id + ":" + choice.name
    if _receipt(db, actor, run, choice.tool, key):
        return
    if not _approve(db, run, choice, {"已上传来源": _data_info(asset, version), "新数据集": choice.name,
                                    "效果": "从当前空间的现有验证文件复制，不读电脑、不外发、不修改来源"}):
        return
    _, content = read_source(settings, asset, version)
    provenance = {"operation": "agent_local_copy", "source_version_id": version.id}
    part = (version.provenance or {}).get("partition")
    if part in {"train", "validation", "test"}:
        provenance["partition"] = part
    dataset = Dataset(id=new_id("dat"), workspace_id=run.workspace_id, name=choice.name, task_type=asset.task_type)
    db.add(dataset)
    db.flush()
    audit(db, actor, "datasets.create", dataset.id, run.workspace_id)
    store_versions(db, settings, actor, dataset, [(version.filename, content, provenance)], finalize=lambda versions:
        _done_data(db, actor, run, choice.tool, dataset, versions[0], fingerprint=key))


def _hf_payload(choice):
    return HfDatasetImport(**choice.model_dump(exclude={"tool", "progress"}))


def _fetch(db, settings, actor, run, choice):
    from .adaptive_agent import _event, _state
    from .direct_agent_tools import _approve
    payload = _hf_payload(choice)
    path = PurePosixPath(payload.file_path)
    if path.suffix.lower() not in {".csv", ".jsonl", ".zip"}:
        raise Problem(422, "INVALID_HF_SOURCE", "公开文件仅接受 CSV、JSONL 或平台兼容 ZIP")
    url = source_url(payload.repo_id, payload.file_path, payload.revision)
    key = "hf:" + sha256(payload.model_dump_json().encode()).hexdigest()
    if _receipt(db, actor, run, choice.tool, key):
        return
    limits = dataset_limits(db, settings)
    cap = min(limits.max_upload_bytes, 10 * 1024 * 1024)
    summary = {"公开读取": url, "提交": payload.revision, "最大字节数": cap, "最大样本数": limits.max_samples,
               "列映射": payload.column_mapping or {}, "新数据集": payload.name, "类型": payload.task_type,
               "效果": "只发不含凭据的公开下载请求；通过校验后存入本空间"}
    if not _approve(db, run, choice, summary):
        return
    run.pending = {"tool": choice.tool, "choice": choice.model_dump(mode="json", exclude={"progress"}),
                   "max_bytes": cap, "fingerprint": key, "retention": (utcnow() + timedelta(seconds=90)).isoformat()}
    _event(run, "已批准读取固定版本的公开文件", tool=choice.tool)
    # Leave the transaction before starting I/O; after a lost lease no automatic re-download.
    _state(run, "fetching_hf", 90)
    commit(db)


def finish_public_import(sessions, settings, run_id, revision, raw, cap):
    from .adaptive_agent import _fail, _access
    from .direct_agent_tools import check
    from ..adaptive_schemas import PublicDatasetImport

    def claim(db):
        db.execute(update(Run).where(Run.id == run_id).values(revision=Run.revision).execution_options(synchronize_session=False))
        run = db.get(Run, run_id, populate_existing=True)
        if run and run.revision == revision and run.state == "fetching_hf":
            return run

    try:
        choice = PublicDatasetImport.model_validate(raw)
        payload = _hf_payload(choice)
        content, provenance = workflow_hf.fetch_public(settings, payload, cap)
        with sessions() as db:
            run = claim(db)
            if not run:
                return
            actor = db.get(User, run.actor_id)
            _access(db, actor, run.workspace_id)
            check(db, actor, run, choice.tool)
            key = run.pending["fingerprint"]
            limits = dataset_limits(db, settings)
            if len(content) > limits.max_upload_bytes:
                raise Problem(413, "FILE_TOO_LARGE", "下载期间上传上限已变更")
            workflow_hf.import_public(db, limits, actor, run.workspace_id, payload, content, provenance,
                finalize=lambda versions: _done_data(db, actor, run, choice.tool, db.get(Dataset, versions[0].dataset_id),
                                                     versions[0], fingerprint=key))
    except Exception as error:
        with sessions() as db:
            run = claim(db)
            if run:
                _fail(run, error)
                commit(db)


def _image(db, settings, actor, run, choice):
    from .adaptive_agent import _alias, _messages, _observe
    from .agent_platform_actions import _job
    from .direct_agent_tools import _approve, _data, _data_info
    job = _job(db, actor, run, choice.job, service=True)
    asset, version = _data(db, run, choice.dataset)
    if (job.status != "ready" or (job.snapshot or {}).get("task_type") != "image_classification"
            or asset.task_type != "image_classification" or choice.index >= version.sample_count):
        raise Problem(422, "INPUT_MISMATCH", "请选择同空间的有效图像样本和本人的就绪图像服务")
    user = next((item for item in reversed(_messages(run)) if item["role"] == "user"), {})
    key = sha256(repr(("image", user.get("key"), user.get("at"), version.id, choice.index, job.id)).encode()).hexdigest()
    for ref, row in run.memory["catalog"].items():
        if ref.startswith("C") and row.get("key") == key and db.get(ServiceCall, row["id"]):
            _observe(run, choice.tool, {"call": ref, "status": "accepted", "reused": True})
            return commit(db)
    revision = job.revision
    if not _approve(db, run, choice, {"图像版本": _data_info(asset, version), "样本下标": choice.index,
                                     "服务": job.name, "服务修订": revision, "效果": "一次内部预测，图片不发给外部模型"}):
        return
    content, _ = image_sample(settings, asset, version, choice.index)
    if len(content) > 1_125_000:
        raise Problem(413, "FILE_TOO_LARGE", "样本超过服务图像大小限制")
    def done(call):
        ref = _alias(run, "C", {"id": call.id, "job_id": job.id, "key": key})
        _observe(run, choice.tool, {"call": ref, "status": "accepted"})
        audit(db, actor, "agent.adaptive.tool." + choice.tool, run.id, run.workspace_id)
    create_call(db, actor, job, CallInput(image_base64=b64encode(content).decode("ascii")),
                expected_revision=revision, finalize=done)


def execute(db, settings, actor, run, choice, alias):
    if choice.tool in {"find_annotation_sources", "find_annotation_batches", "list_workspace_joins"}:
        from .adaptive_agent import TOOL_PRIVILEGES, _tool_prompt, _valid_once
        capability = TOOL_PRIVILEGES[choice.tool]
        summary = {"查询": choice.model_dump(mode="json", exclude={"progress", "tool"}),
                   "范围": "本空间当前权限；名称、源样本和名单不外发"}
        if not _valid_once(run, choice, summary) and not agent_authorization.consume_workflow_grant(
                db, actor, run.workspace_id, capability):
            _tool_prompt(db, run, choice, summary, True)
            return
    if choice.tool in agent_membership_actions.ACTIONS:
        return agent_membership_actions.execute(db, actor, run, choice)
    if choice.tool in agent_annotation_actions.ACTIONS:
        return agent_annotation_actions.execute(db, settings, actor, run, choice, alias)
    if choice.tool == "copy_uploaded_dataset":
        return _copy(db, settings, actor, run, choice)
    if choice.tool == "import_public_dataset":
        return _fetch(db, settings, actor, run, choice)
    if choice.tool == "invoke_image":
        return _image(db, settings, actor, run, choice)
    raise Problem(403, "AGENT_TOOL_NOT_OFFERED", "此工具未提供")
