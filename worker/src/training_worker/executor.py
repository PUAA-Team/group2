import ctypes
import json
import os
from pathlib import Path
import subprocess
import time

from .journal import read_json, write_json
from .client import WorkerError
from .transfers import download, upload

EXECUTION_CONTRACT_VERSION = 1
EVENT_BATCH_ROWS = 24
EVENT_BATCH_BYTES = 60 * 1024
EVENT_DRAIN_BATCHES = 3
EVENT_DRAIN_SECONDS = 1


def pending_events(path, journal):
    if not path.exists():
        return [], False
    rows, offsets = [], []
    with path.open("rb") as stream:
        offset = journal.get("event_offset")
        if offset is None:
            # Upgrades resume old journals from their acknowledged line count.
            for _ in range(journal["cursor"]):
                stream.readline()
        else:
            stream.seek(offset)
        size = 16
        for _ in range(EVENT_BATCH_ROWS):
            line = stream.readline(64 * 1024)
            if not line:
                return list(zip(rows, offsets)), False
            if not line.endswith(b"\n"):
                return list(zip(rows, offsets)), True
            try:
                row = json.loads(line)
            except ValueError:
                return list(zip(rows, offsets)), True
            size += len(json.dumps(row, ensure_ascii=True)) + 2
            if rows and size > EVENT_BATCH_BYTES:
                return list(zip(rows, offsets)), True
            rows.append(row)
            offsets.append(stream.tell())
        return list(zip(rows, offsets)), bool(stream.read(1))



