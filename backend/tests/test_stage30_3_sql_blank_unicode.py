"""Stage 30-3 审计导出 SQL 空白判定覆盖 Unicode 空白（29-3 残留）：
classify_failure_sql() 的空错误判定除 ASCII 空白外再覆盖 \\xa0/\\u3000 等
常见 Unicode 空白，与 Python 侧 str.strip() 的判定对齐；SQL 侧仍用多字符
trim() 实现，字符集与 Python 的空白字符集逐一对应。"""
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.job_models import Job
from model_platform.services.job_failures import (
    KNOWN_ERROR_TYPES, _SQL_STRIP_CHARS, classify_failure, classify_failure_sql)
from test_jobs import prepare
from test_stage24_5_job_failures import data, seed_failed

# (name, kind, status, error, result, day)：纯 Unicode 空白错误串（不换行
# 空格/全角空格/混合/行段分隔/下一行/Ogham 与窄空格/分隔符）、Unicode 空白
# 围住的关键字与未分类文本、ASCII 空白对照、跨 kind。
SEED = [
    ("Unicode空白-不换行空格", "train", "failed", "\xa0", {}, 10),
    ("Unicode空白-全角空格", "train", "failed", "\u3000", {}, 11),
    ("Unicode空白-混合", "train", "failed", " \t\u00a0\u3000\u2003\n", {}, 12),
    ("Unicode空白-行段分隔", "train", "failed", "\u2028\u2029", {}, 13),
    ("Unicode空白-下一行", "train", "failed", "\x85", {}, 14),
    ("Unicode空白-Ogham与窄空格", "train", "failed", "\u1680\u2009", {}, 15),
    ("Unicode空白-分隔符", "train", "failed", "\x1c\x1d", {}, 16),
    ("Unicode空白围住关键字", "train", "failed", "\xa0CUDA out of memory\xa0", {}, 17),
    ("Unicode空白围住未分类", "train", "failed", "\u3000某种没见过的报错\u3000", {}, 18),
    ("ASCII空白对照", "train", "failed", "   \n  ", {}, 19),
    ("评估-Unicode空白", "evaluate", "failed", "\u3000", {}, 20),
]


def _python_classified(error_type, kind="train"):
    """按 Python 侧 classify_failure 口径算出的期望集合（用 SEED 行重建）。"""
    from types import SimpleNamespace
    names = []
    for name, row_kind, status, error, result, _day in SEED:
        if row_kind != kind or status != "failed":
            continue
        if classify_failure(SimpleNamespace(result=result, error=error))[0] == error_type:
            names.append(name)
    return sorted(names)


def test_sql_strip_chars_match_python_whitespace():
    """_SQL_STRIP_CHARS 与 Python str.strip() 的空白字符集逐一对应：29-3
    只列 ASCII 空白，30-3 起含 \\xa0/\\u3000 等全部 Unicode 空白。"""
    python_whitespace = {chr(code) for code in range(0x110000) if chr(code).isspace()}
    assert set(_SQL_STRIP_CHARS) == python_whitespace
    assert len(_SQL_STRIP_CHARS) == len(python_whitespace) == 29


def test_unicode_blank_sql_matches_python_classification(app, admin, workspace):
    """直接对 SQL 分类表达式断言：纯 Unicode 空白错误串在 SQL 与 Python
    两侧均判为空错误，空白围住的关键字/未分类文本同样分类一致。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    with app.state.sessions() as db:
        for error_type in sorted(KNOWN_ERROR_TYPES):
            rows = db.scalars(select(Job).where(
                Job.workspace_id == workspace, Job.status == "failed",
                classify_failure_sql() == error_type)).all()
            assert sorted(job.name for job in rows) == sorted(
                _python_classified(error_type, kind="train") +
                _python_classified(error_type, kind="evaluate")), error_type


def test_unicode_blank_failure_type_list(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    base = f"/api/v1/workspaces/{workspace}/jobs"
    # 纯 Unicode 空白错误串都在空错误类型里，按 created_at 倒序；列表默认
    # 只取训练作业，评估作业需显式传 kind=evaluate。
    rows = data(admin.get(base, params={"failure_type": "empty_error"}))
    assert [row["name"] for row in rows] == [
        "ASCII空白对照", "Unicode空白-分隔符",
        "Unicode空白-Ogham与窄空格", "Unicode空白-下一行", "Unicode空白-行段分隔",
        "Unicode空白-混合", "Unicode空白-全角空格", "Unicode空白-不换行空格"]
    rows = data(admin.get(base, params={"failure_type": "empty_error", "kind": "evaluate"}))
    assert [row["name"] for row in rows] == ["评估-Unicode空白"]
    # 不换行空格围住的关键字仍命中显存类型，全角空格围住的未分类文本仍未分类。
    rows = data(admin.get(base, params={"failure_type": "out_of_memory"}))
    assert [row["name"] for row in rows] == ["Unicode空白围住关键字"]
    rows = data(admin.get(base, params={"failure_type": "unclassified"}))
    assert [row["name"] for row in rows] == ["Unicode空白围住未分类"]


def test_classify_failure_sql_compiles_for_sqlite_and_postgresql():
    """分类 CASE 表达式在 SQLite 与 PostgreSQL 方言下均可编译：JSON 取值
    （SQLite 为 JSON_EXTRACT，PostgreSQL 为 ->>），空错误判定仍走 trim。"""
    query = select(Job).where(classify_failure_sql() == "empty_error")
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        sql = str(query.compile(dialect=dialect))
        assert "CASE" in sql and "WHEN" in sql and "trim" in sql.lower()
    sqlite_sql = str(query.compile(dialect=sqlite.dialect()))
    assert "JSON_EXTRACT" in sqlite_sql
    pg_sql = str(query.compile(dialect=postgresql.dialect()))
    assert "->>" in pg_sql
