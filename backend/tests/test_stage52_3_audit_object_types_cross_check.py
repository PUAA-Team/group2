"""Stage 52-3：审计对象类型前后端清单一致性交叉测试（35-4/36-1 残留）。

36-1 的前端测试只钉住回落清单当时与后端一致（硬编码 26 项），后端新增
操作代码首段时前端回落清单不会自动报错。本测试由后端直接读前端
`frontend/live/query-controls.js` 的 `OBJECT_TYPES` 字面量，与后端
`AUDIT_OBJECT_TYPES` 逐字对照（顺序、中文名），漂移即失败；36-1 前端
测试保留（回落清单本身的渲染与回显仍由它覆盖）。

解析口径：认 `export const OBJECT_TYPES = [...]` 字面量里的
`['code', 'label']` 单引号对与 `["code", "label"]` 双引号对，同一清单里
单/双引号混用亦可（每对的开闭引号必须一致）；找不到赋值或解析不到任何
一对时直接失败，不静默通过——清单写法变了就该先修本测试的解析口径，
再谈一致性。
"""
import re
from pathlib import Path

from model_platform.services.audit_object_types import AUDIT_OBJECT_TYPES

ROOT = Path(__file__).resolve().parents[2]
QUERY_CONTROLS = ROOT / "frontend" / "live" / "query-controls.js"

_PAIR_RE = re.compile(r"""\[\s*(['"])([^'"]+)\1\s*,\s*(['"])([^'"]+)\3\s*\]""")


def _read_frontend_object_types(text):
    """从 query-controls.js 源码里提取 OBJECT_TYPES 字面量清单。"""
    match = re.search(r"export const OBJECT_TYPES\s*=\s*\[(.*?)\];", text, re.DOTALL)
    if not match:
        raise ValueError("query-controls.js 里找不到 export const OBJECT_TYPES 字面量")
    pairs = [(code, label) for _q1, code, _q2, label in _PAIR_RE.findall(match.group(1))]
    if not pairs:
        raise ValueError("OBJECT_TYPES 字面量里解析不到任何 ['code', 'label'] 对")
    return pairs


def _assert_object_types_equal(frontend_pairs, backend_pairs):
    """前后端清单逐字对照：顺序与中文名都必须一致，漂移即失败。"""
    assert list(frontend_pairs) == list(backend_pairs), (
        "审计对象类型清单前后端不一致：前端 OBJECT_TYPES 与后端 "
        "AUDIT_OBJECT_TYPES 逐字对照失败\n"
        f"仅前端有：{[p for p in frontend_pairs if p not in backend_pairs]}\n"
        f"仅后端有：{[p for p in backend_pairs if p not in frontend_pairs]}\n"
        f"前端：{list(frontend_pairs)}\n后端：{list(backend_pairs)}"
    )


def test_frontend_fallback_list_matches_backend():
    """前端回落清单与后端清单逐字一致（顺序、中文名）。"""
    frontend_pairs = _read_frontend_object_types(QUERY_CONTROLS.read_text(encoding="utf-8"))
    _assert_object_types_equal(frontend_pairs, AUDIT_OBJECT_TYPES)


def test_drifted_list_fails_the_comparison():
    """故意漂移的清单片段断言失败（对照逻辑本身能发现漂移）。"""
    frontend_pairs = _read_frontend_object_types(QUERY_CONTROLS.read_text(encoding="utf-8"))
    drifted_label = [(code, "错标" if code == "requests" else label) for code, label in frontend_pairs]
    try:
        _assert_object_types_equal(drifted_label, AUDIT_OBJECT_TYPES)
    except AssertionError as exc:
        assert "requests" in str(exc) and "错标" in str(exc)
    else:
        raise AssertionError("中文名漂移后对照应失败，但通过了")
    drifted_missing = [pair for pair in frontend_pairs if pair[0] != "requests"]
    try:
        _assert_object_types_equal(drifted_missing, AUDIT_OBJECT_TYPES)
    except AssertionError as exc:
        assert "requests" in str(exc)
    else:
        raise AssertionError("缺一项后对照应失败，但通过了")


def test_double_quoted_list_parses_the_same():
    """双引号清单片段解析出同一清单，混用亦可，漂移仍失败（55-3）。"""
    expected = [("audit", "审计"), ("users", "用户")]
    double_quoted = 'export const OBJECT_TYPES = [["audit", "审计"], ["users", "用户"]];'
    assert _read_frontend_object_types(double_quoted) == expected
    mixed = """export const OBJECT_TYPES = [['audit', "审计"], ["users", '用户']];"""
    assert _read_frontend_object_types(mixed) == expected
    drifted = 'export const OBJECT_TYPES = [["audit", "错标"], ["users", "用户"]];'
    try:
        _assert_object_types_equal(_read_frontend_object_types(drifted), expected)
    except AssertionError as exc:
        assert "audit" in str(exc) and "错标" in str(exc)
    else:
        raise AssertionError("双引号清单中文名漂移后对照应失败，但通过了")
