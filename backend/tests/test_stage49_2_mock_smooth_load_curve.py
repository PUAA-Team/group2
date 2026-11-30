"""Stage 49-2：mock 设备指标改走平滑负载曲线（46-4 残留）。

46-4 的 _mock_fluctuation 按整秒 epoch 乘法哈希打散，秒级跳变不像真实负载；
本轮改为按时间的平滑正弦叠加曲线（温度/利用率/显存用量三路各取不同周期与
相位，0.7 慢周期 + 0.3 快周期）：同一秒内多次调用返回值一致、随时间连续变化，
相邻秒变化平滑，仍落在 46-4 的区间内（温度 38–55°C、利用率 3–25%、显存已用
512–4096 MiB）；显存总量 24576 MiB 与驱动仍为固定值。
相邻秒变化上限（10 万秒窗口实测：温度 1、利用率 1、显存已用 35 MiB）
按理论斜率留出余量后钉为温度/利用率 ≤ 2、显存已用 ≤ 60 MiB。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker import probe


def test_mock_metrics_change_smoothly_between_adjacent_seconds():
    """相邻秒变化平滑：1000 秒窗口内每路相邻秒差值有界（温度/利用率 ≤ 2、
    显存已用 ≤ 60 MiB），且三路都在波动、不是换了写法的固定值。"""
    previous = None
    seen = [set(), set(), set()]
    for second in range(1700000000, 1700001000):
        value = probe._mock_fluctuation(now=second)
        assert 38 <= value[0] <= 55
        assert 3 <= value[1] <= 25
        assert 512 <= value[2] <= 4096
        for index in range(3):
            seen[index].add(value[index])
        if previous is not None:
            assert abs(value[0] - previous[0]) <= 2
            assert abs(value[1] - previous[1]) <= 2
            assert abs(value[2] - previous[2]) <= 60
        previous = value
    # 三路都在 1000 秒内波动，不是固定值。
    assert len(seen[0]) > 1 and len(seen[1]) > 1 and len(seen[2]) > 1


def test_mock_metrics_deterministic_within_same_second_smooth():
    """同一秒内多次调用返回值一致：_mock_fluctuation 与 _mock_cuda_device 均相同；
    200 秒窗口内三路各取多个不同值（平滑曲线仍在波动，不是固定值）。"""
    assert probe._mock_fluctuation(now=1700000000) == probe._mock_fluctuation(now=1700000000)
    assert probe._mock_cuda_device(now=1700000000) == probe._mock_cuda_device(now=1700000000)
    seen = [set(), set(), set()]
    for second in range(1700000000, 1700000200):
        value = probe._mock_fluctuation(now=second)
        for index in range(3):
            seen[index].add(value[index])
    assert len(seen[0]) > 1 and len(seen[1]) > 1 and len(seen[2]) > 1
