"""Stage 35-4：审计对象类型中文名缺失检测（26-2 残留）。

后端新增审计操作代码首段时，中文名仍需手动在 `AUDIT_OBJECT_TYPES` 里补一行，
未补时对象类型下拉显示代码本身。本测试全量扫描仓库内全部审计写入点的操作
代码首段，断言每个首段都在 `AUDIT_OBJECT_TYPES` 里有中文名——新增操作代码
未补中文名时测试失败，堵住遗漏；同时断言清单本身无重复、无空中文名、按
首段字母序排列（见开发规范 `docs/stage5/specs/M1核心开发规范.md` 的审计一节）。

扫描口径（纯静态，不依赖数据库）：
- 全部 `audit(db, actor/user, <action>, ...)` 调用：字面量、条件表达式两路、
  f-string 字面头；f-string 以变量作首段时（如 `f'{kind}.archive'`）按包围
  函数的同名参数在调用点传入的字面量解析；
- `failure_audit.ACTIONS` 的值与兜底 `'requests.failure'`；
- 直接构造 `AuditEvent(action=...)` 的字面量（如 `invitations.sweep_failed`）。
"""
import ast
from pathlib import Path

from model_platform.failure_audit import ACTIONS
from model_platform.services.audit_object_types import AUDIT_OBJECT_TYPES

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "backend" / "src" / "model_platform"


def _literal_actions(node):
    """从 audit() 的 action 参数表达式里提取静态字面操作代码。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from _literal_actions(node.body)
        yield from _literal_actions(node.orelse)
    elif isinstance(node, ast.JoinedStr):
        # f-string：只取第一个格式化值之前的字面头，如 f"jobs.priority.{old}..." 取 "jobs.priority."
        head = ""
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                head += value.value
            else:
                break
        if head:
            yield head


def _first_formatted_name(node):
    """取表达式里第一个格式化值的变量名（f'{kind}.archive' 取 'kind'），没有则返回 None。"""
    for child in ast.walk(node):
        if isinstance(child, ast.FormattedValue) and isinstance(child.value, ast.Name):
            return child.value.id
    return None


class _AuditCallVisitor(ast.NodeVisitor):
    """收集 audit()/AuditEvent() 写入点的操作代码首段与无法静态解析的调用。"""

    def __init__(self):
        self.prefixes = set()
        self.unresolved = []  # (包围函数定义节点, 变量名)
        self.func_stack = []

    def visit_FunctionDef(self, node):
        self.func_stack.append(node)
        self.generic_visit(node)
        self.func_stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "audit":
            action = None
            if len(node.args) >= 3:
                action = node.args[2]
            else:
                for keyword in node.keywords:
                    if keyword.arg == "action":
                        action = keyword.value
            if action is not None:
                found = list(_literal_actions(action))
                if found:
                    self.prefixes |= {action_code.split(".", 1)[0] for action_code in found}
                elif self.func_stack:
                    var = _first_formatted_name(action)
                    if var:
                        self.unresolved.append((self.func_stack[-1], var))
        if isinstance(node.func, ast.Name) and node.func.id == "AuditEvent":
            for keyword in node.keywords:
                if (keyword.arg == "action" and isinstance(keyword.value, ast.Constant)
                        and isinstance(keyword.value.value, str)):
                    self.prefixes.add(keyword.value.value.split(".", 1)[0])
        self.generic_visit(node)


def _resolve_unresolved(unresolved):
    """变量首段按包围函数的同名参数在调用点传入的字面量解析（如 set_archive 的 kind）。"""
    resolved = set()
    for funcdef, var in unresolved:
        params = [arg.arg for arg in funcdef.args.posonlyargs + funcdef.args.args]
        assert var in params, f"{funcdef.name} 的参数里没有 {var}，无法解析变量首段"
        index = params.index(var)
        for path in sorted(SRC.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == funcdef.name:
                    if len(node.args) > index and isinstance(node.args[index], ast.Constant):
                        resolved.add(node.args[index].value)
                    for keyword in node.keywords:
                        if keyword.arg == var and isinstance(keyword.value, ast.Constant):
                            resolved.add(keyword.value.value)
    return resolved


def collect_audit_prefixes():
    """仓库内全部审计写入点的操作代码首段集合。"""
    prefixes = set()
    unresolved = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        visitor = _AuditCallVisitor()
        visitor.visit(tree)
        prefixes |= visitor.prefixes
        unresolved.extend(visitor.unresolved)
    prefixes |= _resolve_unresolved(unresolved)
    # 失败审计映射：ACTIONS 的值与兜底 'requests.failure'（模块内全部带点字面量）
    prefixes |= {value.split(".", 1)[0] for value in ACTIONS.values()}
    failure_tree = ast.parse((SRC / "failure_audit.py").read_text(encoding="utf-8"))
    for node in ast.walk(failure_tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and "." in node.value:
            prefixes.add(node.value.split(".", 1)[0])
    return prefixes


def test_all_audit_action_prefixes_have_chinese_label():
    prefixes = collect_audit_prefixes()
    assert prefixes, "扫描应至少覆盖到一个审计操作代码首段"
    labels = {code: label for code, label in AUDIT_OBJECT_TYPES}
    missing = sorted(prefix for prefix in prefixes if prefix not in labels)
    assert not missing, f"以下审计操作代码首段在 AUDIT_OBJECT_TYPES 里没有中文名：{missing}"


def test_audit_action_prefix_inventory_matches_known_types():
    # 清单与实际写入点逐字一致：新增首段未补中文名、或清单里留了已无写入点的首段，都会失败。
    assert collect_audit_prefixes() == {code for code, _ in AUDIT_OBJECT_TYPES}


def test_audit_object_types_labels_non_empty_and_ordered():
    codes = [code for code, _ in AUDIT_OBJECT_TYPES]
    assert len(codes) == len(set(codes)), "AUDIT_OBJECT_TYPES 首段不应重复"
    assert codes == sorted(codes), "AUDIT_OBJECT_TYPES 应按首段字母序排列"
    for code, label in AUDIT_OBJECT_TYPES:
        assert isinstance(label, str) and label.strip(), f"{code} 的中文名不应为空"
