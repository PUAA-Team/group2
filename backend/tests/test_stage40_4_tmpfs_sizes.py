"""Stage 40-4：db/gateway tmpfs 显式大小上限评估（39-5 残留）。

结论：设显式上限（不保留 Docker 默认的容器内存 50%）。

- db /run/postgresql 16m：只放 Unix socket 与锁文件，生产实测 8K，
  16m 是 2000 倍余量。
- gateway /run 16m、/etc/nginx/conf.d 16m：只放 pid/lock 与一份渲染后
  的配置，生产实测各 12K，16m 是 1000 倍以上余量。
- gateway /var/cache/nginx 256m：实测 24K（仅 5 个临时目录本身），
  当前两处模板均为 proxy_request_buffering off + proxy_buffering off，
  代理过程不落临时文件；256m 仍留出 3 个并发 65m 请求体临时文件
  （client_max_body_size 65m）的余量。四处上限合计 304m，不到宿主
  内存 3.5G 的 10%，而默认（每处约 1.8G）四处合计可超宿主内存。
- 耦合约束：若将来重新打开 proxy_buffering，须先把
  proxy_max_temp_file_size（默认 1024m）压到 256m 以下或同步调大
  本挂载，否则单个大文件下载就会写爆 tmpfs；本测试把该口径钉住。

测试只做 compose 配置与 nginx 模板断言（纯文本解析，不依赖数据库
与 Docker），与 39-5 的部署测试同一做法。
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


def tmpfs_sizes(block):
    """取出某服务块里 tmpfs: 下的挂载路径到显式大小（兆）的映射。"""
    lines = block.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "tmpfs:")
    sizes = {}
    for line in lines[start + 1:]:
        match = re.match(r"^      - (\S+?)(?::size=(\d+)m)?$", line)
        if not match:
            break
        assert match.group(2) is not None, f"{match.group(1)} 必须设显式 size"
        sizes[match.group(1)] = int(match.group(2))
    return sizes


def test_tmpfs_have_explicit_sizes():
    text = read(DEPLOY / "compose.yaml")
    db = tmpfs_sizes(service_block(text, "db"))
    assert db == {"/run/postgresql": 16}
    gateway = tmpfs_sizes(service_block(text, "gateway"))
    assert gateway == {"/run": 16, "/var/cache/nginx": 256, "/etc/nginx/conf.d": 16}


def test_tmpfs_total_cap_is_bounded():
    text = read(DEPLOY / "compose.yaml")
    total = 0
    for name in ("db", "gateway"):
        total += sum(tmpfs_sizes(service_block(text, name)).values())
    # 四处上限合计 304m；钉住 512m 上限，防止将来逐个调大后合计失控。
    assert total == 304
    assert total < 512


def test_cache_tmpfs_covers_concurrent_upload_temp_files():
    text = read(DEPLOY / "compose.yaml")
    gateway = tmpfs_sizes(service_block(text, "gateway"))
    cache_mb = gateway["/var/cache/nginx"]
    # 两处模板的 client_max_body_size 必须一致，取其中一处作上限口径。
    bodies = set()
    for name in ("nginx-http.conf.template", "nginx-https.conf.template"):
        template = read(DEPLOY / name)
        found = re.findall(r"client_max_body_size (\d+)m;", template)
        assert len(found) == 1, f"{name} 应恰有一处 client_max_body_size"
        bodies.add(int(found[0]))
        # 40-4 的上限口径依赖代理过程不落临时文件，两处缓冲必须仍是关闭的。
        assert "proxy_request_buffering off;" in template
        assert "proxy_buffering off;" in template
    assert len(bodies) == 1
    max_body_mb = bodies.pop()
    # 即使将来重新打开请求缓冲，3 个并发满额请求体临时文件也不写爆 tmpfs。
    assert cache_mb >= 3 * max_body_mb
