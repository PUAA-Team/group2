"""审计对象类型清单（stage 26-2，24-3 残留）。

审计筛选弹窗的对象类型下拉原来是前端 `OBJECT_TYPES` 固定清单，后端新增
操作代码首段时必须同步改前端。本模块是后端唯一的清单来源：

- `AUDIT_OBJECT_TYPES`：已知操作代码首段与中文名，与后端 `audit()` 写入的
  操作代码首段保持一致；新增操作代码首段时只改这里，前端不再同步改。
  新增首段未补中文名时 `backend/tests/test_stage35_4_audit_object_type_coverage.py`
  的全量扫描测试会失败（stage 35-4）。
- `list_audit_object_types(db)`：返回已知清单，并补上审计日志里已出现、
  但清单尚未收录的首段（标签直接用代码本身），新增操作代码写出第一条
  事件后即自动出现在下拉里，无需改代码。
"""

from sqlalchemy import select

from ..models import AuditEvent

# 已知审计操作代码首段（对象类型）与中文名；顺序即下拉展示顺序，与前端
# 内置回落清单一致。
AUDIT_OBJECT_TYPES = [
    ("annotations", "标注"),
    ("assistants", "智能辅助"),
    ("audit", "审计"),
    ("auth", "登录注册"),
    ("data_operations", "数据处理"),
    ("dataset_versions", "数据版本"),
    ("datasets", "数据集"),
    ("groups", "用户组"),
    ("invitations", "注册邀请"),
    ("jobs", "作业"),
    ("members", "空间成员"),
    ("model_connections", "模型连接"),
    ("model_versions", "模型版本"),
    ("models", "模型"),
    ("parameter_templates", "参数模板"),
    ("presets", "示例资产"),
    ("projects", "项目"),
    ("requests", "请求"),
    ("resources", "计算节点"),
    ("service_keys", "API 密钥"),
    ("services", "在线服务"),
    ("settings", "系统设置"),
    ("storage", "存储"),
    ("system", "系统"),
    ("users", "用户"),
    ("workspaces", "工作空间"),
]


def list_audit_object_types(db):
    """返回审计对象类型清单：已知清单在前，日志里已出现的新首段追加在后。"""
    known = {code: label for code, label in AUDIT_OBJECT_TYPES}
    actions = db.scalars(select(AuditEvent.action).distinct()).all()
    extra = sorted({action.split(".", 1)[0] for action in actions if action} - set(known))
    return [{"code": code, "label": label} for code, label in AUDIT_OBJECT_TYPES] + [
        {"code": code, "label": code} for code in extra
    ]
