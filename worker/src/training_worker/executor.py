import ctypes
import json
import os
from pathlib import Path
import subprocess
import threading
import time

from .journal import read_json, write_json
from .client import WorkerError
from .probe import mock_gpu_enabled
from .transfers import download, upload

EXECUTION_CONTRACT_VERSION = 1
# 61-3：执行租约 30 秒（后端 claim 建执行与每次 /control 都续到 now + 30 秒）。
# prepare() 下载期间主循环被堵住、/control 停摆，10 秒续一次留足余量
# （一次续租失败，下次 10 秒后重试仍在 30 秒窗口内）。
LEASE_RENEW_INTERVAL_SECONDS = 10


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

    def _renew_leases(self, stop_event):
        # 61-3：prepare() 下载期间主循环被堵住，/control 停摆，30 秒租约会
        # 过期；下载走后台线程续租——每 10 秒给全部在队执行调一次 /control。
        # 只续租，不处理返回的 stop/finished：停止信号仍由下轮 tick 的
        # /control 正常接；单次续租失败只打印、不中断下载（下轮 tick 或
        # 下次续租会再试，失败本身不比现状更差）。
        while not stop_event.wait(LEASE_RENEW_INTERVAL_SECONDS):
            for eid in list(self.active):
                try:
                    self.client.request(f"/executions/{eid}/control")
                except WorkerError as error:
                    print(f"Worker 续租失败：{error.code}", flush=True)

    def prepare(self, path, journal):
        task = journal["assignment"]; snapshot = task["snapshot"]
        spec = {**task, "run_dir": str(path), "dataset_path": None, "model_path": None}
        prefix = f"/executions/{task['execution_id']}"
        # mock 模式：训练/评估/在线服务都不读真实数据与模型，不下载、不因输入
        # 未就绪而失败；mock 推理不加载权重，模型产物同样不用下载。
        if not (mock_gpu_enabled() and task.get("kind") in {"train", "evaluation", "service"}):
            # 61-3：下载是同步阻塞调用，一次下满两个文件（数据集 + 模型，
            # 各 ≤64 MiB）可能超过 30 秒租约；下载期间另起守护线程按时间
            # 续租，下载结束即停。状态机不变：journal 仍是 preparing，
            # 崩溃后下轮重进 prepare 重新下载，缓存命中文件直接复用。
            stop_renewal = threading.Event()
            renewer = threading.Thread(target=self._renew_leases, args=(stop_renewal,), daemon=True)
            renewer.start()
            try:
                if snapshot.get("dataset_sha256"):
                    spec["dataset_path"] = str(download(self.client, prefix + "/input", snapshot["dataset_sha256"], self.agent.root / "cache/objects"))
                if snapshot.get("model_sha256"):
                    spec["model_path"] = str(download(self.client, prefix + "/model", snapshot["model_sha256"], self.agent.root / "cache/objects"))
            finally:
                stop_renewal.set()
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
                    self.prepare(path, journal)
                except (ValueError, OSError, WorkerError) as error:
                    if isinstance(error, WorkerError) and error.code not in {'FILE_NOT_READY', 'MODEL_NOT_READY'}:
                        raise
                    write_json(path / "result.json", {"status": "failed", "result": {'failure_stage': 'input_transfer',
                        'failure_code': error.code if isinstance(error, WorkerError) else 'INPUT_ERROR'}, "error": str(error)[:1000]})
                    journal["phase"] = "completed"; write_json(path / "journal.json", journal)
        if journal["phase"] in {"launching", "uncertain"} and not read_json(path / "result.json", {}):
            if journal["phase"] == "uncertain" and not (path / "spec.json").exists():
                # 61-2：重投递且本地无启动记录——prepare() 从未运行。
                # spec.json 只在 prepare() 里、Popen 之前写出，且
                # write_json 是临时文件 + fsync + 原子替换，因此无
                # spec.json 即无训练子进程，没有任何一方会再写出
                # result.json；继续隔离只会让活着的 Agent 每轮调
                # /control 续租、作业与设备永远卡住（租约回收只在
                # claim() 时跑，满槽节点根本不再调 claim；另见
                # docs/stage61-2）。按已有结果口径自己写出结案结果，
                # 走下面的正常 /finish 流程：已要求停止时落为已停止，
                # 否则落为启动失败（后端 finish 同样会把 stopping
                # 作业映射为 stopped，双重保障）。
                result = {"status": "stopped", "result": {}} if command["stop"] else {
                    "status": "failed",
                    "result": {"failure_stage": "launching", "failure_code": "LAUNCH_UNCONFIRMED"},
                    "error": "Worker 未能确认启动状态：执行被重新下发，但本地没有启动记录（无 spec.json、无训练子进程），无法继续等待孤儿结果。",
                }
                write_json(path / "result.json", result)
                journal["phase"] = "completed"; write_json(path / "journal.json", journal)
            else:
                # launching（或 uncertain 但已有 spec.json）：仍可能有孤儿
                # 训练子进程在跑，保持隔离、人工核查（60-5）。
                return
        for call in command["calls"]:
            call_dir = path / "calls"; call_dir.mkdir(exist_ok=True)
            result = read_json(call_dir / (call["id"] + ".result.json"), {})
            if result:
                self.client.request(prefix + "/calls/" + call["id"], result)
            elif not (call_dir / (call["id"] + ".json")).exists():
                write_json(call_dir / (call["id"] + ".json"), call["input"])
        events_file = path / "events.jsonl"
        if events_file.exists():
            lines = events_file.read_text(encoding="utf-8").splitlines()
            # 尾行未完整写入时等待下一轮。
            for line in lines[journal["cursor"]:journal["cursor"] + 100]:
                try:
                    event = json.loads(line)
                except ValueError:
                    break
                self.client.request(prefix + "/events", event)
                journal["cursor"] += 1; write_json(path / "journal.json", journal)
        result = read_json(path / "result.json", {})
        if not result and journal["phase"] == "running" and not alive(journal["pid"], proc):
            result = {"status": "failed", "result": {}, "error": "训练子进程异常退出，请查看 Worker 执行日志"}
            write_json(path / "result.json", result)
        if result and (not events_file.exists() or journal["cursor"] >= len(events_file.read_text(encoding="utf-8").splitlines())):
            # 结果文件写成后仍等进程退出，避免提前释放设备。
            if alive(journal.get("pid"), proc):
                return
            if result["status"] == "succeeded" and journal["assignment"].get("kind") == "train":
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
