import test from "node:test";
import assert from "node:assert/strict";
import { renderHome, renderSpace } from "../live/pages/overview.js";
import { renderAuth } from "../live/pages/auth.js";
import { renderDialog } from "../live/dialogs.js";
import { saveAdministration } from "../live/administration.js";
import { workspaceRequired } from "../live/components.js";

const workspace = { id: "ws1", name: "算法一队", owner_id: "u1", revision: 1 };

function managerCtx(extra = {}) {
  return {
    workspace,
    workspaces: [workspace],
    session: { user: { id: "u1", display_name: "张队", is_admin: false }, access: { actions: ["workspaces.create"] } },
    access: { actions: ["members.manage", "training.read", "assistants.use"], quota: { gpu_count: 2, concurrent_jobs: 4, storage_gib: 10 }, role: "admin" },
    data: {
      members: { data: [] }, invites: [], joinRequests: [],
      governanceSummary: { budget: { concurrent_jobs: null, gpu_count: null, storage_gib: null, usage: { concurrent_jobs: 0, gpu_count: 0, storage_bytes: 0 } }, members: [] },
    },
    ...extra,
  };
}

test("分工2：邀请链接未登录时认证页提示登录或注册后继续加入", () => {
  const login = renderAuth({ initialized: true, invitations_enabled: true, self_registration_enabled: true, joining: true });
  assert.match(login, /邀请链接加入工作空间/);
  assert.match(login, /data-form="login"/);
  const register = renderAuth({ initialized: true, registration: true, self_registration_enabled: true, joining: true });
  assert.match(register, /邀请链接加入工作空间/);
  assert.match(register, /data-form="register"/);
  const plain = renderAuth({ initialized: true });
  assert.doesNotMatch(plain, /邀请链接加入工作空间/);
});

test("分工2：没有任何工作空间时给出加入空间与创建工作空间的入口", () => {
  const empty = { workspaces: [], workspace: null, access: { actions: [], quota: {} }, data: {} };
  const home = renderHome({ ...empty, session: { access: { actions: [] } } });
  assert.ok(home.includes("尚未加入工作空间"));
  assert.ok(home.includes('data-id="workspace-join"'));
  assert.ok(!home.includes('data-id="workspace-new"'));
  const homeWithCreate = renderHome({ ...empty, session: { access: { actions: ["workspaces.create"] } } });
  assert.ok(homeWithCreate.includes('data-id="workspace-new"'));
  const space = renderSpace({ ...empty, session: { access: { actions: [] } } });
  assert.ok(space.includes("尚未加入工作空间") && space.includes('data-id="workspace-join"'));
  assert.ok(workspaceRequired({ session: { access: { actions: [] } } }).includes("加入空间"));
});

test("分工2：用户空间拆分为概览与空间管理两个页签，普通成员看不到管理页签", () => {
  const overview = renderSpace(managerCtx());
  assert.ok(overview.includes("我的空间"));
  assert.ok(overview.includes("当前角色：空间管理员"));
  assert.ok(overview.includes('href="#/space?tab=manage"'));
  assert.ok(overview.includes("我的权限") && overview.includes("资源上限"));
  assert.ok(!overview.includes("空间预算与成员账单"));

  const manage = renderSpace(managerCtx({ params: new URLSearchParams("tab=manage") }));
  assert.ok(manage.includes("空间成员") && manage.includes("空间预算与成员账单"));
  assert.ok(manage.includes("空间邀请码") && manage.includes("加入申请"));

  const member = renderSpace({ ...managerCtx(), access: { actions: ["training.read"], quota: {}, role: "viewer" } });
  assert.ok(!member.includes('href="#/space?tab=manage"'));
  assert.ok(member.includes("当前角色：查看者"));
  assert.ok(renderSpace(managerCtx({ access: { actions: ["training.read"], quota: {} }, params: new URLSearchParams("tab=manage") })).includes("我的权限"));
});

test("分工2：邀请弹窗与成员表使用同一套空间角色名称", () => {
  const spaceInvite = renderDialog({ kind: "workspace-invite", item: {} }, { data: {} });
  assert.ok(spaceInvite.includes("研发成员") && spaceInvite.includes("查看者"));
  assert.ok(!spaceInvite.includes("编辑者"));
  const registerInvite = renderDialog({ kind: "invite-new", item: {} }, { workspaces: [workspace], workspace, groups: [] });
  assert.ok(registerInvite.includes("研发成员") && !registerInvite.includes("编辑者"));
  const memberDialog = renderDialog({ kind: "member", item: { role: "annotator" } }, { data: {} });
  assert.ok(memberDialog.includes("空间管理员") && memberDialog.includes("标注员"));
});

test("分工2：通过邀请码加入空间后按结果给出提示", async () => {
  for (const [status, text] of [["joined", "已加入「算法一队」"], ["already_member", "你已经是「算法一队」的成员"], ["pending", "已提交加入「算法一队」的申请，等待管理员审批"]]) {
    const api = { request: async (path, options) => { assert.equal(path, "/workspaces/join"); assert.deepEqual(options.body, { code: "invite-code-123456" }); return { data: { status, workspace_id: "ws1", workspace_name: "算法一队" } }; } };
    const ctx = { origin: "https://example.test", ui: {} };
    const form = new FormData(); form.set("code", " invite-code-123456 ");
    const result = await saveAdministration(api, { kind: "workspace-join", workspaceId: "" }, form, ctx);
    assert.equal(result.message, text);
    if (status === "pending") assert.equal(ctx.ui.workspaceId, undefined);
    else assert.equal(ctx.ui.workspaceId, "ws1");
  }
});
