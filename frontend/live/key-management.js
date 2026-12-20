import { badge, btn, can, date, e, fieldsInfo, input, link, options, pageHeader, pager, raw, table, toolbar } from './components.js?v=stage20a-2';

const localDate = value => { const item = new Date(value); return new Date(item.getTime() - item.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };

export function keyExample(ctx, key) {
  const service = ctx.data.services?.find(row => row.id === key.job_id);
  const image = service?.snapshot?.task_type === 'image_classification';
  const request = JSON.stringify(image ? { image_base64: '<图片Base64>' } : { text: '待推理文本' }, null, 2);
  const base = `${ctx.origin}/api/inference/v1/services/${encodeURIComponent(key.job_id)}`;
  const callId = '${CALL_ID}';
  const authorization = 'Authorization: Bearer ${MT_API_KEY}';
  const command = [
    '(',
    'set -eu',
    ': "${MT_API_KEY:?请先设置 MT_API_KEY}"',
    `CALL_ID=$(curl -fsS --max-time 20 "${base}/predict" -H "${authorization}" -H "Content-Type: application/json" --data-binary @request.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["id"])')`,
    'echo "调用 ID: ${CALL_ID}"',
    `for attempt in $(seq 1 ${Math.ceil((Number(key.call_timeout_seconds) || 120) / 2) + 2}); do`,
    `  response=$(curl -fsS --max-time 10 "${base}/calls/${callId}" -H "${authorization}")`,
    `  status_code=$(printf '%s' "$response" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["status"])')`,
    '  if [ "$status_code" != pending ]; then',
    `    printf '%s' "$response" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["data"]["result"],ensure_ascii=False))'`,
    '    [ "$status_code" = succeeded ] && exit 0',
    '    exit 1',
    '  fi',
    '  sleep 2',
    'done',
    'echo "查询超时，请按调用 ID 继续查询" >&2',
    'exit 1',
    ')'
  ].join('\n');
  return { request, command };
}

export const canIssueKey = job => job && !["stopping", "stopped", "failed", "cancelled", "succeeded"].includes(job.status);

function keyUsage(key) {
  if (!key.limit_per_minute) return key.recorded_calls ?? "—";
  const window = `${e(key.calls_60s)} / ${e(key.limit_per_minute)}`;
  return raw(`<details class="key-usage"><summary>近 60 秒 ${window}</summary>
    <div>近 24 小时 ${e(key.calls_24h)} 次</div><div>累计 ${e(key.recorded_calls)} 次</div>
    <div>成功 ${e(key.succeeded)} · 失败 ${e(key.failed)} · 处理中 ${e(key.pending)}</div></details>`);
}

export function renderKeys(ctx) {
  const write = can(ctx, "services.write");
  const services = new Map((ctx.data.services || []).map(service => [service.id, service]));
  const filters = `<select class="select filter-select" data-query-filter="key_service" aria-label="关联服务">${options([['', '全部服务'], ...(ctx.data.services || []).map(row => [row.id, row.name])], ctx.params?.get('key_service') || '')}</select>` +
    `<select class="select filter-select" data-query-filter="key_status" aria-label="密钥状态">${options([['', '全部状态'], ['active', '启用'], ['expired', '已过期'], ['revoked', '已撤销']], ctx.params?.get('key_status') || '')}</select>`;
  const current = ctx.data.data?.find(row => row.id === ctx.generatedKeyId);
  const generated = ctx.generatedKey && current && !current.revoked_at && new Date(current.expires_at) > new Date() ? `<div class="notice"><label for="one-time-key">新密钥（仅显示本次）</label><div class="heading-actions"><input id="one-time-key" class="input" readonly value="${e(ctx.generatedKey)}"/>${btn("复制", "workflow-copy-key")}${btn("关闭", "workflow-hide-key")}</div></div>` : "";
  const rows = (ctx.data.data || []).map(key => {
    const service = services.get(key.job_id);
    const expired = new Date(key.expires_at) <= new Date();
    const active = !expired && !key.revoked_at;
    const usable = canIssueKey(service);
    const actions = [];
    if (active && usable) actions.push(btn("接入示例", "keys-example", key.id));
    if (write && !key.revoked_at) {
      actions.push(btn("有效期", "keys-expiry", key.id));
      if (active && usable) actions.push(btn("轮换", "workflow-rotate-key", key.id));
      actions.push(btn("撤销", "workflow-revoke-key", key.id));
    }
    return [key.name, key.masked_identifier || "••••" + key.id.slice(-8),
      raw(link(service?.name || key.job_id, "/runs/" + key.job_id) + (usable ? "" : "（服务不可用）")),
      raw(badge(key.revoked_at ? "停用" : expired ? "已过期" : "启用")),
      keyUsage(key), date(key.last_called_at), date(key.expires_at),
      raw(`<div class="live-row-actions">${actions.join("") || "—"}</div>`)];
  });
  return pageHeader("API KEY管理", "", write ? btn("创建密钥", "modal", "key-new", "primary") : "") + generated +
    toolbar(ctx.q, filters, "搜索密钥名称") +
    table(["名称", "标识", "服务", "状态", "已记录调用", "最近调用", "到期时间", "操作"], rows, "暂无匹配的密钥") +
    pager(ctx.data.pagination);
}

export function keyDialog(modal) {
  const item = modal.item || {};
  if (modal.kind === 'keys-expiry') return { title: '调整有效期', fields: fieldsInfo([['密钥', e(item.name)]]) +
    input('到期时间', 'expires_at', localDate(item.expires_at), 'type="datetime-local" required') };
  if (modal.kind === 'keys-example') return { title: '接入示例', readOnly: true, wide: true,
    fields: `<div class="section-heading"><h3>request.json</h3>${btn('复制 JSON', 'keys-copy-json')}</div><pre class="template-preview">${e(item.request)}</pre>` +
      `<div class="section-heading"><h3>调用与查询（Shell、curl、Python 3）</h3>${btn('复制示例', 'keys-copy-command')}</div><p>保存 request.json 并设置环境变量 MT_API_KEY 后运行。提交与查询须使用同一把密钥。达到密钥限额时，请按 429 响应的 Retry-After 秒数等待后再提交。</p><pre class="template-preview">${e(item.command)}</pre>` };
  return null;
}

export async function keyAction(action, id, { ctx, openModal, toast }) {
  if (!action.startsWith('keys-')) return false;
  if (action.startsWith('keys-copy-')) { await navigator.clipboard.writeText(ctx.ui.modal.item[action === 'keys-copy-json' ? 'request' : 'command']); toast('已复制'); return true; }
  const item = ctx.data.data.find(row => row.id === id);
  if (!item) throw new Error('请刷新密钥列表');
  openModal(action, action === 'keys-example' ? keyExample(ctx, item) : item); return true;
}

export async function saveKey(api, modal, form) {
  if (modal.kind !== 'keys-expiry') return null;
  const value = new Date(form.get('expires_at'));
  if (!Number.isFinite(value.getTime()) || value <= new Date()) throw new Error('请选择未来的到期时间');
  await api.request(`/workspaces/${modal.workspaceId}/service-keys/${modal.item.id}`, { method: 'PATCH', revision: modal.item.revision,
    body: { expires_at: value.toISOString() } });
  return {};
}
