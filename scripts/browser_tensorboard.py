"""Chromium acceptance of official standalone TensorBoard via platform auth."""
import argparse
import hashlib
import io
import json
import struct
import zipfile
import re
import secrets
from pathlib import Path
import time

import httpx
from playwright.sync_api import expect, sync_playwright

from isolated_reliability import checked, fixture, seeded_training, workspace

# Exactly the production gateway's policy. The local live HTTP fixture has
# no nginx process; add the same header in the browser test, not in production.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def seed_events(client, origin, base, space):
    job = checked(client.get(base + "/jobs"))["data"][0]
    job = checked(client.post(base + f"/jobs/{job['id']}/submit",
                              headers={"If-Match": str(job["revision"])}))["data"]
    enrollment = checked(client.post("/api/v1/admin/enrollments", json={
        "workspace_id": space, "name": "合成 TensorBoard 节点", "platform": "linux",
        "controller_url": origin, "state_dir": "/tmp/tb-fixture", "auto_approve": True,
    }), 201)["data"]
    code = re.search(r"enr_[a-f0-9]{32}\.[A-Za-z0-9_-]+", enrollment["command"]).group()
    key = secrets.token_urlsafe(32)
    with httpx.Client(base_url=origin, trust_env=False) as worker:
        checked(worker.post("/api/worker/v1/register", json={
            "protocol_version": 1, "join_code": code,
            "installation_id": "00000000-0000-0000-0000-000000000001",
            "machine_id": "a" * 64, "credential_digest": hashlib.sha256(key.encode()).hexdigest(),
            "slots": 1, "inventory": {"hostname": "tb-fixture", "platform": "linux",
                "cpu_count": 2, "memory_mb": 1600,
                "runtime": {"torch_version": "fixture", "cuda_available": False,
                            "execution_contract_version": 1, "trainers": ["text-classifier-v1"]},
                "devices": [{"uuid": "cpu-test", "kind": "cpu", "name": "CPU", "memory_mb": 1600}]},
        }))
        worker.headers["Authorization"] = f"Bearer {key}"
        execution = checked(worker.post("/api/worker/v1/claim", json={}))["data"]["execution_id"]
        checked(worker.post(f"/api/worker/v1/executions/{execution}/events/batch", json={"events": [
            {"seq": 1, "type": "started", "payload": {}},
            {"seq": 2, "type": "metric", "payload": {"epoch": 1, "step": 3, "loss": .7}},
            {"seq": 3, "type": "distribution", "payload": {"epoch": 1, "step": 3, "tensors": [
                {"name": "conv.weight", "kind": "weight", "elements": 3, "samples": 3,
                 "min": -2., "max": 3., "p05": -2., "p50": 0., "p95": 3.,
                 "sum": 1., "sum_squares": 13., "edges": [-2., 0., 3.], "counts": [1, 1, 1]},
                {"name": "conv.weight", "kind": "gradient", "elements": 2, "samples": 2,
                 "min": 1., "max": 1., "p05": 1., "p50": 1., "p95": 1.,
                 "sum": 2., "sum_squares": 2., "edges": [1.], "counts": [2]},
            ]}},
        ]}))
    return job["id"], key, execution


