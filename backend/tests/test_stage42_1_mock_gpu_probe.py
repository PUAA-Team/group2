"""Stage 42-1：Mock GPU 设备探针（21-1 残留）。

probe.py 增加 mock 模式（环境变量 MT_WORKER_MOCK_GPU=1）：无 GPU 的机器上
devices()/full_probe() 返回一组虚构 GPU 设备（型号带 mock 前缀，字段齐全），
agent.py 的探针线程与心跳直接走 devices()/full_probe()，无需改动即走 mock 数据；
注册/心跳协议不动，mock 设备经 DeviceInput 校验后方可上报（temperature_c 为
DeviceInput 新增的可选字段，旧客户端不受影响）。
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker import probe
from model_platform.compute_schemas import DeviceInput, InventoryInput


def _no_gpu(monkeypatch):
    """桩掉 nvidia-smi：本机无 GPU。"""
    monkeypatch.setattr(probe.shutil, "which", lambda name: None)


def _fake_gpu(monkeypatch, stdout="GPU-aaa, NVIDIA GeForce RTX 4090, 24576, 12, 2048, 550.54\n"):
    """桩一个真实 GPU：nvidia-smi 存在且返回一行。"""
    monkeypatch.setattr(probe.shutil, "which", lambda name: "/usr/bin/nvidia-smi")

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, stdout=stdout, stderr="")

    monkeypatch.setattr(probe.subprocess, "run", fake_run)


def test_mock_devices_fields_complete(monkeypatch):
    """mock 开关打开、无 GPU 时：CPU 条目 + 一块 mock GPU，字段完整且能过后端校验。"""
    _no_gpu(monkeypatch)
    monkeypatch.setenv(probe.MOCK_GPU_ENV, "1")
    hardware, errors = probe.devices("fp-mock")
    assert errors == []
    assert len(hardware) == 2
    cpu, gpu = hardware
    assert cpu["kind"] == "cpu"
    assert gpu["kind"] == "cuda"
    assert gpu["name"].startswith("mock")
    assert gpu["uuid"] == probe.MOCK_GPU_UUID
    assert gpu["memory_mb"] == 24576
    # 46-4 起三项指标随时间波动：只断言落在区间内（温度 38–55°C、利用率
    # 3–25%、显存已用 512–4096 MiB），不再钉住 42-1 的固定值。
    assert 512 <= gpu["used_memory_mb"] <= 4096
    assert 3 <= gpu["utilization"] <= 25
    assert 38 <= gpu["temperature_c"] <= 55
    assert gpu["driver"] == "mock-550.54"
    # mock 设备清单能原样通过后端 DeviceInput / InventoryInput 校验（注册与心跳共用）。
    validated = [DeviceInput.model_validate(device) for device in hardware]
    assert 38 <= validated[1].temperature_c <= 55
    inventory = InventoryInput.model_validate({
        "hostname": "mock-worker", "platform": "Linux", "cpu_count": 4, "memory_mb": 8192,
        "devices": hardware, "errors": errors})
    assert inventory.devices[1].name.startswith("mock")


def test_mock_off_no_mock_device(monkeypatch):
    """mock 开关关闭时不走 mock：无 GPU 仍只报 CPU 条目与 nvidia_smi_unavailable。"""
    _no_gpu(monkeypatch)
    monkeypatch.delenv(probe.MOCK_GPU_ENV, raising=False)
    hardware, errors = probe.devices("fp-test")
    assert [device["kind"] for device in hardware] == ["cpu"]
    assert errors == ["nvidia_smi_unavailable"]
    # 开关取 "0" 同样不走 mock。
    monkeypatch.setenv(probe.MOCK_GPU_ENV, "0")
    hardware, errors = probe.devices("fp-test")
    assert [device["kind"] for device in hardware] == ["cpu"]
    assert errors == ["nvidia_smi_unavailable"]


def test_real_gpu_unchanged_when_mock_off(monkeypatch):
    """真机行为不变：有真实 GPU 且 mock 关闭时，照常解析 nvidia-smi，不补 mock。"""
    _fake_gpu(monkeypatch)
    monkeypatch.delenv(probe.MOCK_GPU_ENV, raising=False)
    hardware, errors = probe.devices("fp-test")
    assert errors == []
    assert [device["kind"] for device in hardware] == ["cpu", "cuda"]
    gpu = hardware[1]
    assert gpu["name"] == "NVIDIA GeForce RTX 4090" and gpu["memory_mb"] == 24576
    assert "temperature_c" not in gpu  # 真机探针不报温度，字段仍为可选。


def test_mock_ignored_when_real_gpu_present(monkeypatch):
    """mock 开关打开但本机有真实 GPU 时：真实设备优先，不补 mock。"""
    _fake_gpu(monkeypatch)
    monkeypatch.setenv(probe.MOCK_GPU_ENV, "1")
    hardware, errors = probe.devices("fp-test")
    assert errors == []
    assert [device["kind"] for device in hardware] == ["cpu", "cuda"]
    assert not hardware[1]["name"].startswith("mock")


def test_full_probe_includes_mock_device(monkeypatch, tmp_path):
    """full_probe（agent.py 注册与探针线程走的入口）同样带上 mock 设备，且整份上报能过后端校验。"""
    _no_gpu(monkeypatch)
    monkeypatch.setenv(probe.MOCK_GPU_ENV, "1")
    result = probe.full_probe("fp-mock", sys.executable, Path(__file__).resolve().parents[2] / "worker/src")
    kinds = [device["kind"] for device in result["devices"]]
    assert kinds == ["cpu", "cuda"]
    assert result["devices"][1]["name"].startswith("mock")
    assert result["errors"] == []
    # 整份 full_probe() 输出能原样通过 InventoryInput 校验（注册/上报入口共用该模型）。
    inventory = InventoryInput.model_validate(result)
    assert 38 <= inventory.devices[1].temperature_c <= 55  # 46-4 起随时间波动，只断言区间。


def test_real_full_probe_validates(monkeypatch):
    """真机 full_probe() 输出同样能过后端校验（20B-2 起上报的 cgroup 字段此前未进模型）。"""
    _no_gpu(monkeypatch)
    monkeypatch.delenv(probe.MOCK_GPU_ENV, raising=False)
    result = probe.full_probe("fp-test", sys.executable, Path(__file__).resolve().parents[2] / "worker/src")
    assert [device["kind"] for device in result["devices"]] == ["cpu"]
    inventory = InventoryInput.model_validate(result)
    assert inventory.cpu_count >= 1 and inventory.memory_mb > 0
