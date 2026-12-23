"""Fixed-volume local HTTP performance gate; never accepts remote endpoints."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
from time import perf_counter

from isolated_reliability import checked, fixture, seeded_training, workspace

REQUESTS = 80
CONCURRENCY = 8
IMPORT_SAMPLES = 1_000
IMPORTS = 5


def percentile(values, p):
    return sorted(values)[max(0, math.ceil(len(values) * p / 100) - 1)]


def measure(name, run, *, count, parallel, p95_limit, throughput_min):
    def call(index):
        start = perf_counter()
        try:
            run(index)
        except Exception as exc:
            # Only stable error types, not credentials, response bodies or text from the app.
            return ((perf_counter() - start) * 1000, type(exc).__name__)
        return ((perf_counter() - start) * 1000, None)

    for index in range(-3, 0):
        run(index)
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        values = list(pool.map(call, range(count)))
    elapsed = perf_counter() - start
    durations = [latency for latency, _ in values]
    errors = [reason for _, reason in values if reason]
    throughput = (count - len(errors)) / elapsed
    p95 = percentile(durations, 95)
    return {"scenario": name, "requests": count, "concurrency": parallel,
            "p50_ms": round(percentile(durations, 50), 2), "p95_ms": round(p95, 2),
            "p99_ms": round(percentile(durations, 99), 2), "ok_per_second": round(throughput, 2),
            "errors": errors, "p95_limit_ms": p95_limit, "min_ok_per_second": throughput_min,
            "pass": not errors and p95 <= p95_limit and throughput >= throughput_min}


def run():
    out = Path("test-results/performance")
    out.mkdir(parents=True, exist_ok=True)
    report = {"version": 1, "time_utc": datetime.now(timezone.utc).isoformat(),
              "os": platform.system(), "architecture": platform.machine(), "python": platform.python_version(),
              "logical_cpus": os.cpu_count(), "database": "SQLite", "workers": 1,
              "fixture": {"job_drafts": 24, "csv_rows": IMPORT_SAMPLES}, "scenarios": []}
    try:
        with fixture() as (client, _, _):
            base = seeded_training(client, workspace(client, "合成性能空间"), 24)
            csv = ("text,label\n" + "".join(f"合成样本{i},{i % 2}\n" for i in range(IMPORT_SAMPLES))).encode()

            def ready(_):
                assert checked(client.get("/readyz"))["data"]["status"] == "ready"

            def jobs(_):
                data = checked(client.get(base + "/jobs", params={"page_size": 20}))
                assert data["pagination"]["total"] == 24 and len(data["data"]) == 20

            def options(_):
                data = checked(client.get(base + "/job-options"))["data"]
                assert data["models"] and data["datasets"]

            def csv_import(index):
                result = checked(client.post(base + "/dataset-imports",
                    data={"name": f"合成性能导入 {index}", "task_type": "text_classification"},
                    files={"file": ("synthetic.csv", csv, "text/csv")}), 201)["data"]
                assert result["version"]["sample_count"] == IMPORT_SAMPLES

            for name, scenario in (("readyz", ready), ("training-list", jobs), ("job-options", options)):
                report["scenarios"].append(measure(name, scenario, count=REQUESTS, parallel=CONCURRENCY,
                                                   p95_limit=600, throughput_min=15))
            report["scenarios"].append(measure("csv-import-1000", csv_import, count=IMPORTS, parallel=1,
                                               p95_limit=1500, throughput_min=1))
    except Exception as exc:
        report["fixture_error"] = type(exc).__name__
        raise
    finally:
        (out / "benchmark.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return all(case["pass"] for case in report["scenarios"])


if __name__ == "__main__":
    raise SystemExit(0 if run() else "性能门禁没有通过；见 test-results/performance/benchmark.json")
