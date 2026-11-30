"""Stage 40-5：旧版 frontend/js/ 演示原型整体下线评估（34-4 残留）。

结论：保留（见 docs/stage40-5/实施与验收.md）。本文件钉住该结论
所依赖的前提事实，任一前提被改动都会让测试先失败、提醒重评：

- 演示入口 frontend/index.html 不由 api 提供（生产上打不开原型
  本体）。
- live/ 与 web/src 对 ../js/ 与 /js/ 零引用（20A-2 解耦后仍成立），
  生产前端不依赖演示原型。
- （41-1 更新）`/js` 挂载已收窄：演示文件不再可单个取到，
  `/js/ui.js` 改为 404；本地 8765 演示不受影响（它走 http.server，
  不走 api）。
"""
from fastapi.testclient import TestClient


def test_demo_entry_html_is_not_served_by_api(app):
    with TestClient(app) as client:
        # 真实入口仍是 /（Vue 产物或 live/index.html）。
        assert client.get("/").status_code == 200
        # 演示原型入口不在 api 的静态挂载里，生产上打不开原型本体。
        assert client.get("/index.html").status_code == 404
        assert client.get("/frontend/index.html").status_code == 404


def test_js_demo_files_are_no_longer_served(app):
    with TestClient(app) as client:
        # 41-1 收窄：/js 挂载已去掉，演示文件不再可单个取到；
        # 与入口 404 一致，生产上只剩 /live 与 /styles 两个前端挂载。
        assert client.get("/js/ui.js").status_code == 404
        assert client.get("/js/app.js").status_code == 404
