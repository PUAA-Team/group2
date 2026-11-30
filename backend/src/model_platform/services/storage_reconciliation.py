# 存储对账清理（阶段 24-1，23-3 残留）：
# 磁盘清理发生在数据库提交之后，若进程在提交后、删文件前崩溃，
# 会留下无记账的孤儿文件。本模块扫描空间存储目录，与 StoredObject
# 记账逐项比对，列出无记账文件，支持 dry-run 预览与确认后清理；
# 清理动作记审计。资产删除仍只按记账 key 逐个删文件，不设目录兜底；
# 空间级删除保留“目录名含路径分隔符跳过移除”的保护（见 workspace_lifecycle）。
import re
from pathlib import Path

from sqlalchemy import select

from ..errors import Problem
from ..governance_models import StoredObject
from ..models import Workspace
from .common import audit, commit
from .file_storage import delete_object

# 进行中上传的暂存文件：write_atomic 的默认 .upload 后缀，以及
# 并发隔离的 {execution.id}.{uuid}.zip 命名。正在上传时对账若误删
# 会打断上传，因此一律跳过清理（不计入孤儿），仅在 skipped 中列出；
# 中断上传留下的暂存文件仍由工作空间删除（23-3）兜底清理。
_STAGED_NAME = re.compile(r"^[^/\\]+\.[0-9a-f]{32}\.[^/\\]+$")


def _is_staged_upload(path: Path) -> bool:
    return path.suffix == ".upload" or bool(_STAGED_NAME.match(path.name))


def workspace_storage_root(settings, workspace_id):
    """空间存储目录；标识含路径分隔符时拒绝，避免越出存储根目录。"""
    if not workspace_id or "/" in workspace_id or "\\" in workspace_id:
        raise Problem(422, "VALIDATION_ERROR", "工作空间标识无效")
    return settings.storage_dir / workspace_id


def scan_workspace_storage(db, settings, workspace_id, *, orphan_limit=100, orphan_offset=0):
    """扫描空间目录并与记账比对。

    返回孤儿文件（磁盘有、记账无）、缺失记账（记账有、磁盘无）与
    跳过的进行中上传暂存文件。只读，不删文件、不写审计。
    孤儿列表按 storage_key 排序后分页返回（stage 28-4）：orphans 只含
    本页，orphan_count/orphan_size_bytes 仍为全量总数；扫描本身仍是
    全目录遍历（大空间分页/异步扫描见后续阶段）。
    """
    root = workspace_storage_root(settings, workspace_id)
    recorded = set(db.scalars(select(StoredObject.storage_key).where(
        StoredObject.workspace_id == workspace_id)))
    storage_root = settings.storage_dir.resolve()
    on_disk: dict[str, Path] = {}
    skipped: list[dict] = []
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if _is_staged_upload(path):
                skipped.append({"storage_key": path.relative_to(storage_root).as_posix(),
                                "reason": "进行中的上传暂存文件"})
                continue
            on_disk[path.relative_to(storage_root).as_posix()] = path
    all_orphans = sorted(set(on_disk) - recorded)
    page = all_orphans[orphan_offset:orphan_offset + orphan_limit] if orphan_limit is not None else all_orphans[orphan_offset:]
    orphans = [{"storage_key": key, "size_bytes": on_disk[key].stat().st_size} for key in page]
    missing = sorted(recorded - set(on_disk))
    return {"workspace_id": workspace_id, "orphans": orphans, "missing": missing,
            "skipped": skipped, "orphan_count": len(all_orphans),
            "orphan_offset": orphan_offset, "orphan_limit": orphan_limit,
            "missing_count": len(missing), "orphan_size_bytes": sum(
                on_disk[key].stat().st_size for key in all_orphans)}


def _prune_empty_parents(path: Path, root: Path):
    """删文件后自底向上清理空目录，停在空间根目录，不删除根目录本身。"""
    parent = path.parent
    while parent != root and parent.is_relative_to(root):
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def reconcile_workspace_storage(db, settings, actor, workspace_id, *, dry_run=True, limit=100, offset=0):
    """空间存储对账：dry_run 只预览；确认后删除孤儿文件并记审计。

    缺失记账（记账有、磁盘无）只报告不处理：记账行由资产删除流程
    负责清理，对账不擅自删行；失败的单个文件记入 failed，不中断其余清理。
    分页/分批（stage 28-4）：预览按 limit/offset 取页；清理只删排序后
    前 limit 个孤儿（offset 不参与清理），返回 remaining_orphan_count
    （仍在磁盘的孤儿数，含删除失败的文件），前端据此继续下一批。
    """
    # 先校验标识（含路径分隔符直接 422），再查工作空间是否存在。
    workspace_storage_root(settings, workspace_id)
    if db.get(Workspace, workspace_id) is None:
        raise Problem(404, "NOT_FOUND", "工作空间不存在")
    if dry_run:
        result = scan_workspace_storage(db, settings, workspace_id,
                                        orphan_limit=limit, orphan_offset=offset)
        result["dry_run"] = dry_run
        result["deleted_count"] = 0
        result["failed"] = []
        result["remaining_orphan_count"] = result["orphan_count"]
        return result
    # 清理始终从剩余孤儿的头部取一批，与 offset 无关。
    result = scan_workspace_storage(db, settings, workspace_id, orphan_limit=limit)
    result["dry_run"] = dry_run
    root = workspace_storage_root(settings, workspace_id)
    deleted = 0
    failed: list[dict] = []
    for item in result["orphans"]:
        key = item["storage_key"]
        try:
            # delete_object 内部吞掉 unlink 失败，因此以文件是否仍存在为准。
            delete_object(settings, key)
            if (settings.storage_dir / key).exists():
                raise OSError("文件删除后仍存在")
            deleted += 1
        except Exception as exc:  # noqa: BLE001 - 单个文件失败不中断其余清理
            failed.append({"storage_key": key, "reason": str(exc)})
            continue
        _prune_empty_parents(settings.storage_dir / key, root)
    if deleted:
        audit(db, actor, "storage.reconcile", workspace_id, workspace_id)
        commit(db)
    result["deleted_count"] = deleted
    result["failed"] = failed
    result["remaining_orphan_count"] = result["orphan_count"] - deleted
    return result
