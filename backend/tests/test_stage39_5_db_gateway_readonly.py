"""Stage 39-5：db/gateway 只读挂载 tmpfs 实测（20B-1 残留）。

只读挂载的必须写路径是静态核查 + 线上实测的结论（本机无 docker，
容器实测留待下次部署后复核，见 docs/stage39-5/实施与验收.md）：

- db：官方 postgres:17-bookworm 入口 docker_create_db_directories()
  需建 /run/postgresql（Unix socket 与锁文件）；数据目录是卷、
  POSTGRES_INITDB_WALDIR 未配，initdb 与运行期临时文件都在数据目录里，
  /tmp 与 /var/log 无写。
- gateway：官方 nginx:1.30.8-alpine 入口 20-envsubst-on-templates.sh
  把模板渲染写到 /etc/nginx/conf.d（不可写时只记错、不渲染，网关会
  静默跑上默认配置）；nginx 编译参数 pid /run/nginx.pid、lock
  /run/nginx.lock、5 处临时路径均在 /var/cache/nginx 下，启动时
  ngx_create_paths 需建目录；日志经镜像软链到 stdout/stderr（模板
  access_log off），无需写 /var/log/nginx；30-tune 脚本无 autotune
  环境变量时直接退出，不写 nginx.conf。

测试只做 compose 配置断言（纯文本解析，不依赖数据库与 Docker），
与 20B-1/39-1 的部署测试同一做法。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy" / "server"


def read(path):
    return path.read_text(encoding="utf-8")


def service_block(text, name):
    """按缩进取出 compose.yaml 里某服务的配置块。"""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(rf"^  {name}:", line))
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"^  \S", lines[i]) or re.match(r"^\S", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def tmpfs_entries(block):
    """取出某服务块里 tmpfs: 下的挂载路径集合（40-4 起带 :size= 选项，只取路径）。"""
    lines = block.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "tmpfs:")
    entries = set()
    for line in lines[start + 1:]:
        match = re.match(r"^      - (\S+)", line)
        if not match:
            break
        entries.add(match.group(1).split(":")[0])
    return entries


def test_db_and_gateway_are_read_only_with_hardening_kept():
    text = read(DEPLOY / "compose.yaml")
    for name in ("db", "gateway"):
        block = service_block(text, name)
        assert "read_only: true" in block, f"{name} 应为只读根文件系统"
        # 原有加固不动：最小能力收紧与 no-new-privileges。
        assert "cap_drop: [ALL]" in block
        assert "cap_add: [CHOWN, DAC_OVERRIDE, SETGID, SETUID]" in block
        assert "security_opt: [no-new-privileges:true]" in block
    # 镜像固定与健康检查不动。
    assert "image: postgres:17-bookworm" in service_block(text, "db")
    assert "pg_isready" in service_block(text, "db")
    gateway = service_block(text, "gateway")
    assert "image: nginx:1.30.8-alpine" in gateway
    assert "wget" in gateway and "/readyz" in gateway


def test_tmpfs_covers_all_writable_paths_without_touching_volumes():
    text = read(DEPLOY / "compose.yaml")
    db = service_block(text, "db")
    # db 只需一个 tmpfs：socket 目录；数据卷与初始化脚本挂载不动。
    assert tmpfs_entries(db) == {"/run/postgresql"}
    assert "${RUNTIME_DIR}/postgres:/var/lib/postgresql/data" in db
    assert "./init-database.sh:/docker-entrypoint-initdb.d/01-application.sh:ro" in db
    gateway = service_block(text, "gateway")
    # gateway 三处 tmpfs：pid/lock、临时文件目录、模板渲染输出目录。
    assert tmpfs_entries(gateway) == {"/run", "/var/cache/nginx", "/etc/nginx/conf.d"}
    # 模板与证书仍为只读卷挂载，不被 tmpfs 覆盖。
    assert "/etc/nginx/templates/default.conf.template:ro" in gateway
    assert "${RUNTIME_DIR}/certificates:/etc/letsencrypt:ro" in gateway
    # 日志走镜像软链到 stdout/stderr，不需要写 /var/log/nginx。
    assert "/var/log/nginx" not in tmpfs_entries(gateway)
    # 健康检查探针（39-1 的 HTTPS 优先 + HTTP 兜底）不动。
    assert "https://127.0.0.1:8080/readyz" in gateway
    assert "http://127.0.0.1:8080/readyz" in gateway
