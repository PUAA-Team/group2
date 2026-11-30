# Stage 36-5：审计对象类型扫描口径扩展到 Worker 直接写库核查（35-4 残留）：
# 35-4 的全量扫描只覆盖 backend/src/model_platform；本测试把扫描口径扩展到
# 仓库内后端以外的全部 Python 代码（worker/src、scripts/、deploy/、docs/ 源码等）。
# 核查结论（2026-11-29 实测）：
# - 除后端外没有任何地方直接构造 AuditEvent 或直写 audit_events 表；
# - scripts/ 里 4 个运维脚本的 audit() 调用走的都是后端同一 helper
#   （model_platform.services.common.audit），其操作代码首段也都在
#   AUDIT_OBJECT_TYPES 里有中文名；
# - Worker（worker/src）只经 HTTP API（urllib）向控制器上报，无数据库驱动、
#   无审计写入，审计事件不可能由 Worker 直接写库。
# 因此本轮不改生产代码，核查结论钉成测试；若将来有新脚本或新进程直接写审
# 计表，第一项测试即失败，需把新的写入点纳入 35-4 的扫描口径。
import ast
from pathlib import Path

from model_platform.services.audit_object_types import AUDIT_OBJECT_TYPES

ROOT = Path(__file__).resolve().parents[2]
# 后端树不纳入本扫描：backend/src 由 35-4 覆盖；backend/tests 是测试脚手架，
# 在测试库里直接构造 AuditEvent 行作种子数据，不是生产写入点。
EXCLUDED_TOP_DIRS = {"backend", ".git", ".venv", "node_modules", "dist"}
EXCLUDED_DIR_NAMES = {"__pycache__"}


def _python_files_outside_backend():
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if rel.parts[0] in EXCLUDED_TOP_DIRS:
            continue
        if any(part in EXCLUDED_DIR_NAMES for part in rel.parts):
            continue
        yield path


def _parse(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _literal_actions(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from _literal_actions(node.body)
        yield from _literal_actions(node.orelse)


def test_no_direct_audit_event_construction_outside_backend():
    """后端以外：无 AuditEvent() 直接构造、无 audit_events 表名直写。"""
    direct = []
    for path in _python_files_outside_backend():
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id == "AuditEvent":
                direct.append(f"{path.relative_to(ROOT)}: AuditEvent()")
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and "audit_events" in node.value:
                direct.append(f"{path.relative_to(ROOT)}: 含 audit_events 字面量")
    assert not direct, "后端以外发现直接写审计表的代码，需纳入 35-4 扫描口径：\n" + "\n".join(direct)


def test_script_audit_calls_use_backend_helper_and_prefixes_have_labels():
    """scripts/ 的 audit() 调用必须走后端同一 helper，且首段都有中文名。"""
    labels = {code for code, _ in AUDIT_OBJECT_TYPES}
    found = {}  # 文件名 -> 首段集合
    for path in _python_files_outside_backend():
        tree = _parse(path)
        calls = [node for node in ast.walk(tree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                 and node.func.id == "audit"]
        if not calls:
            continue
        # 该文件必须从后端 helper 导入 audit（不是本地重实现）。
        helper_import = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "model_platform.services.common"
            and any(alias.name == "audit" for alias in node.names)
            for node in ast.walk(tree))
        assert helper_import, f"{path.relative_to(ROOT)} 调 audit() 但未从后端 helper 导入"
        prefixes = set()
        for node in calls:
            action = node.args[2] if len(node.args) >= 3 else next(
                (kw.value for kw in node.keywords if kw.arg == "action"), None)
            assert action is not None, f"{path.relative_to(ROOT)} 的 audit() 调用无 action 参数"
            literals = list(_literal_actions(action))
            assert literals, f"{path.relative_to(ROOT)} 的 audit() action 不是静态字面量"
            prefixes |= {code.split(".", 1)[0] for code in literals}
        found[path.name] = prefixes
    # 钉住当前已核实的调用点：新增脚本 audit() 调用时本断言失败，需复核后更新。
    assert found == {
        "cloud_gpu_demo.py": {"resources"},
        "prepare_local_demo.py": {"groups", "users"},
        "rollout_qwen_contract.py": {"resources"},
        "run_public_experiments.py": {"datasets", "models", "projects"},
    }, f"后端以外的 audit() 调用点变了，需复核：{found}"
    missing = sorted(prefix for prefixes in found.values() for prefix in prefixes
                     if prefix not in labels)
    assert not missing, f"脚本 audit() 的以下首段在 AUDIT_OBJECT_TYPES 里没有中文名：{missing}"


def test_worker_never_writes_audit_directly():
    """Worker 只经 HTTP API 上报：无审计引用、无数据库驱动导入。"""
    worker_src = ROOT / "worker" / "src"
    assert worker_src.is_dir(), "worker/src 不存在，扫描范围假设已变"
    banned = ("audit", "sqlalchemy", "sqlite3", "psycopg", "create_engine", "sessionmaker")
    hits = []
    for path in sorted(worker_src.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        for token in banned:
            if token in lowered:
                hits.append(f"{path.relative_to(ROOT)}: 含 {token!r}")
    assert not hits, "Worker 出现审计/数据库直写痕迹，需复核：\n" + "\n".join(hits)
