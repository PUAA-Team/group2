"""Bounded official TensorBoard instances; one isolated event log per authorized job."""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic, sleep
from urllib.parse import urljoin, urlsplit

import httpx
from sqlalchemy import select

from ..errors import Problem
from ..job_models import Execution, ExecutionEvent
from .tensorboard_events import encode_events, encode_run_hparams, encode_run_end, encode_final_result


MAX_INSTANCES = 4
MAX_EVENTS = 2000
MAX_LOG_BYTES = 16 * 1024 * 1024
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_REQUEST_BYTES = 32 * 1024
IDLE_SECONDS = 120
RELOAD_SECONDS = 1
START_SECONDS = 12
REQUEST_SECONDS = 15

# The upstream server is never allowed to act as an arbitrary URL proxy.
# All installed plugins are first-party and read-only. Only these concrete
# plugin endpoints may query data via POST (TensorBoard uses form or JSON).
POST_READS = {
    "data/plugin/timeseries/timeSeries": {"application/x-www-form-urlencoded", "multipart/form-data"},
    "data/plugin/scalars/scalars_multirun": {"application/x-www-form-urlencoded", "multipart/form-data"},
    "data/plugin/hparams/experiment": {"application/json", "text/plain"},
    "data/plugin/hparams/session_groups": {"application/json", "text/plain"},
    "data/plugin/hparams/metric_evals": {"application/json", "text/plain"},
}
DEFAULT_EXPERIMENT = "experiment/defaultExperimentId/"
IDS = re.compile(r"^[a-z]{2,4}_[a-f0-9]{32}$")
SEGMENT = re.compile(r"^[A-Za-z0-9_.-]+$")


def viewer_prefix(workspace_id, job_id):
    if not IDS.fullmatch(workspace_id) or not IDS.fullmatch(job_id):
        raise Problem(404, "NOT_FOUND", "没有此训练任务")
    return f"/api/v1/workspaces/{workspace_id}/jobs/{job_id}/tensorboard/view"


def validated_path(path, method, content_type=""):
    if len(path) > 512 or (path and any(not SEGMENT.fullmatch(p) or p in (".", "..")
                                        for p in path.split("/"))):
        raise Problem(404, "NOT_FOUND", "不支持的 TensorBoard 路径")
    # The native Angular UI prefixes its data URLs with a single default
    # experiment ID. The platform is intentionally one job / one experiment.
    normalized = path.removeprefix(DEFAULT_EXPERIMENT)
    if normalized.startswith("experiment/"):
        raise Problem(404, "NOT_FOUND", "不支持的 TensorBoard 实验")
    if method == "POST":
        if normalized not in POST_READS:
            raise Problem(405, "INVALID_REQUEST", "TensorBoard 仅允许只读查询")
        if content_type.split(";", 1)[0].strip().lower() not in POST_READS[normalized]:
            raise Problem(415, "INVALID_REQUEST", "不支持的 TensorBoard 查询格式")
    # Never expose debug log locations or plugin entry frames/redirects
    # (the selected first-party components have no user-supplied file access).
    if normalized == "data/logdir" or normalized == "data/plugin_entry.html" or normalized.startswith("plugin/"):
        raise Problem(404, "NOT_FOUND", "不支持的 TensorBoard 路径")
    return path


