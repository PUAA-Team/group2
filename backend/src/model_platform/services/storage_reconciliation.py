# 存储对账清理（阶段 24-1，23-3 残留）：
# 磁盘清理发生在数据库提交之后，若进程在提交后、删文件前崩溃，
# 会留下无记账的孤儿文件。本模块扫描空间存储目录，与 StoredObject
# 记账逐项比对，列出无记账文件，支持 dry-run 预览与确认后清理；
# 清理动作记审计。资产删除仍只按记账 key 逐个删文件，不设目录兜底；
# 空间级删除保留“目录名含路径分隔符跳过移除”的保护（见 workspace_lifecycle）。
import heapq
import re
from itertools import islice
from pathlib import Path

from sqlalchemy import select

from ..database import aware
from ..errors import Problem
from ..governance_models import StoredObject
from ..models import AuditEvent, Workspace
from .common import audit, commit
from .file_storage import delete_object

# 跳过暂存清单上限（stage 36-3，35-5 残留）：进行中上传多时暂存文件可
# 很大，skipped 只保留按 storage_key 排序的前这么多条，另以
# skipped_count 返回全量总数；前端只用总数展示统计条与提示，不渲染清单。
_SKIPPED_LIMIT = 100

# 缺失记账清单上限（stage 37-1，36-3 残留）：记账行多且磁盘文件被
# 大量清理后缺失记账可很大，missing 只保留按 storage_key 排序的前
# 这么多条，另以 missing_count 返回全量总数；前端只渲染前 20 条，
# 统计条与“共 N 条”提示读总数。
_MISSING_LIMIT = 100

# 进行中上传的暂存文件：write_atomic 的默认 .upload 后缀，以及
# 并发隔离的 {execution.id}.{uuid}.zip 命名。正在上传时对账若误删
# 会打断上传，因此一律跳过清理（不计入孤儿），仅在 skipped 中列出；
# 中断上传留下的暂存文件仍由工作空间删除（23-3）兜底清理。
_STAGED_NAME = re.compile(r"^[^/\\]+\.[0-9a-f]{32}\.[^/\\]+$")


def _is_staged_upload(path: Path) -> bool:
    return path.suffix == ".upload" or bool(_STAGED_NAME.match(path.name))


