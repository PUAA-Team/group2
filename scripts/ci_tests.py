"""本地和 GitHub Actions 共用的测试入口。依赖安装与 Vue 构建独立执行。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "test-results"
TARGET = 80
MODULES = {
    "认证与权限": ("api/auth.py", "services/identity.py", "permissions.py"),
    "数据集导入": ("api/datasets.py", "services/datasets.py", "services/dataset_files.py",
              "services/dataset_mapping.py"),
    "训练作业与调度": ("api/jobs.py", "services/jobs.py", "services/scheduler.py"),
}


def summary(folder, lines):
    text = "\n".join(lines) + "\n"
    print(text)
    (folder / "summary.md").write_text(text, encoding="utf-8")
    if dest := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(dest, "a", encoding="utf-8") as stream:
            stream.write(text)


def backend_summary(report):
    data = json.loads(report.read_text(encoding="utf-8"))
    files = {name.replace("\\", "/"): item["summary"] for name, item in data["files"].items()}
    rows = ["## 后端行覆盖率", "", "| 模块 | 已覆盖 / 可执行 | 行覆盖率 | 目标 |",
            "| --- | ---: | ---: | --- |"]
    passed = True
    for module, paths in MODULES.items():
        # 使用完整清单索引，缺文件直接报错。行数加权，比较时不四舍五入。
        stats = [files["src/model_platform/" + path] for path in paths]
        hit = sum(file["covered_lines"] for file in stats)
        total = sum(file["num_statements"] for file in stats)
        if not total:
            raise ValueError(f"{module} 没有可执行行")
        ok = 100 * hit >= TARGET * total
        passed &= ok
        rows.append(f"| {module} | {hit} / {total} | {hit / total:.2%} | "
                    f"{'通过' if ok else '未达标'}（{TARGET}%） |")
    totals = data["totals"]
    hit, total = totals["covered_lines"], totals["num_statements"]
    rows.append(f"| 后端整体 | {hit} / {total} | {hit / total:.2%} | 仅统计 |")
    summary(report.parent, rows)
    return passed


def backend():
    out = REPORTS / "backend"
    out.mkdir(parents=True, exist_ok=True)
    env = {key: value for key, value in os.environ.items() if not key.startswith("MT_")}
    env.update(PYTHONUTF8="1", COVERAGE_FILE=str(out / ".coverage"))
    subprocess.run([
        sys.executable, "-B", "-m", "pytest", "-q", "-ra", "--tb=short",
        f"--junitxml={out / 'junit.xml'}", "--cov=src/model_platform", "--cov-report=term",
        f"--cov-report=json:{out / 'coverage.json'}", f"--cov-report=xml:{out / 'coverage.xml'}",
        f"--cov-report=html:{out / 'html'}",
    ], cwd=ROOT / "backend", env=env, check=True)
    if not backend_summary(out / "coverage.json"):
        raise SystemExit("存在未达到覆盖率目标的核心模块")


def frontend():
    out = REPORTS / "frontend"
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "node", "--test", "--test-isolation=none", "--experimental-test-coverage",
        "--test-coverage-include=live/**/*.js", "--test-coverage-include=js/**/*.js",
        "--test-reporter=spec", "--test-reporter-destination=stdout",
        "--test-reporter=junit", f"--test-reporter-destination={out / 'junit.xml'}",
        "--test-reporter=lcov", f"--test-reporter-destination={out / 'lcov.info'}",
    ], cwd=ROOT / "frontend", check=True)
    lines = (out / "lcov.info").read_text(encoding="utf-8").splitlines()
    hit = sum(int(line[3:]) for line in lines if line.startswith("LH:"))
    total = sum(int(line[3:]) for line in lines if line.startswith("LF:"))
    if not total:
        raise ValueError("前端覆盖率报告没有可执行行")
    summary(out, ["## 前端行覆盖率", "",
                  f"Node 测试加载的 live 和 js 脚本覆盖 {hit} / {total} 行（{hit / total:.2%}）。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["backend", "frontend"])
    args = parser.parse_args()
    try:
        (backend if args.suite == "backend" else frontend)()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