@dataclass
class Viewer:
    path: Path
    prefix: str
    process: subprocess.Popen | None = None
    port: int | None = None
    cursor: int = 0
    count: int = 0
    size: int = 0
    last_sync: float = -100.0
    touched: float = 0.0
    refs: int = 0
    no_validation: bool = False
    hparams_written: bool = False
    finalized: bool = False
    last_step: int = 0

    @property
    def eventfile(self):
        return self.path / "runs" / "events.out.tfevents.platform"

    def sync(self, db, job):
        if monotonic() - self.last_sync < RELOAD_SECONDS:
            return
        rows = db.scalars(select(ExecutionEvent).join(Execution).where(
            Execution.job_id == job.id, ExecutionEvent.seq > self.cursor,
            ExecutionEvent.type.in_(("metric", "distribution")),
        ).order_by(ExecutionEvent.seq).limit(MAX_EVENTS - self.count + 1)).all()
        if self.count + len(rows) > MAX_EVENTS:
            raise Problem(413, "TOO_MANY_METRICS", "TensorBoard 最多读取 2000 条指标")
        payload = encode_events(rows, job.result or {}, include_header=self.size == 0, allow_empty=True)
        hparams_written, finalized = self.hparams_written, self.finalized
        last_step = self.last_step
        for row in rows:
            step = next((row.payload.get(k) for k in ("step", "epoch")
                         if type(row.payload.get(k)) is int and 0 <= row.payload[k] < 2**63), None)
            if step is not None:
                last_step = max(last_step, step)
        if payload and self.size == 0:
            metric = next((row for row in rows if row.type == "metric"), None)
            if metric is not None:
                metadata = encode_run_hparams(job, metric)
                if metadata:
                    payload = metadata + encode_events(rows, job.result or {}, include_header=False)
                    hparams_written = True
        if not finalized and job.status in {"succeeded", "failed", "stopped", "cancelled"}:
            finished = db.scalar(select(Execution.finished_at).where(Execution.job_id == job.id))
            if finished is not None:
                payload += encode_final_result(job, finished, last_step, include_header=self.size == 0 and not payload)
                if hparams_written:
                    payload += encode_run_end(job.status, finished, last_step)
                finalized = True
        if self.size + len(payload) > MAX_LOG_BYTES:
            raise Problem(413, "TOO_MANY_METRICS", "TensorBoard 事件文件超过大小限制")
        if payload:
            # File writer may crash mid-write; don't advance cursor until append
            # succeeds. Roll back any partial write before next retry.
            with self.eventfile.open("ab+") as output:
                try:
                    output.write(payload)
                    output.flush()
                except OSError:
                    output.seek(self.size)
                    output.truncate()
                    raise
            self.size += len(payload)
        self.hparams_written, self.finalized, self.last_step = hparams_written, finalized, last_step
        self.count += len(rows)
        if rows:
            self.cursor = rows[-1].seq
        self.last_sync = monotonic()

    def launch(self):
        # The worker receives only telemetry directory and fixed command flags.
        # No inherited database URL, API tokens, HF proxy, or persisted shell auth.
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "LD_LIBRARY_PATH",
                                                   "LANG", "LC_ALL") if key in os.environ}
        env.update({"PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
                    "HOME": str(self.path), "TMPDIR": str(self.path), "TEMP": str(self.path),
                    "TMP": str(self.path), "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
        # Absolute wrapper path avoids inheriting application PYTHONPATH.
        self.process = subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).with_name("tensorboard_program.py")), self.prefix],
            cwd=self.path, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = monotonic() + START_SECONDS
        while monotonic() < deadline:
            if self.process.poll() is not None:
                break
            if (self.path / "port").is_file():
                port = int((self.path / "port").read_text(encoding="ascii"))
                if 0 < port < 65536:
                    self.port = port
                    return
            sleep(0.05)
        raise Problem(503, "TENSORBOARD_UNAVAILABLE", "TensorBoard 启动未完成，请稍后重试")

    def close(self):
        if self.process is not None:
            if self.process.stdin:
                self.process.stdin.close()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        try:
            shutil.rmtree(self.path)
        except FileNotFoundError:
            pass


