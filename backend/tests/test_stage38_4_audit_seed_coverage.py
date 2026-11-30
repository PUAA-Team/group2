"""Stage 38-4：审计对象类型覆盖测试口径扩展到测试脚手架种子（36-5 残留）。

35-4 的覆盖测试只扫描后端生产代码里的审计写入点，`backend/tests/` 测试
脚手架在测试库里直接构造 `AuditEvent` 行作种子数据，不在扫描口径内。
本测试把种子构造也纳入覆盖：

- 测试内的直接构造只允许出现在种子 helper 里（函数名以 `seed` 开头或
  以 `_insert` 开头，如 `seed`/`seed_fixed_ids`/`_insert`/`_insert_new_event`），
  测试函数体内不得直接构造 `AuditEvent`（中途插入的新事件也要走 helper，
  见 29-5/31-2/34-1/35-1 的 `_insert_new_event`）；
- 种子动作的首段同样要有中文名：种子动作首段须在 `AUDIT_OBJECT_TYPES`
  里有中文名，唯一例外是 `newthing`——26-2 故意用它作“清单外首段”夹具，
  验证未知首段自动补进下拉且标签显示代码本身；例外只认 26-2 文件，别的
  文件出现 `newthing` 同样失败。

扫描口径（纯静态，不依赖数据库）：对 `action=` 关键字参数按字面量、
条件表达式两路、for 循环元组列表、函数参数默认值（含同一文件内调用点
传入的字面量）四路解析；解析不到的变量动作直接失败，不静默放过。
"""
import ast
from pathlib import Path

from model_platform.services.audit_object_types import AUDIT_OBJECT_TYPES

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "backend" / "tests"

# 种子 helper 命名口径：seed* 与 _insert*（含 _insert_new_event）。
SEED_HELPER_PREFIXES = ("seed", "_insert")
# 唯一允许无中文名的种子首段：26-2 的故意夹具（清单外首段自动补进下拉）。
# 只认该文件，其他文件出现同样失败。
SEED_PREFIX_EXCEPTION = ("newthing", "test_stage26_2_audit_object_types.py")


def _is_seed_helper(name):
    return name.startswith(SEED_HELPER_PREFIXES)


