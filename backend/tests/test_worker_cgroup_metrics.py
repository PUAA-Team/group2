from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))


def test_cgroup_v2_limits_and_memory_working_set(tmp_path, monkeypatch):
    from training_worker import system_metrics as module

    monkeypatch.setattr(module, "CGROUP_ROOT", tmp_path)
    (tmp_path / "cpu.max").write_text("200000 100000", encoding="ascii")
    (tmp_path / "memory.max").write_text(str(2 * 1024 ** 3), encoding="ascii")
    (tmp_path / "memory.current").write_text(str(512 * 1024 ** 2), encoding="ascii")
    (tmp_path / "memory.stat").write_text("inactive_file 134217728\n", encoding="ascii")

    assert module.effective_cpu_count() == 2
    assert module.memory_limit_mb() == 2048
    assert module.used_memory() == 384


def test_cgroup_v1_limits_fallback(tmp_path, monkeypatch):
    from training_worker import system_metrics as module

    monkeypatch.setattr(module, "CGROUP_ROOT", tmp_path)
    (tmp_path / "cpu").mkdir()
    (tmp_path / "cpu" / "cpu.cfs_quota_us").write_text("150000", encoding="ascii")
    (tmp_path / "cpu" / "cpu.cfs_period_us").write_text("100000", encoding="ascii")
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "memory.limit_in_bytes").write_text(str(1536 * 1024 ** 2), encoding="ascii")
    (tmp_path / "memory" / "memory.usage_in_bytes").write_text(str(300 * 1024 ** 2), encoding="ascii")

    assert module.effective_cpu_count() == 2
    assert module.memory_limit_mb() == 1536
    assert module.used_memory() == 300


def test_cgroup_cpu_utilization_uses_quota_denominator(tmp_path, monkeypatch):
    from training_worker import system_metrics as module

    monkeypatch.setattr(module, "CGROUP_ROOT", tmp_path)
    monkeypatch.setattr(module, "_previous", None)
    monkeypatch.setattr(module, "_previous_cgroup", None)
    monkeypatch.setattr(module, "used_memory", lambda: 123)
    times = iter([10.0, 11.0])
    monkeypatch.setattr(module, "_monotonic", lambda: next(times))
    (tmp_path / "cpu.max").write_text("100000 100000", encoding="ascii")
    (tmp_path / "cpu.stat").write_text("usage_usec 1000000\n", encoding="ascii")
    assert module.sample() == (None, 123)

    (tmp_path / "cpu.stat").write_text("usage_usec 1500000\n", encoding="ascii")
    assert module.sample() == (50.0, 123)


def test_probe_reports_host_identity_and_cgroup_capacity(tmp_path, monkeypatch):
    from training_worker import probe, system_metrics as module

    monkeypatch.setattr(module, "CGROUP_ROOT", tmp_path)
    assert module.metrics_source() == "host"
    (tmp_path / "cpu.max").write_text("200000 100000", encoding="ascii")
    (tmp_path / "memory.max").write_text(str(2048 * 1024 ** 2), encoding="ascii")
    assert module.metrics_source() == "cgroup"
    assert probe.memory_mb() == 2048
    assert probe.effective_cpu_count() == 2
    assert probe.host_identity()
    assert module.host_cpu_count() >= 1
    assert module.host_memory_mb() > 0