class TensorboardPool:
    def __init__(self, settings):
        # Production API mounts this as a bounded tmpfs. Local mode uses the
        # existing private runtime temp root. No external path input.
        configured = os.environ.get("MT_TENSORBOARD_RUNTIME_DIR")
        # Test fixtures that supply another runtime must never inherit the
        # production cache mount even when launched inside a release container.
        use_mount = configured and os.environ.get("MT_RUNTIME_DIR") == str(settings.runtime_dir)
        self.root = Path(configured) if use_mount else settings.runtime_dir / "temp" / "tensorboard"
        self.lock = Lock()
        self.slots = BoundedSemaphore(8)
        self.viewers = {}
        self.stop_event = None
        self.thread = None

    def _expire(self):
        for key, viewer in list(self.viewers.items()):
            if not viewer.refs and (monotonic() - viewer.touched >= IDLE_SECONDS or
                                    (viewer.process and viewer.process.poll() is not None)):
                viewer.close()
                del self.viewers[key]

    def _reap(self, stop):
        while not stop.wait(5):
            with self.lock:
                self._expire()

    def _start_reaper(self):
        if self.thread is None or not self.thread.is_alive():
            self.stop_event = Event()
            self.thread = Thread(target=self._reap, args=(self.stop_event,), daemon=True)
            self.thread.start()

    def close(self):
        if self.stop_event:
            self.stop_event.set()
        with self.lock:
            for viewer in self.viewers.values():
                viewer.close()
            self.viewers.clear()
        if self.thread:
            self.thread.join(timeout=2)
        self.thread = None

    @contextmanager
    def acquire(self, db, job, *, sync):
        if not self.slots.acquire(blocking=False):
            raise Problem(503, "TENSORBOARD_BUSY", "TensorBoard 请求较多，请稍后重试")
        viewer = None
        key = (job.workspace_id, job.id)
        try:
            if not self.lock.acquire(timeout=START_SECONDS + 1):
                raise Problem(503, "TENSORBOARD_BUSY", "TensorBoard 正在初始化，请稍后重试")
            try:
                self._expire()
                existing = self.viewers.get(key)
                no_validation = (job.result or {}).get("validation_samples") == 0
                # A legacy run can report a final zero validation count. Its
                # previously written cache must be rebuilt with the same filter
                # as the download endpoint, never continue showing stale values.
                if existing and existing.no_validation != no_validation:
                    if existing.refs:
                        raise Problem(503, "TENSORBOARD_BUSY", "TensorBoard 正在刷新，请稍后重试")
                    existing.close()
                    del self.viewers[key]
                    existing = None
                if existing is None:
                    if len(self.viewers) >= MAX_INSTANCES:
                        raise Problem(503, "TENSORBOARD_BUSY", "同时最多打开 4 个训练的 TensorBoard，请稍后重试")
                    self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
                    path = Path(tempfile.mkdtemp(prefix="viewer-", dir=self.root))
                    existing = Viewer(path, viewer_prefix(*key), no_validation=no_validation)
                    try:
                        (path / "runs").mkdir(mode=0o700)
                        existing.sync(db, job)
                        existing.launch()
                    except OSError:
                        existing.close()
                        raise Problem(503, "TENSORBOARD_UNAVAILABLE", "TensorBoard 临时日志或程序暂不可用") from None
                    except Exception:
                        existing.close()
                        raise
                    self.viewers[key] = existing
                    self._start_reaper()
                elif sync:
                    existing.sync(db, job)
                viewer = existing
                viewer.refs += 1
                viewer.touched = monotonic()
            finally:
                self.lock.release()
            yield viewer
        finally:
            if viewer:
                with self.lock:
                    viewer.refs -= 1
                    viewer.touched = monotonic()
            self.slots.release()

    @staticmethod
    def proxy(viewer, path, method, query, body, content_type):
        target = f"http://127.0.0.1:{viewer.port}{viewer.prefix}/{path}"
        if query:
            target += "?" + query
        headers = {"Accept-Encoding": "identity"}
        if method == "POST":
            headers["Content-Type"] = content_type
        try:
            with httpx.Client(trust_env=False, follow_redirects=False, timeout=REQUEST_SECONDS) as client:
                with client.stream(method, target, content=body, headers=headers) as upstream:
                    # Bound decompressed output as well as the total response,
                    # don't relay unsafe caching, Set-Cookie, CORS, or server headers.
                    size = 0
                    chunks = []
                    deadline = monotonic() + REQUEST_SECONDS
                    for chunk in upstream.iter_bytes():
                        size += len(chunk)
                        if size > MAX_RESPONSE_BYTES or monotonic() > deadline:
                            raise Problem(502, "TENSORBOARD_RESPONSE_LIMIT", "TensorBoard 响应超过限制")
                        chunks.append(chunk)
                    response_headers = {"Content-Type": upstream.headers.get("content-type", "application/octet-stream"),
                                        "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"}
                    location = upstream.headers.get("location")
                    if location:
                        absolute = urlsplit(urljoin(target, location))
                        if (absolute.scheme != "http" or absolute.hostname != "127.0.0.1" or
                                absolute.port != viewer.port or not absolute.path.startswith(viewer.prefix + "/")):
                            raise Problem(502, "TENSORBOARD_UNAVAILABLE", "TensorBoard 返回不支持的跳转")
                        response_headers["Location"] = absolute.path + ("?" + absolute.query if absolute.query else "")
                    return upstream.status_code, b"".join(chunks), response_headers
        except httpx.HTTPError:
            raise Problem(503, "TENSORBOARD_UNAVAILABLE", "TensorBoard 暂时不可用，请稍后重试") from None
