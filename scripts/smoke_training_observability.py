"""Isolated Chromium smoke against a real CPU training run.

After building frontend/web, run with local backend test deps, Playwright,
PyTorch CPU/Safetensors and Chromium. Optional GROUP2_CHROMIUM is the
path to a local binary; no deployment or user data is involved.
"""
import argparse
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend/src"), str(ROOT / "backend/tests"), str(ROOT / "worker/src")]

from fastapi.testclient import TestClient
from playwright.async_api import async_playwright
from sqlalchemy import select
import uvicorn

from model_platform.cli import bootstrap_admin, migrate
from model_platform.config import Settings
from model_platform.main import create_app
from model_platform.models import User, UserGroup
from model_platform.permissions import ACTIONS
from test_compute import enrollment, registration
from test_jobs import node_client, prepare, submit
from training_worker.journal import read_json, write_json
from training_worker.runner import run_job


def data(response):
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


@contextmanager
def segmentation_node(app, admin, workspace):
    import torch

    _, code = enrollment(admin, workspace, name="本地 CPU 分割验收")
    key = secrets.token_urlsafe(32)
    inventory = registration(code, key)
    inventory["inventory"]["runtime"].update(torch_version=torch.__version__, trainers=["image-unet-v1"])
    with TestClient(app) as worker:
        data(worker.post("/api/worker/v1/register", json=inventory))
        worker.headers["Authorization"] = "Bearer " + key
        yield worker


