"""Chromium smoke: synthetic workspace and real HTTP, never a production URL."""
import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from isolated_reliability import checked, fixture, seeded_training, workspace


def check_browser(executable=None):
    with fixture() as (client, owner, origin), sync_playwright() as playwright:
        first = workspace(client, "合成浏览器验收空间")
        second = workspace(client, "合成隔离对照空间")
        base = seeded_training(client, first)
        browser = playwright.chromium.launch(executable_path=executable)
        try:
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
                    page.get_by_role("button", name="退出登录", exact=True).click()
                    expect(page.locator("input[name=account]")).to_be_visible()
                    assert page.request.get(origin + base + "/jobs").status == 401
                    assert not errors, errors
                    print(f"Chromium {width}: 登录、空间切换、训练列表、退出、无横向溢出通过")
        finally:
            browser.close()
    Path("test-results/browser").mkdir(parents=True, exist_ok=True)
    Path("test-results/browser/summary.md").write_text(
        "Chromium 1440 和 390：登录、空间切换、训练列表及退出；桌面 CSV 导入及 API 复验均通过。\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="已有的本地 Chromium 路径；CI 使用 Playwright 预装版本")
    check_browser(parser.parse_args().chromium)
