"""Account and workspace operations shared by the HTTP endpoints and authorized assistant."""
from ..database import new_id
from ..errors import Problem
from ..models import Membership, Workspace
from ..permissions import require_action, workspace_access
from .common import audit, commit, revision_update


def update_profile(db, actor, payload, expected, *, finalize=None):
    if not actor.active:
        raise Problem(403, "FORBIDDEN", "账号已停用")
    revision_update(db, actor, payload.model_dump(), expected)
    audit(db, actor, "users.profile", actor.id)
    if finalize:
        finalize(actor)
    commit(db)
    return actor


def update_workspace_name(db, actor, workspace_id, payload, expected, *, finalize=None):
    space = workspace_access(db, actor, workspace_id, "members.manage")
    revision_update(db, space, {"name": payload.name}, expected)
    audit(db, actor, "workspaces.update", space.id, space.id)
    if finalize:
        finalize(space)
    commit(db)
    return space


def new_workspace(db, actor, payload, *, finalize=None):
    require_action(db, actor, "workspaces.create")
    workspace = Workspace(id=new_id("wsp"), owner_id=actor.id, **payload.model_dump())
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=actor.id, role="editor"))
    audit(db, actor, "workspaces.create", workspace.id, workspace.id)
    if finalize:
        finalize(workspace)
    commit(db)
    return workspace