async def run(segmentation=False):
    with tempfile.TemporaryDirectory(prefix="group2-observability-") as tmp, socket.socket() as sock:
        root = Path(tmp)
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        settings = Settings(runtime_dir=root, database_url=None, allowed_origins=(origin,))
        migrate(settings)
        password = "test-only-visuals-password-2026"
        bootstrap_admin(settings, "owner", "Local test owner", password)
        app = create_app(settings)
        with app.state.sessions() as db:
            group = UserGroup(id="grp_initial_demo", name="Local demo quota", allow_actions=sorted(ACTIONS),
                              deny_actions=[], quota={"storage_gib": 4})
            db.add(group)
            db.flush()
            db.scalar(select(User).where(User.account == "owner")).group_id = group.id
            db.commit()

        def feed(worker, lease):
            eid = lease["execution_id"]
            directory = root / "isolated-training"
            directory.mkdir()
            path = f"/api/worker/v1/executions/{eid}"
            file = directory / ("data.zip" if segmentation else "data.csv")
            fetch = worker.get(path + "/input")
            assert fetch.status_code == 200, fetch.text
            file.write_bytes(fetch.content)
            spec_file = directory / "spec.json"
            telemetry = data(worker.get(path + "/control"))["telemetry_batch"]
            assert telemetry == 1
            write_json(spec_file, {**lease, "run_dir": str(directory), "dataset_path": str(file),
                                   "model_path": None, "telemetry_batch": telemetry})
            run_job(spec_file)
            result = read_json(directory / "result.json")
            assert result["status"] == "succeeded", result
            events = [json.loads(l) for l in (directory / "events.jsonl").read_text().splitlines()]
            assert len([row for row in events if row["type"] == "distribution"]) == 2
            for index in range(0, len(events), 16):
                data(worker.post(path + "/events/batch", json={"events": events[index:index+16]}))
            data(worker.post(path + "/artifact", files={"file": ("artifact.zip", (directory / "artifact.zip").read_bytes())}))
            data(worker.post(path + "/finish", json=result))

        with TestClient(app) as admin:
            login = data(admin.post("/api/v1/auth/login", json={"account":"owner","password":password}))
            admin.headers["X-CSRF-Token"] = login["csrf_token"]
            workspace = data(admin.post("/api/v1/workspaces", json={"name":"观测隔离验证空间"}))["id"]
            if segmentation:
                from test_segmentation import create_assets, import_pair, packaged

                base = create_assets(app, admin, workspace)
                dataset = import_pair(admin, base, "固定合成图像和掩码", packaged())
                model = data(admin.get(base + "/job-options"))["models"][0]["id"]
                payload = {"name": "图像分割观测验收", "model_version_id": model, "dataset_version_id": dataset,
                           "config": {"batch_size": 2, "epochs": 2, "learning_rate": .01}}
                job_context = segmentation_node(app, admin, workspace)
            else:
                base, payload = prepare(app, admin, workspace)
                job_context = node_client(app, admin, workspace)
            job = submit(admin, base, payload)
            with job_context as worker:
                lease = data(worker.post("/api/worker/v1/claim", json={}))
                server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
                task = asyncio.create_task(server.serve(sockets=[sock]))
                try:
                    async with async_playwright() as playwright:
                        browser = await playwright.chromium.launch(executable_path=os.getenv("GROUP2_CHROMIUM"),
                                                                    args=["--no-sandbox", "--disable-dev-shm-usage"])
                        page = await browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
                        await page.goto(origin + "/#/login")
                        await page.locator("input[name=account]").fill("owner")
                        await page.locator("input[name=password]").fill(password)
                        await page.locator("form button[type=submit]").click()
                        await page.wait_for_function("!location.hash.includes('/login')")
                        await page.goto(origin + f"/#/runs/{job['id']}?tab=metrics")
                        link = page.get_by_role("link", name="打开 TensorBoard", exact=False)
                        await link.wait_for()
                        assert await page.get_by_role("region", name="参数观测").count() == 0
                        await asyncio.to_thread(feed, worker, lease)
                        step = 3 if segmentation else 2
                        layer = "enc1.0.weight" if segmentation else "weight"
                        await page.get_by_text("Epoch 2 / 2", exact=False).wait_for(timeout=20000)
                        await page.get_by_text("损失", exact=True).wait_for()
                        if segmentation:
                            await page.get_by_text("mIoU", exact=True).wait_for()
                            await page.get_by_text("前景 IoU / Dice", exact=True).wait_for()
                        assert await page.locator(".training-view canvas").count() >= 1
                        assert await page.locator("#parameter-observatory, a[href='#parameter-observatory']").count() == 0
                        await page.set_viewport_size({"width": 390, "height": 844})
                        await page.get_by_role("slider", name="回放轮次").fill("1")
                        await page.get_by_text("Epoch 1 / 2", exact=False).wait_for()
                        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        assert await page.get_by_role("region", name="参数观测").count() == 0
                        async with page.expect_download() as info:
                            await page.get_by_role("link", name="导出事件文件", exact=True).click()
                        file = await (await info.value).path()
                        assert f"parameters/gradient/{layer}".encode() in Path(file).read_bytes()
                        from tensorboard.backend.event_processing.event_accumulator import EventAccumulator

                        events_file = root / "events.out.tfevents.observability-browser"
                        events_file.write_bytes(Path(file).read_bytes())
                        report = EventAccumulator(str(events_file), size_guidance={"histograms": 0}).Reload()
                        if segmentation:
                            for tag in ("iou/mean_validation", "dice/foreground_validation"):
                                assert [record.step for record in report.Scalars(tag)] == [step, 2 * step]
                        for signal in ("weight", "gradient"):
                            points = report.Histograms(f"parameters/{signal}/{layer}")
                            assert [point.step for point in points] == [step, 2 * step]
                            assert all(point.histogram_value.num > 0 for point in points)
                        await page.set_viewport_size({"width": 1440, "height": 900})
                        async with page.expect_popup() as opened:
                            await link.click()
                        board = await opened.value
                        await board.get_by_role("tab", name="Time Series", exact=True).wait_for(timeout=30000)
                        # A completed job may collapse the native parameter
                        # group by default. Verify authoritative plugin tags
                        # through the opened browser's authenticated session.
                        url = origin + base + f"/jobs/{job['id']}/tensorboard/view/data/plugin/histograms/tags"
                        for _ in range(40):
                            response = await board.request.get(url)
                            if response.status == 200:
                                tags = await response.text()
                                if all(f"parameters/{signal}/{layer}" in tags for signal in ("weight", "gradient")):
                                    break
                            await asyncio.sleep(.25)
                        else:
                            raise AssertionError("official TensorBoard missing actual CPU distribution tags")
                        await board.close()
                        await browser.close()
                finally:
                    server.should_exit = True
                    await task
        print("PASS: isolated actual CPU train, live metrics, official TensorBoard weight/gradient, 1440/390 epoch replay and event download")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--segmentation", action="store_true", help="exercise real CPU U-Net with synthetic masks")
    asyncio.run(run(parser.parse_args().segmentation))
