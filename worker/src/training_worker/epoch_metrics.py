"""按训练轮次记录标量。资源比例反映主机和分配设备的整体使用量。"""
import subprocess
import time

from . import system_metrics
from .probe import memory_mb


def device_usage(hardware_id):
    uid = hardware_id.removeprefix("nvidia:")
    if not uid.startswith("GPU-"):
        return {}
    try:
        raw = subprocess.run(
            ["nvidia-smi", f"--id={uid}", "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=1, check=True)
        load, used, total = [part.strip() for part in raw.stdout.split(",")]
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    values = {}
    if load.isdigit() and int(load) <= 100:
        values["gpu_percent"] = int(load)
    if used.isdigit() and total.isdigit() and 0 < int(total) and int(used) <= int(total):
        values["vram_percent"] = round(100 * int(used) / int(total), 2)
    return values


class EpochMetrics:
    def __init__(self, device):
        self.gpu = device.get("hardware_id") if device["kind"] == "cuda" else None
        self.next_sample = 0
        self.memory = memory_mb()
        system_metrics.sample()
        self.start = self.previous = time.monotonic()

    def record(self, epoch, step, optimizer, samples, validation, **values):
        now = time.monotonic()
        row = dict(epoch=epoch, step=step, learning_rate=optimizer.param_groups[0]["lr"],
                   elapsed_seconds=now - self.start, validation_samples=validation)
        row.update({k: v for k, v in values.items() if validation or not k.startswith("val_")})
        if now > self.previous:
            row["samples_per_second"] = samples / (now - self.previous)
        cpu, ram = system_metrics.sample()
        if cpu is not None:
            row["cpu_percent"] = cpu
        if ram is not None and self.memory and 0 <= ram <= self.memory:
            row["ram_percent"] = round(100 * ram / self.memory, 2)
        if self.gpu and now >= self.next_sample:
            row.update(device_usage(self.gpu))
            self.next_sample = now + 3
        self.previous = time.monotonic()
        return row
