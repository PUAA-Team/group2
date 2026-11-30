"""Stage 46-4：mock 设备指标随时间波动（42-1 残留）。

probe.py 的 mock 设备温度/利用率/显存用量由 42-1 的固定值（42°C、5%、
1024 MiB）改为按探针调用时刻算确定性波动：同一秒内多次调用返回值一致，
温度 38–55°C、利用率 3–25%、显存已用 512–4096 MiB，均在合理区间，不触发
任何阈值告警；显存总量 24576 MiB 与驱动仍为固定值。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker import probe


def test_mock_metrics_fluctuate_within_ranges(monkeypatch):
    """三项指标在区间内波动：200 个不同秒值全在区间内，且每项至少出现两个不同值。"""
    monkeypatch.setattr(probe.shutil, "which", lambda name: None)
    monkeypatch.setenv(probe.MOCK_GPU_ENV, "1")
    temperatures, utilizations, used_memories = set(), set(), set()
    for second in range(1700000000, 1700000200):
        temperature_c, utilization, used_memory_mb = probe._mock_fluctuation(now=second)
        assert 38 <= temperature_c <= 55
        assert 3 <= utilization <= 25
        assert 512 <= used_memory_mb <= 4096
        temperatures.add(temperature_c)
        utilizations.add(utilization)
        used_memories.add(used_memory_mb)
    # 三路都在波动，不是换了写法的固定值。
    assert len(temperatures) > 1 and len(utilizations) > 1 and len(used_memories) > 1
    # devices() 走真实时间调用一次：mock 设备三项同样落在区间内，其余字段不变。
    hardware, errors = probe.devices("fp-mock")
    assert errors == []
    gpu = hardware[1]
    assert gpu["name"].startswith("mock") and gpu["uuid"] == probe.MOCK_GPU_UUID
    assert gpu["memory_mb"] == 24576 and gpu["driver"] == "mock-550.54"
    assert 38 <= gpu["temperature_c"] <= 55
    assert 3 <= gpu["utilization"] <= 25
    assert 512 <= gpu["used_memory_mb"] <= 4096


def test_mock_metrics_deterministic_within_same_second():
    """同一秒内多次调用返回值一致：_mock_fluctuation 与 _mock_cuda_device 均相同。"""
    assert probe._mock_fluctuation(now=1700000000) == probe._mock_fluctuation(now=1700000000)
    assert probe._mock_cuda_device(now=1700000000) == probe._mock_cuda_device(now=1700000000)
    # 49-2：平滑曲线下相邻秒取整后可能相同，不再断言相邻秒必不同；只断言
    # 相邻秒变化平滑（温度/利用率 ≤ 2、显存已用 ≤ 60 MiB）且仍在区间内。
    # 波动确实发生由 test_mock_metrics_fluctuate_within_ranges 的 200 秒多值
    # 断言与 49-2 的平滑测试覆盖。
    before = probe._mock_fluctuation(now=1700000000)
    after = probe._mock_fluctuation(now=1700000001)
    assert abs(after[0] - before[0]) <= 2
    assert abs(after[1] - before[1]) <= 2
    assert abs(after[2] - before[2]) <= 60
    temperature_c, utilization, used_memory_mb = after
    assert 38 <= temperature_c <= 55 and 3 <= utilization <= 25 and 512 <= used_memory_mb <= 4096