def alive(pid, proc=None):
    if proc is not None:
        return proc.poll() is None
    if not pid:
        return False
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259)
        finally:
            kernel.CloseHandle(handle)
    # Linux的僵尸进程仍可通过kill(pid, 0)，先回收已退出的直接子进程。
    try:
        waited, _ = os.waitpid(pid, os.WNOHANG)
        if waited == pid:
            return False
    except ChildProcessError:
        # Agent重启后的原子进程不再属于本进程，检查可读取的真实退出状态。
        stat = Path(f'/proc/{pid}/stat')
        try:
            if stat.read_text().rpartition(') ')[2].split()[0] in {'Z', 'X'}:
                return False
        except (OSError, IndexError):
            pass
    except OSError:
        pass
    try:
        os.kill(pid, 0); return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class Executor:
    def __init__(self, agent):
        self.agent, self.root, self.client = agent, agent.root / "executions", agent.client
        self.root.mkdir(exist_ok=True)
        self.active = {}
        self.processes = {}
        self.max_seconds = max(60, int(os.environ.get("MT_WORKER_MAX_SECONDS") or 14400))
        for item in self.root.iterdir():
            journal = read_json(item / "journal.json", {}) if item.is_dir() else {}
            if journal and not journal.get("acknowledged"):
                self.active[item.name] = journal

    def shutdown(self):
        for eid, proc in list(self.processes.items()):
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                    except OSError:
                        pass
            self.processes.pop(eid, None)

    def launch(self, assignment):
        eid = assignment["execution_id"]
        if eid in self.active:
            return
        path = self.root / eid
        old = read_json(path / "journal.json", {})
        if old:
            self.active[eid] = old; return
        path.mkdir(exist_ok=True)
        # 启动前记录身份；无法确认的启动状态保留现场，绝不重新执行相同 ID。
        journal = {"assignment": assignment, "cursor": 0, "pid": None, "phase": "uncertain" if assignment.get("redelivered") else "preparing"}
        write_json(path / "journal.json", journal); self.active[eid] = journal

    def prepare(self, path, journal):
        task = journal["assignment"]; snapshot = task["snapshot"]
        spec = {**task, "run_dir": str(path), "dataset_path": None, "model_path": None,
                "telemetry_batch": journal.get("telemetry_batch", 0)}
        prefix = f"/executions/{task['execution_id']}"
        if snapshot.get("dataset_sha256"):
            spec["dataset_path"] = str(download(self.client, prefix + "/input", snapshot["dataset_sha256"], self.agent.root / "cache/objects"))
        if snapshot.get("model_sha256"):
            spec["model_path"] = str(download(self.client, prefix + "/model", snapshot["model_sha256"], self.agent.root / "cache/objects"))
        write_json(path / "spec.json", spec)
        journal["phase"] = "launching"; write_json(path / "journal.json", journal)
        environment = os.environ.copy()
        environment["CUDA_VISIBLE_DEVICES"] = task["device"]["hardware_id"].removeprefix("nvidia:") if task["device"]["kind"] == "cuda" else ""
        environment["PYTHONIOENCODING"] = "utf-8"; environment["TOKENIZERS_PARALLELISM"] = "false"
        with (path / "process.log").open("ab") as log:
            process = subprocess.Popen([self.agent.args.trainer_python, "-B", str(self.agent.args.bundle), "run", "--spec", str(path / "spec.json")],
                                       env=environment, cwd=path, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.processes[task["execution_id"]] = process
        journal.update(pid=process.pid, phase="running", started_at=time.time())
        write_json(path / "journal.json", journal)

    def tick(self):
        for eid, journal in list(self.active.items()):
            try:
                self._tick_one(eid, journal)
            except WorkerError:
                raise
            except Exception as error:
                path = self.root / eid
                if not (path / "result.json").exists():
                    write_json(path / "result.json", {"status": "failed", "result": {}, "error": f"Worker 任务轮询异常：{type(error).__name__}: {str(error)[:400]}"})

    def _flush_events(self, path, prefix, journal, batch_supported):
        deadline = time.monotonic() + EVENT_DRAIN_SECONDS
        # Bounded catch-up after a disconnection. A slow/failed request stops
        # this burst; each confirmed batch independently persists its cursor.
        for index in range(EVENT_DRAIN_BATCHES if batch_supported else 1):
            if index and time.monotonic() >= deadline:
                return
            pending, more = pending_events(path / "events.jsonl", journal)
            if not pending:
                return
            if batch_supported:
                reply = self.client.request(prefix + "/events/batch", {"events": [row for row, _ in pending]})
                if reply.get("next_seq", 0) <= pending[-1][0]["seq"]:
                    raise WorkerError(0, "EVENT_ACK", "控制端未确认事件批次")
                journal["cursor"] += len(pending)
                journal["event_offset"] = pending[-1][1]
                write_json(path / "journal.json", journal)
            else:
                for event, offset in pending:
                    self.client.request(prefix + "/events", event)
                    journal["cursor"] += 1
                    journal["event_offset"] = offset
                    write_json(path / "journal.json", journal)
            if not more:
                return

    def _tick_one(self, eid, journal):
        path = self.root / eid; prefix = f"/executions/{eid}"
        proc = self.processes.get(eid)
        if journal.get("phase") == "running" and journal.get("started_at") and time.time() - journal["started_at"] > self.max_seconds:
            if not (path / "cancel.json").exists():
                write_json(path / "cancel.json", {"requested_at": time.time(), "reason": "timeout"})
            elif proc is not None and proc.poll() is None and time.time() - journal["started_at"] > self.max_seconds + 15:
                proc.kill()
        command = self.client.request(prefix + "/control")
        if command["finished"]:
            journal["acknowledged"] = True; write_json(path / "journal.json", journal); self.active.pop(eid); self.processes.pop(eid, None); return
        if command["stop"]:
            write_json(path / "cancel.json", {"requested_at": time.time()})
        if journal["phase"] == "preparing":
            if command["stop"]:
                write_json(path / "result.json", {"status": "stopped", "result": {}})
                journal["phase"] = "completed"
            else:
                try:
                    journal["telemetry_batch"] = int(command.get("telemetry_batch") == 1)
                    self.prepare(path, journal)
                except (ValueError, OSError, WorkerError) as error:
                    if isinstance(error, WorkerError) and error.code not in {'FILE_NOT_READY', 'MODEL_NOT_READY'}:
                        raise
                    write_json(path / "result.json", {"status": "failed", "result": {'failure_stage': 'input_transfer',
                        'failure_code': error.code if isinstance(error, WorkerError) else 'INPUT_ERROR'}, "error": str(error)[:1000]})
                    journal["phase"] = "completed"; write_json(path / "journal.json", journal)
        if journal["phase"] in {"launching", "uncertain"}:
            # 此状态表示启动回执未落盘；需人工核查，保持租约和设备占用。
            return
        for call in command["calls"]:
            call_dir = path / "calls"; call_dir.mkdir(exist_ok=True)
            result = read_json(call_dir / (call["id"] + ".result.json"), {})
            if result:
                self.client.request(prefix + "/calls/" + call["id"], result)
            elif not (call_dir / (call["id"] + ".json")).exists():
                write_json(call_dir / (call["id"] + ".json"), call["input"])
        self._flush_events(path, prefix, journal, command.get("telemetry_batch") == 1)
        result = read_json(path / "result.json", {})
        if not result and journal["phase"] == "running" and not alive(journal["pid"], proc):
            result = {"status": "failed", "result": {}, "error": "训练子进程异常退出，请查看 Worker 执行日志"}
            write_json(path / "result.json", result)
        if result:
            # The child may have written final rows after the earlier file read.
            final_rows, tail = pending_events(path / "events.jsonl", journal)
            # Process is already done before discarding a malformed final
            # fragment; keep complete lines pending until the next drain.
            if final_rows or alive(journal.get("pid"), proc):
                return
            if tail and result["status"] == "succeeded":
                # A successful child should always have closed its spool.
                # Turn corruption into an explicit outcome, not a hung lease.
                result = {"status": "failed", "result": {"failure_stage": "telemetry_spool"},
                          "error": "本地事件文件末尾不完整"}
                write_json(path / "result.json", result)
            if result["status"] == "succeeded" and journal["assignment"]["kind"] == "train":
                try:
                    upload(self.client, eid, path / "artifact.zip")
                except WorkerError as error:
                    if error.code not in {'STORAGE_LIMIT', 'GROUP_STORAGE_LIMIT', 'INVALID_ARTIFACT', 'FILE_TOO_LARGE'}:
                        raise
                    result = {'status': 'failed', 'result': {'failure_stage': 'artifact_upload'},
                              'error': '模型产物未被控制端接收：' + str(error)[:800]}
                    write_json(path / 'result.json', result)
                except ValueError as error:
                    result = {'status': 'failed', 'result': {'failure_stage': 'artifact_upload'}, 'error': str(error)[:1000]}
                    write_json(path / 'result.json', result)
            self.client.request(prefix + "/finish", result)
            journal["acknowledged"] = True; write_json(path / "journal.json", journal); self.active.pop(eid); self.processes.pop(eid, None)
