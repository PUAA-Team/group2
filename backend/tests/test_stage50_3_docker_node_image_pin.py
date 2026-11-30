"""Stage 50-3：Docker node 镜像 pin 到具体 22.x 版本（31-5 残留）。

- `deploy/server/Dockerfile` 的 `ARG NODE_IMAGE` 原先是浮动标签
  `node:22-alpine`：构建时取最新 22.x，满足 vite 8 的 Node 底线，但
  若将来有人把它 pin 到旧的 22.x 小版本（<22.12.0），`npm ci` 会因
  engines 检查失败；且浮动标签让每次构建的 Node 小版本不可复现。
- 本轮 pin 到 `node:22.23.5-alpine`（Docker Hub 实测存在，2026-11-12
  更新，amd64/arm64 均有镜像）：22.23.5 是 2026-11-24 时的最新 22.x，
  满足 vite 8.4.0 与 @vitejs/plugin-vue 的 engines 底线
  `^20.19.0 || >=22.12.0`。
- compose.yaml 未覆写 NODE_IMAGE，Dockerfile 的默认值即生效值；
  deploy/server 下无其他 Dockerfile 引用 node 镜像。
- 测试只做 Dockerfile 与 README 文本断言（纯文本解析，不依赖数据库
  与 Docker），与 39-5/40-4 的部署测试同一做法；本机无 docker，
  真实镜像构建留待下次部署后复核。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy" / "server"

PINNED = "node:22.23.5-alpine"
# vite 8.4.0 与 @vitejs/plugin-vue 的 engines 底线（node_modules 实测）。
MIN_NODE = (22, 12, 0)


def node_image():
    text = (DEPLOY / "Dockerfile").read_text(encoding="utf-8")
    match = re.search(r"^ARG NODE_IMAGE=(\S+)\s*$", text, re.MULTILINE)
    assert match is not None, "Dockerfile 必须声明 NODE_IMAGE"
    return match.group(1)


def test_node_image_is_pinned_to_specific_version():
    assert node_image() == PINNED
    deploy_text = "".join(path.read_text(encoding="utf-8")
                          for path in DEPLOY.iterdir() if path.is_file())
    assert "node:22-alpine" not in deploy_text
    assert "node:22.23.5-alpine" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_pinned_node_version_satisfies_vite_engines_floor():
    image = node_image()
    match = re.fullmatch(r"node:(\d+)\.(\d+)\.(\d+)-alpine", image)
    assert match is not None, f"{image} 必须是 pin 到具体小版本的 alpine 标签"
    version = tuple(int(group) for group in match.groups())
    assert version >= MIN_NODE, f"{image} 低于 vite 8 的 Node 底线 {MIN_NODE}"
