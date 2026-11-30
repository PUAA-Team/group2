"""Stage 23-1：CSP 去掉 style-src 'unsafe-inline' 回归测试（纯文本校验，不依赖数据库与 Docker）。

覆盖：live/ 前端模板里不再有任何行内 style 属性与 <style> 元素；
frontend/web（Vue）里没有行内样式绑定；两个 nginx 模板的 CSP 均已收紧为
style-src 'self' 且不再出现 'unsafe-inline'。

说明：经 JS 设置元素 style 属性（如状态提示条定位、进度条宽度）不受
CSP style-src 限制，故 progressBar 只输出 data-progress、渲染后由
applyProgressWidths() 经 CSSOM 赋值宽度的做法是合规的。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / "frontend" / "live"
WEB_SRC = ROOT / "frontend" / "web" / "src"
DEPLOY = ROOT / "deploy" / "server"


def iter_files(base, suffixes):
    return [path for path in sorted(base.rglob("*"))
            if path.is_file() and path.suffix in suffixes]


def test_live_has_no_inline_style_attribute():
    offenders = []
    for path in iter_files(LIVE, {".js", ".html"}):
        text = path.read_text(encoding="utf-8")
        if 'style="' in text or "<style" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"live/ 仍有行内样式：{offenders}"


def test_web_src_has_no_inline_style_binding():
    offenders = []
    for path in iter_files(WEB_SRC, {".vue", ".ts", ".js"}):
        text = path.read_text(encoding="utf-8")
        if 'style="' in text or ":style" in text or "v-bind:style" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"frontend/web/src 仍有行内样式绑定：{offenders}"


def test_nginx_templates_csp_without_unsafe_inline():
    for name in ("nginx-http.conf.template", "nginx-https.conf.template"):
        text = (DEPLOY / name).read_text(encoding="utf-8")
        csp = re.search(r'Content-Security-Policy "([^"]+)"', text).group(1)
        assert "style-src 'self'" in csp, f"{name} 的 CSP 应为 style-src 'self'"
        assert "'unsafe-inline'" not in csp, f"{name} 的 CSP 不应再出现 'unsafe-inline'"


def test_progress_width_uses_data_attribute_not_inline_style():
    components = (LIVE / "components.js").read_text(encoding="utf-8")
    assert "data-progress" in components, "progressBar 应输出 data-progress"
    assert "applyProgressWidths" in components, "应有渲染后经 CSSOM 赋值宽度的钩子"
    assert "el.style.width" in components, "宽度应经 CSSOM 设置，而非行内样式"
    app = (LIVE / "app.js").read_text(encoding="utf-8")
    assert "applyProgressWidths(root)" in app, "主渲染流程应在 innerHTML 注入后调用赋值钩子"


def test_chart_legend_colors_use_css_rules():
    css = (LIVE / "live.css").read_text(encoding="utf-8")
    for palette, line, color in (("history", "0", "#1664c0"), ("history", "1", "#276d62"),
                                 ("metric", "0", "#176bc1"), ("metric", "1", "#198a71")):
        rule = f'.chart-legend[data-palette="{palette}"][data-line="{line}"] {{ --line:{color}; }}'
        assert rule in css, f"live.css 缺少图例色板规则：{rule}"
