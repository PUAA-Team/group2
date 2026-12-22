"""在仓库根目录运行；输出固定快照，导出时不连接部署数据库。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy.dialects import postgresql
from sqlalchemy import UniqueConstraint
from model_platform.config import Settings
from model_platform.database import Base
from model_platform.main import create_app

out = Path(__file__).parent


def render_dbml():
    lines = ["Project group2 {", "  database_type: 'PostgreSQL'", "}", ""]
    relations = []
    for table in sorted(Base.metadata.tables.values(), key=lambda table: table.name):
        lines.append(f"Table {table.name} {{")
        pk = list(table.primary_key.columns)
        for column in table.columns:
            datatype = column.type.compile(dialect=postgresql.dialect()).lower()
            datatype = {"timestamp without time zone": "timestamp", "timestamp with time zone": "timestamptz"}.get(datatype, datatype)
            flags = (["pk"] if len(pk) == 1 and column.primary_key else []) + (["not null"] if not column.nullable else [])
            if " " in datatype:
                datatype = f'"{datatype}"'
            suffix = " [" + ", ".join(flags) + "]" if flags else ""
            lines.append(f"  {column.name} {datatype}{suffix}")
            for key in sorted(column.foreign_keys, key=lambda key: key.target_fullname):
                relations.append(f"Ref: {table.name}.{column.name} > {key.target_fullname}")
        indexes = []
        if len(pk) > 1:
            indexes.append((tuple(column.name for column in pk), "pk"))
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint):
                indexes.append((tuple(column.name for column in constraint.columns), "unique"))
        for index in table.indexes:
            columns = tuple(column.name for column in index.columns)
            indexes.append((columns, "unique" if index.unique else ""))
        if indexes:
            lines.append("  indexes {")
            for columns, flags in sorted(set(indexes)):
                desc = ", ".join(columns)
                if len(columns) > 1:
                    desc = f"({desc})"
                suffix = f" [{flags}]" if flags else ""
                lines.append(f"    {desc}{suffix}")
            lines.append("  }")
        lines += ["}", ""]
    return "\n".join(lines + sorted(relations)) + "\n"


with TemporaryDirectory() as runtime:
    app = create_app(Settings(runtime_dir=Path(runtime), database_url=None))
    try:
        data = app.openapi()
        operations = sum(sum(m in {"get", "post", "put", "patch", "delete"} for m in path)
                         for path in data["paths"].values())
        for path, method in [("/api/v1/workspaces/{workspace_id}/jobs/{job_id}/submit", "post"),
                             ("/api/v1/workspaces/{workspace_id}/jobs/{job_id}/events", "get"),
                             ("/api/v1/workspaces/{workspace_id}/dataset-imports", "post")]:
            assert method in data["paths"][path], (path, method)
        # 按键排序并紧凑编码，保留可直接加载的完整 JSON。
        (out / "openapi-main.json").write_text(json.dumps(data, ensure_ascii=False, sort_keys=True,
            separators=(",", ":")) + "\n", encoding="utf-8")
        (out / "数据库模型-main.dbml").write_text(render_dbml(), encoding="utf-8")
        print(f"{len(data['paths'])} paths, {operations} operations, {len(Base.metadata.tables)} tables")
    finally:
        app.state.engine.dispose()