def check_browser(executable=None):
    with fixture() as (client, owner, origin), sync_playwright() as playwright:
        space = workspace(client, "合成 TensorBoard 验收空间")
        base = seeded_training(client, space)
        job_id, worker_key, execution = seed_events(client, origin, base, space)
        with playwright.chromium.launch(executable_path=executable) as browser:
            with browser.new_context(viewport={"width": 1500, "height": 1200}) as context:
                def apply_gateway_csp(route):
                    response = route.fetch()
                    route.fulfill(response=response, headers={**response.headers, "content-security-policy": CSP})
                # CSP of the top-level HTML governs its scripts and data.
                # Keep subresources on direct live HTTP, rather than replacing
                # every browser resource with a synthetic route.fetch request.
                context.route(origin + base + f"/jobs/{job_id}/tensorboard/view/", apply_gateway_csp)
                def debug(response):
                    if "tensorboard/view/" in response.url and response.status >= 400:
                        req = response.request
                        print("TB error",response.status,req.method,req.url.split("?")[0], req.headers.get("content-type"), req.headers.get("origin"),response.text()[:300],flush=True)
                context.on("response", debug)
                page = context.new_page()
                page.goto(origin + "/#/runs")
                page.locator("input[name=account]").fill(owner["account"])
                page.locator("input[name=password]").fill(owner["password"])
                page.locator("form button[type=submit]").click()
                selector = page.get_by_role("combobox", name="当前工作空间")
                expect(selector).to_be_visible()
                selector.select_option(space)
                page.goto(origin + f"/#/runs/{job_id}?tab=metrics")
                link = page.get_by_role("link", name="打开 TensorBoard", exact=False)
                expect(link).to_be_visible(timeout=15000)
                # The former custom TensorBoard parameter panel is gone.
                # Keep ordinary monitoring and the standard event export.
                expect(page.get_by_role("region", name="参数观测")).to_have_count(0)
                expect(page.locator("#parameter-observatory, a[href='#parameter-observatory']")).to_have_count(0)
                expect(page.get_by_text("TENSORBOARD · 参数观测", exact=True)).to_have_count(0)
                expect(page.get_by_text("损失", exact=True)).to_be_visible()
                expect(page.get_by_role("link", name="导出事件文件", exact=True)).to_be_visible()
                expect(page.get_by_role("slider", name="回放轮次")).to_be_visible()
                def assert_chart_fit():
                    # Do not let clipping hide a stale desktop-sized canvas.
                    # ECharts resizes asynchronously through ResizeObserver.
                    page.wait_for_function("""() => {
                        const boxes = [...document.querySelectorAll('.metric-plot-surface')];
                        return boxes.length > 0 && boxes.every(box => {
                            const canvas = box.querySelector('canvas');
                            return canvas && box.clientWidth > 0 &&
                                Math.abs(canvas.clientWidth - box.clientWidth) <= 1;
                        }) && document.documentElement.scrollWidth <= innerWidth;
                    }""", timeout=5000)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

                assert_chart_fit()
                for _ in range(4):
                    page.set_viewport_size({"width": 390, "height": 844})
                    # The stale canvas must not extend the outer page, even
                    # before its asynchronous resize has completed.
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert_chart_fit()
                    expect(link).to_be_visible()
                    expect(page.get_by_role("region", name="参数观测")).to_have_count(0)
                    page.set_viewport_size({"width": 1500, "height": 1200})
                    assert_chart_fit()
                # Also exercise first mount directly at mobile width.
                page.set_viewport_size({"width": 390, "height": 844})
                page.reload()
                expect(link).to_be_visible(timeout=15000)
                assert_chart_fit()
                expect(page.get_by_role("link", name="导出事件文件", exact=True)).to_be_visible()
                expect(page.get_by_role("slider", name="回放轮次")).to_be_visible()
                page.set_viewport_size({"width": 1500, "height": 1200})
                assert_chart_fit()
                with context.expect_page() as opened:
                    link.click()
                board = opened.value
                board.wait_for_load_state("domcontentloaded", timeout=30000)
                errors = []
                board.on("pageerror", lambda exc: errors.append(str(exc)))
                board.on("console", lambda message: errors.append(message.text) if message.type == "error" and
                         "Content Security Policy" in message.text else None)
                expect(board).to_have_title(re.compile("^TensorBoard"), timeout=30000)
                # Official UI must finish rendering, not merely return an
                # index HTML. Time Series consumes native TensorBoard data.
                expect(board.get_by_text("loss/train", exact=True).first).to_be_visible(timeout=30000)
                expect(board.get_by_text("parameters/weight/conv.weight", exact=True).first).to_be_visible(timeout=30000)
                expect(board.get_by_text("parameters/gradient/conv.weight", exact=True).first).to_be_visible(timeout=30000)
                # Initial chart has actual 0.7 point, not just card titles.
                expect(board.get_by_text("0.7", exact=True).first).to_be_visible(timeout=15000)
                with httpx.Client(base_url=origin, trust_env=False, headers={"Authorization": "Bearer " + worker_key}) as worker:
                    checked(worker.post(f"/api/worker/v1/executions/{execution}/events/batch", json={"events": [
                        {"seq": 4, "type": "metric", "payload": {"epoch": 2, "step": 6, "loss": .3}},
                        {"seq": 5, "type": "distribution", "payload": {"epoch": 2, "step": 6, "tensors": [
                            {"name": "conv.weight", "kind": "weight", "elements": 3, "samples": 3,
                             "min": -1., "max": 2., "p05": -1., "p50": 0., "p95": 2.,
                             "sum": 1., "sum_squares": 5., "edges": [-1., 0., 2.], "counts": [1, 1, 1]},
                            {"name": "conv.weight", "kind": "gradient", "elements": 2, "samples": 2,
                             "min": .5, "max": .5, "p05": .5, "p50": .5, "p95": .5,
                             "sum": 1., "sum_squares": .5, "edges": [.5], "counts": [2]},
                        ]}},
                    ]}))
                # Official server refresh interval is five seconds. Trigger a
                # data query after append, then reload the native page after
                # the server sees two actual steps; no new instance/job.
                root = origin + base + f"/jobs/{job_id}/tensorboard/view/"
                deadline = time.monotonic() + 18
                while time.monotonic() < deadline:
                    runs = board.request.get(root + "data/runs").json()
                    if runs:
                        series = board.request.get(root + "data/plugin/scalars/scalars", params={
                            "tag": "loss/train", "run": runs[0]}).json()
                        if [row[1] for row in series] == [3, 6]:
                            break
                    time.sleep(.3)
                else:
                    raise AssertionError("Opened TensorBoard did not ingest new Worker event")
                with board.expect_response(lambda response: "timeSeries" in response.url and
                                           response.status == 200 and "loss/train" in (response.request.post_data or ""),
                                           timeout=30000) as latest:
                    board.get_by_role("button", name=re.compile("Last Updated:")).click()
                native_data = latest.value.json()
                assert "0.300" in str(native_data) or "0.3" in str(native_data), native_data
                expect(board.get_by_text("loss/train", exact=True).first).to_be_visible(timeout=30000)
                expect(board.get_by_text("parameters/weight/conv.weight", exact=True).first).to_be_visible(timeout=30000)
                board.get_by_role("button", name="Close side pane").click()
                board.wait_for_timeout(2000)
                assert not errors, errors
                expect(board.get_by_text("Data failed to load.", exact=True)).to_have_count(0)
                path = Path("test-results/browser/tensorboard.png")
                path.parent.mkdir(parents=True, exist_ok=True)
                board.screenshot(path=str(path))
                print("Official TensorBoard UI: native loss/weight/gradient plots and refreshed second event; session-authenticated new tab")
                # The legacy native HParams UI uses JSON carried as text/plain;
                # ensure the standalone application renders its actual config.
                board.get_by_role("tab", name="hparams", exact=True).click()
                expect(board.get_by_text("epochs", exact=False).first).to_be_visible(timeout=20000)
                expect(board.get_by_text("batch_size", exact=False).first).to_be_visible(timeout=20000)
                # Finish the synthetic Worker protocol run with actual aggregate
                # result receipt; native Images must render the generated PNG.
                artifact = io.BytesIO()
                header = json.dumps({"weight": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
                with zipfile.ZipFile(artifact, "w") as archive:
                    archive.writestr("manifest.json", json.dumps({"format_version": 1, "trainer_id": "text-classifier-v1"}))
                    archive.writestr("weights.safetensors", struct.pack("<Q", len(header)) + header + struct.pack("<f", 1))
                with httpx.Client(base_url=origin, trust_env=False,
                                  headers={"Authorization": "Bearer " + worker_key}) as worker:
                    checked(worker.post(f"/api/worker/v1/executions/{execution}/artifact",
                                        files={"file": ("artifact.zip", artifact.getvalue())}))
                    checked(worker.post(f"/api/worker/v1/executions/{execution}/finish", json={
                        "status": "succeeded", "result": {"validation_samples": 8, "training_samples": 24,
                            "accuracy": .75, "macro_precision": .75, "macro_recall": .75, "macro_f1": .75,
                            "labels": ["fixture A", "fixture B"], "confusion_matrix": [[3,1],[1,3]]},
                    }))
                deadline = time.monotonic() + 18
                while time.monotonic() < deadline:
                    tags = board.request.get(root + "data/plugin/images/tags")
                    if tags.status == 200 and "confusion_matrix" in tags.text():
                        break
                    time.sleep(.3)
                else:
                    raise AssertionError("TensorBoard did not ingest final aggregate matrix")
                board.get_by_role("tab", name="Time Series", exact=True).click()
                board.get_by_role("button", name=re.compile("Last Updated:")).click()
                matrix = board.get_by_text("final/validation/confusion_matrix", exact=True)
                group = board.get_by_role("button", name="Expand group").filter(has_text="final")
                expect(group).to_be_visible(timeout=30000)
                with board.expect_response(lambda response: "imageData" in response.url and response.status == 200,
                                           timeout=30000) as pixels:
                    group.click()
                    expect(matrix.first).to_be_visible(timeout=30000)
                    matrix.first.scroll_into_view_if_needed()
                assert pixels.value.body().startswith(b"\x89PNG"), "native image route must return PNG bytes"
                # Native Time Series loads image bytes from the Images plugin.
                expect(board.get_by_text("Data failed to load.", exact=True)).to_have_count(0)
                board.screenshot(path="test-results/browser/tensorboard-final-matrix.png")
                # Revoke browser session; all future data requests rejected.
                page.get_by_role("button", name="退出登录", exact=True).click()
                expect(page.locator("input[name=account]")).to_be_visible()
                assert board.request.get(board.url.split("#")[0] + "data/plugin/scalars/tags").status == 401


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="已有本地 Chromium 路径")
    check_browser(parser.parse_args().chromium)