def _literal_strs(node):
    """从表达式里提取静态字符串字面量（字面量 / 条件表达式两路）。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from _literal_strs(node.body)
        yield from _literal_strs(node.orelse)


def _resolve_name_action(funcdef, var, path):
    """解析种子 helper 内变量动作的字面量取值。

    覆盖仓库内现有的四种写法：条件表达式赋值、for 循环元组列表、函数参数
    默认值、同一文件内调用点传入的字面量；解析不到时返回空集合，调用方
    据此直接失败（不静默放过）。
    """
    found = set()
    for node in ast.walk(funcdef):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == var:
                    found |= set(_literal_strs(node.value))
        elif isinstance(node, ast.For):
            target = node.target
            if (isinstance(target, ast.Tuple)
                    and isinstance(node.iter, ast.List)):
                names = [elt.id for elt in target.elts
                         if isinstance(elt, ast.Name)]
                if var in names:
                    index = names.index(var)
                    for item in node.iter.elts:
                        if (isinstance(item, ast.Tuple)
                                and len(item.elts) > index
                                and isinstance(item.elts[index], ast.Constant)
                                and isinstance(item.elts[index].value, str)):
                            found.add(item.elts[index].value)
    params = funcdef.args.posonlyargs + funcdef.args.args
    names = [arg.arg for arg in params]
    if var in names:
        index = names.index(var)
        defaults = funcdef.args.defaults
        default_index = index - (len(params) - len(defaults))
        if default_index >= 0:
            found |= set(_literal_strs(defaults[default_index]))
        # 同一文件内调用点传入的字面量（只认同名 helper 在本文件内的调用，
        # 跨文件同名 helper（如各文件的 seed）参数含义不同，不混在一起）。
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == funcdef.name):
                if len(node.args) > index:
                    found |= set(_literal_strs(node.args[index]))
                for keyword in node.keywords:
                    if keyword.arg == var:
                        found |= set(_literal_strs(keyword.value))
    return found


class _SeedConstructionVisitor(ast.NodeVisitor):
    """收集测试内 AuditEvent() 直接构造的位置与动作首段（含来源文件）。"""

    def __init__(self, path):
        self.path = path
        self.func_stack = []
        self.constructions = []  # (包围函数名, 动作字面量集合, 未解析变量名)
        self.unresolved = []

    def visit_FunctionDef(self, node):
        self.func_stack.append(node)
        self.generic_visit(node)
        self.func_stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "AuditEvent":
            funcdef = self.func_stack[-1] if self.func_stack else None
            func_name = funcdef.name if funcdef is not None else None
            actions = set()
            unresolved = None
            for keyword in node.keywords:
                if keyword.arg == "action":
                    actions |= set(_literal_strs(keyword.value))
                    if (isinstance(keyword.value, ast.Name) and funcdef is not None
                            and not actions):
                        resolved = _resolve_name_action(
                            funcdef, keyword.value.id, self.path)
                        if resolved:
                            actions |= resolved
                        else:
                            unresolved = keyword.value.id
            self.constructions.append((func_name, actions, unresolved))
            if unresolved:
                self.unresolved.append(
                    f"{self.path.name}:{func_name} 的动作变量 {unresolved} 无法静态解析")
        self.generic_visit(node)


def collect_seed_constructions():
    """测试内全部 AuditEvent() 直接构造：(文件, 包围函数, 动作字面量集合)。"""
    constructions = []
    unresolved = []
    for path in sorted(TESTS.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        visitor = _SeedConstructionVisitor(path)
        visitor.visit(tree)
        for func_name, actions, _ in visitor.constructions:
            constructions.append((path.name, func_name, actions))
        unresolved.extend(visitor.unresolved)
    assert not unresolved, "种子动作存在无法静态解析的变量：" + "; ".join(unresolved)
    return constructions


def test_audit_event_construction_only_in_seed_helpers():
    constructions = collect_seed_constructions()
    assert constructions, "扫描应至少覆盖到一处测试内 AuditEvent() 直接构造"
    violations = sorted(
        f"{filename}:{func_name or '<模块级>'}"
        for filename, func_name, _ in constructions
        if func_name is None or not _is_seed_helper(func_name))
    assert not violations, (
        "以下位置直接构造 AuditEvent()，不在种子 helper 里（请抽成 seed*/_insert* helper）："
        + "; ".join(violations))


def test_seed_action_prefixes_have_chinese_label():
    constructions = collect_seed_constructions()
    labels = {code for code, _ in AUDIT_OBJECT_TYPES}
    prefixes = {}  # 首段 -> 来源文件集合
    for filename, _, actions in constructions:
        assert actions, f"{filename} 有种子构造未带可解析的动作字面量"
        for action in actions:
            prefixes.setdefault(action.split(".", 1)[0], set()).add(filename)
    assert prefixes, "扫描应至少覆盖到一个种子动作首段"
    # 种子动作首段与生产写入点逐字一致：新增种子动作未补中文名会失败。
    assert set(prefixes) == {"datasets", "users", "jobs", "newthing", "audit"}, (
        "种子动作首段集合变了（新增种子动作请同步补中文名并更新本断言）："
        f"{sorted(prefixes)}")
    for prefix, files in sorted(prefixes.items()):
        if prefix in labels:
            continue
        assert prefix == SEED_PREFIX_EXCEPTION[0] and files == {SEED_PREFIX_EXCEPTION[1]}, (
            f"种子动作首段 {prefix} 在 AUDIT_OBJECT_TYPES 里没有中文名，"
            f"来源文件：{sorted(files)}（唯一例外是 26-2 的 newthing 夹具）")