def _iter_files_sorted(root):
    """按完整路径字符串排序惰性产出 root 下全部文件。

    堆里只持有待展开的目录条目与当前目录的条目，不持有全量清单；
    每次弹出字典序最小的路径，目录则展开其子条目入堆、文件则产出。
    产出顺序与 storage_key（相对存储根目录的 posix 路径）的字符串
    排序一致，因此孤儿分页的顺序与旧的全量 sorted(rglob) 做法一致；
    符号链接目录不跟随（与 Path.rglob 默认行为一致）。
    """
    heap = []

    def _push_children(dirpath):
        try:
            children = sorted(dirpath.iterdir(), key=lambda child: child.as_posix())
        except OSError:
            return
        for child in children:
            heapq.heappush(heap, (child.as_posix(), child))

    _push_children(root)
    while heap:
        _, path = heapq.heappop(heap)
        if path.is_dir() and not path.is_symlink():
            _push_children(path)
        elif path.is_file():
            yield path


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
    本页，orphan_count/orphan_size_bytes 仍为全量总数。
    跳过暂存（stage 36-3）：skipped 只保留按 storage_key 排序的前
    `_SKIPPED_LIMIT` 条，skipped_count 为全量总数，前端只用总数展示。
    缺失记账（stage 37-1）：missing 只保留按 storage_key 排序的前
    `_MISSING_LIMIT` 条，missing_count 为全量总数，前端只渲染前 20 条、
    提示读总数。
    分批遍历（stage 35-5）：磁盘按 storage_key 排序惰性走访，每批
    `settings.storage_scan_batch_size` 条路径，批内比对记账、批间不持有全量清单；
    孤儿计数与总大小流式累加，只保留所取页内的孤儿条目；缺失记账
    由记账集合逐个划掉磁盘上见到的 key 得到，不再建磁盘全量字典。
    """
    root = workspace_storage_root(settings, workspace_id)
    recorded = set(db.scalars(select(StoredObject.storage_key).where(
        StoredObject.workspace_id == workspace_id)))
    storage_root = settings.storage_dir.resolve()
    unseen = set(recorded)  # 记账里尚未在磁盘上见到的 key；最后剩下的就是缺失记账
    skipped: list[dict] = []
    skipped_count = 0
    orphans: list[dict] = []
    orphan_count = 0
    orphan_size_bytes = 0
    orphan_index = 0  # 全局孤儿序号（按 storage_key 排序），用于取页
    page_end = None if orphan_limit is None else orphan_offset + orphan_limit
    if root.is_dir():
        iterator = _iter_files_sorted(root)
        while True:
            batch = list(islice(iterator, settings.storage_scan_batch_size))
            if not batch:
                break
            for path in batch:
                key = path.relative_to(storage_root).as_posix()
                if _is_staged_upload(path):
                    skipped_count += 1
                    if len(skipped) < _SKIPPED_LIMIT:
                        skipped.append({"storage_key": key,
                                        "reason": "进行中的上传暂存文件"})
                    continue
                if key in recorded:
                    unseen.discard(key)
                    continue
                size = path.stat().st_size
                orphan_count += 1
                orphan_size_bytes += size
                if orphan_offset <= orphan_index and (page_end is None or orphan_index < page_end):
                    orphans.append({"storage_key": key, "size_bytes": size})
                orphan_index += 1
    missing = sorted(unseen)
    missing_count = len(missing)
    return {"workspace_id": workspace_id, "orphans": orphans,
            "missing": missing[:_MISSING_LIMIT],
            "skipped": skipped, "skipped_count": skipped_count, "orphan_count": orphan_count,
            "orphan_offset": orphan_offset, "orphan_limit": orphan_limit,
            "missing_count": missing_count, "orphan_size_bytes": orphan_size_bytes}


def _prune_empty_parents(path: Path, root: Path):
    """删文件后自底向上清理空目录，停在空间根目录，不删除根目录本身。"""
    parent = path.parent
    while parent != root and parent.is_relative_to(root):
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def _failure_detail(exc: Exception) -> dict:
    """清理失败原因（stage 31-3，28-4 残留）：异常类型 + 消息摘要。

    只保留可读的失败原因，不把完整堆栈或原始异常对象返回给前端；
    消息过长截断为 200 字符，空消息时以异常类型本身作原因。
    """
    error_type = type(exc).__name__
    reason = str(exc).strip()
    if not reason:
        reason = error_type
    elif len(reason) > 200:
        reason = reason[:200] + "…"
    return {"error_type": error_type, "reason": reason}


def reconcile_workspace_storage(db, settings, actor, workspace_id, *, dry_run=True, limit=100, offset=0,
                                skip_keys=()):
    """空间存储对账：dry_run 只预览；确认后删除孤儿文件并记审计。

    缺失记账（记账有、磁盘无）只报告不处理：记账行由资产删除流程
    负责清理，对账不擅自删行；失败的单个文件记入 failed，不中断其余清理。
    分页/分批（stage 28-4）：预览按 limit/offset 取页；清理只删排序后
    前 limit 个孤儿（offset 不参与清理），返回 remaining_orphan_count
    （仍在磁盘的孤儿数，含删除失败的文件），前端据此继续下一批。
    失败跳过（stage 31-3）：skip_keys 里的孤儿本轮不尝试删除，改记入
    skipped_failed（仍在磁盘，仍计入 remaining_orphan_count）；不传
    skip_keys 时重复清理会再次尝试同一批失败文件。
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
        result["skipped_failed"] = []
        result["remaining_orphan_count"] = result["orphan_count"]
        return result
    # 清理始终从剩余孤儿的头部取一批，与 offset 无关。
    result = scan_workspace_storage(db, settings, workspace_id, orphan_limit=limit)
    result["dry_run"] = dry_run
    root = workspace_storage_root(settings, workspace_id)
    skipped = set(skip_keys or ())
    deleted = 0
    failed: list[dict] = []
    skipped_failed: list[dict] = []
    for item in result["orphans"]:
        key = item["storage_key"]
        if key in skipped:
            # 上次失败的文件本轮不再重试：不删、不记失败，只报告跳过。
            skipped_failed.append({"storage_key": key})
            continue
        try:
            # delete_object 内部吞掉 unlink 失败，因此以文件是否仍存在为准。
            delete_object(settings, key)
            if (settings.storage_dir / key).exists():
                raise OSError("文件删除后仍存在")
            deleted += 1
        except Exception as exc:  # noqa: BLE001 - 单个文件失败不中断其余清理
            failed.append({"storage_key": key, **_failure_detail(exc)})
            continue
        _prune_empty_parents(settings.storage_dir / key, root)
    if deleted or failed:
        # 失败记录持久化（stage 32-5，31-3 残留）：清理计数与失败清单
        # （含异常类型与原因摘要）记入本次 storage.reconcile 审计事件的
        # 详情里，对账页进页时读回最近一次失败记录展示；全部失败、一个未
        # 删时同样记账，否则该次清理不留任何记录、刷新后无从查起。
        audit(db, actor, "storage.reconcile", workspace_id, workspace_id, details={
            "deleted_count": deleted,
            "failed": failed,
            "skipped_failed": [item["storage_key"] for item in skipped_failed],
            "remaining_orphan_count": result["orphan_count"] - deleted,
        })
        commit(db)
    result["deleted_count"] = deleted
    result["failed"] = failed
    result["skipped_failed"] = skipped_failed
    result["remaining_orphan_count"] = result["orphan_count"] - deleted
    return result


