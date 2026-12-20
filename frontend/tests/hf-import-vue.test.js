import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const requireWeb = createRequire(new URL('../web/package.json', import.meta.url));

test('Vue 数据集页把 Hugging Face 入口与本地上传分开', async (t) => {
  const { createServer } = requireWeb('vite');
  const { createSSRApp } = requireWeb('vue');
  const { renderToString } = requireWeb('vue/server-renderer');
  const root = fileURLToPath(new URL('../web/', import.meta.url));
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => null } });
  t.after(() => {
    if (descriptor) Object.defineProperty(globalThis, 'localStorage', descriptor);
    else delete globalThis.localStorage;
  });
  const server = await createServer({ root, server: { middlewareMode: true, ws: false } });
  try {
    const { ctx } = await server.ssrLoadModule('/src/stores/app.ts');
    const { default: WorkspaceContent } = await server.ssrLoadModule('/src/views/WorkspaceContent.vue');
    ctx.loading = false;
    ctx.workspace = { id: 'w1' };
    ctx.access.actions = ['datasets.write'];
    ctx.path = '/datasets/new';
    ctx.params = new URLSearchParams('source=hf');
    const hfForm = await renderToString(createSSRApp(WorkspaceContent));
    assert.match(hfForm, /data-form="dataset-hf-import"/);
    assert.match(hfForm, /name="repo_id"/);
    ctx.params = new URLSearchParams();
    const localForm = await renderToString(createSSRApp(WorkspaceContent));
    assert.match(localForm, /data-form="dataset-import"/);
    assert.doesNotMatch(localForm, /data-form="dataset-hf-import"/);
    ctx.access.actions = [];
    ctx.params = new URLSearchParams("source=hf");
    const forbidden = await renderToString(createSSRApp(WorkspaceContent));
    assert.match(forbidden, /无权导入数据/);
    assert.doesNotMatch(forbidden, /data-form="dataset-hf-import"/);
  } finally {
    await server.close();
  }
});
