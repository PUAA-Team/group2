"""Chromium smoke: synthetic workspace and real HTTP, never a production URL."""
import argparse
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from isolated_reliability import checked, fixture, seeded_training, workspace


def check_agent_history(page, origin, base, width):
    """Real assistant UI with controlled synthetic history responses, no model request."""
    url = origin + base + "/adaptive-agents"
    run_id = "synthetic-history"
    title = "合成历史会话"
    created = "2026-01-01T00:00:00Z"
    def messages(first, last):
        return [{"sequence": n, "kind": "message",
                 "payload": {"role": "assistant" if n % 2 else "user", "text": f"合成历史消息 {n:02d}", "at": created}}
                for n in range(first, last + 1)]
    newest = {"id": run_id, "goal": title, "engine": "direct", "status": "done", "revision": 1,
              "model_target": {"endpoint": "https://example.invalid/v1", "model": "fixture"},
              "history": {"items": messages(21, 40), "before": 21}}
    pending = []
    requested = []
    def route_history(route):
        cursor = int(parse_qs(urlsplit(route.request.url).query)["before"][0])
        requested.append(cursor)
        pending.append(route)
    def reply(route, value):
        route.fulfill(status=200, json={"data": value})
    page.route(url, lambda route: reply(route, [{"id": run_id, "goal": title, "engine": "direct",
                                               "status": "done", "created_at": created}]))
    page.route(url + "/" + run_id, lambda route: reply(route, newest))
    page.route(url + "/" + run_id + "/history?*", route_history)
    try:
        page.goto(origin + "/#/training-assistant")
        if width < 851:
            page.get_by_role("button", name="显示或隐藏会话").click()
        page.locator(".session-link.history-link").filter(has_text=title).click()
        history = page.locator(".adaptive .chat-feed")
        button = page.get_by_role("button", name="查看更早消息", exact=True)
        expect(button).to_be_attached()
        history.evaluate("(element) => { element.scrollTop = 0 }")
        expect(button).to_be_visible()
        style = button.evaluate("(element) => { const s = getComputedStyle(element); const r = element.getBoundingClientRect();"
                                "return { radius: parseFloat(s.borderRadius), height: r.height, width: r.width,"
                                "left: r.left, right: r.right, font: s.fontSize, border: s.borderTopWidth }; }")
        assert style["radius"] >= 100 and style["font"] == "13px" and style["border"] == "1px", style
        assert style["height"] >= (44 if width < 550 else 36) and 0 <= style["left"] < style["right"] <= width, style
        page.screenshot(path=f"test-results/browser/history-button-{width}.png")
        button.focus()
        page.keyboard.press("Tab")
        page.keyboard.press("Shift+Tab")
        expect(button).to_be_focused()
        assert button.evaluate("(element) => getComputedStyle(element).outlineStyle") == "solid"
        anchor = page.get_by_text("合成历史消息 21", exact=True)
        anchor_y = anchor.bounding_box()["y"]
        button.press("Space")
        loading = page.get_by_role("button", name="正在读取…", exact=True)
        expect(loading).to_be_disabled()
        expect(loading).to_have_attribute("aria-busy", "true")
        loading.evaluate("(element) => element.click()")
        assert requested == [21], requested
        reply(pending.pop(0), {"items": messages(11, 20), "before": 11})
        oldest = page.get_by_text("合成历史消息 11", exact=True)
        expect(oldest).to_be_attached()
        expect(button).to_be_enabled()
        expect(button).to_have_attribute("aria-busy", "false")
        assert abs(anchor.bounding_box()["y"] - anchor_y) <= 3, "loading older messages should preserve scroll anchor"
        history.evaluate("(element) => { element.scrollTop = 0 }")
        button.click()
        expect(loading).to_be_disabled()
        assert requested == [21, 11], requested
        reply(pending.pop(0), {"items": messages(1, 10), "before": None})
        expect(page.get_by_text("合成历史消息 01", exact=True)).to_be_attached()
        expect(button).to_have_count(0)
        assert page.locator(".adaptive .message p").all_text_contents() == [f"合成历史消息 {n:02d}" for n in range(1, 41)]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print(f"Chromium {width}: 历史入口样式、键盘、加载、分页与末页隐藏通过")
    finally:
        page.unroute(url)
        page.unroute(url + "/" + run_id)
        page.unroute(url + "/" + run_id + "/history?*")


def check_browser(executable=None):
    with fixture() as (client, owner, origin), sync_playwright() as playwright:
        first = workspace(client, "合成浏览器验收空间")
        second = workspace(client, "合成隔离对照空间")
        base = seeded_training(client, first)
        browser = playwright.chromium.launch(executable_path=executable)
        try:
            Path("test-results/browser").mkdir(parents=True, exist_ok=True)
            for width, height in ((1440, 900), (390, 844)):
                with browser.new_context(viewport={"width": width, "height": height}) as context:
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(type(exc).__name__))
                    page.goto(origin + "/#/runs")
                    expect(page.locator("input[name=account]")).to_be_visible()
                    page.locator("input[name=account]").fill(owner["account"])
                    page.locator("input[name=password]").fill(owner["password"])
                    page.locator("form button[type=submit]").click()
                    selector = page.get_by_role("combobox", name="当前工作空间")
                    expect(selector).to_be_visible()
                    selector.select_option(first)
                    page.goto(origin + "/#/runs")
                    expect(page.locator("h1")).to_have_text("训练任务")
                    expect(page.get_by_text("合成训练 000", exact=True)).to_be_visible()
                    selector.select_option(second)
                    expect(selector).to_have_value(second)
                    expect(page.get_by_text("合成训练 000", exact=True)).to_have_count(0)
                    selector.select_option(first)
                    expect(page.get_by_text("合成训练 000", exact=True)).to_be_visible()
                    if width == 1440:
                        page.goto(origin + "/#/datasets/new")
                        page.locator("input[name=name]").fill("浏览器合成数据")
                        page.locator("input[name=file]").set_input_files(
                            {"name": "fixture.csv", "mimeType": "text/csv", "buffer": b"text,label\nhello,0\nworld,1\n"})
                        page.get_by_role("button", name="校验并预览", exact=True).click()
                        expect(page.get_by_role("heading", name="样本预览")).to_be_visible()
                        page.get_by_role("button", name="导入并创建数据集").click()
                        expect(page.get_by_role("heading", name="浏览器合成数据", exact=True)).to_be_visible()
                        import_items = checked(client.get(base + "/datasets", params={"q": "浏览器合成数据"}))["data"]
                        assert [item["name"] for item in import_items] == ["浏览器合成数据"]
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, "horizontal page overflow")
                    check_agent_history(page, origin, base, width)
                    page.get_by_role("button", name="退出登录", exact=True).click()
                    expect(page.locator("input[name=account]")).to_be_visible()
                    assert page.request.get(origin + base + "/jobs").status == 401
                    assert not errors, errors
                    print(f"Chromium {width}: 登录、空间切换、训练列表、退出、无横向溢出通过")
        finally:
            browser.close()
    Path("test-results/browser").mkdir(parents=True, exist_ok=True)
    Path("test-results/browser/summary.md").write_text(
        "Chromium 1440 和 390：登录、空间切换、训练列表及退出；桌面 CSV 导入及 API 复验均通过；历史消息入口用合成分页回执验证样式、键盘、加载状态及顺序。\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="已有的本地 Chromium 路径；CI 使用 Playwright 预装版本")
    check_browser(parser.parse_args().chromium)