def _still_on_disk(storage_dir, key):
    """核对失败文件是否仍在磁盘（stage 33-2，32-5 残留）。

    失败清单记在审计事件详情里是清理当时的快照；文件若在清理后经
    其他路径（资产删除等）被删掉，下一次清理前不应再显示在“上次清理
    失败”分区里。只在确认文件已不在磁盘时过滤；路径无法解析、越界
    或读盘异常时一律保留记录，不静默丢弃。
    """
    root = Path(storage_dir).resolve()
    try:
        path = (root / (key or "")).resolve()
    except (OSError, RuntimeError, ValueError):
        return True
    if not path.is_relative_to(root):
        return True
    try:
        path.stat()
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    return True


def latest_reconcile_failures(db, settings, workspace_id):
    """读回最近一次清理的失败清单（stage 32-5，31-3 残留；33-2 按磁盘现状核对）。

    取最近一条 storage.reconcile 审计事件的详情：失败清单、跳过的
    失败文件、清理计数与剩余数；无记录或最近一次清理无失败时返回空
    清单（对账页进页即展示，不依赖当次会话内存；最近一次清理成功时
    旧失败不再展示——那些文件已删，不再是失败）。
    33-2：读回时按 storage_key 核对磁盘现状，已不在磁盘的文件不再
    返回（清理后经其他路径被删的文件，不再出现在“上次清理失败”
    分区里）；核对失败时保留原记录。deleted_count 仍是该次清理当时的
    计数，不随核对改写；remaining_orphan_count 自 34-2 起同样按磁盘现状
    核对——历史剩余数减去两路清单里已确认不在磁盘的文件数（下限 0），
    否则分区里的失败数与该计数可能不一致。审计事件详情里的原始记录
    不变（核对只影响读回，不改写历史）。
    """
    if db.get(Workspace, workspace_id) is None:
        raise Problem(404, "NOT_FOUND", "工作空间不存在")
    event = db.scalar(select(AuditEvent).where(
        AuditEvent.action == "storage.reconcile",
        AuditEvent.workspace_id == workspace_id,
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1))
    if event is None:
        return {"workspace_id": workspace_id, "failed": [], "skipped_failed": [],
                "deleted_count": 0, "remaining_orphan_count": 0, "reconciled_at": None}
    details = event.details or {}
    raw_failed = details.get("failed") or []
    raw_skipped = details.get("skipped_failed") or []
    failed = [item for item in raw_failed
              if _still_on_disk(settings.storage_dir, item.get("storage_key") or "")]
    skipped = [{"storage_key": key} for key in raw_skipped
               if _still_on_disk(settings.storage_dir, key)]
    # stage 34-2：两路清单里已确认不在磁盘的文件不再计入剩余数；核对失败
    # 时 _still_on_disk 返回 True（保留记录），不扣减，不会把仍在磁盘的
    # 文件误算成已删。
    gone = (len(raw_failed) - len(failed)) + (len(raw_skipped) - len(skipped))
    remaining = max(0, (details.get("remaining_orphan_count") or 0) - gone)
    return {"workspace_id": workspace_id,
            "failed": failed,
            "skipped_failed": skipped,
            "deleted_count": details.get("deleted_count") or 0,
            "remaining_orphan_count": remaining,
            "reconciled_at": aware(event.created_at).isoformat() if event.created_at else None}
