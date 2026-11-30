import argparse
import os
from pathlib import Path
import sys

from .probe import MOCK_GPU_ENV, mock_gpu_enabled


def _add_agent_args(parser):
    """agent 与 mock-agent 共用同一套接入参数：mock 只是多开一个开关。"""
    parser.add_argument("--controller", required=True)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--trainer-python", default=sys.executable)
    parser.add_argument("--slots", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--join-code-stdin", action="store_true")
    parser.add_argument("--allow-http", action="store_true")
    parser.add_argument("--model-cache", default=None)


def main():
    parser = argparse.ArgumentParser(description="模型训练平台 Worker")
    commands = parser.add_subparsers(dest="command", required=True)
    _add_agent_args(commands.add_parser("agent"))
    mock = commands.add_parser("mock-agent", description="Mock Worker 一键接入：同一条 agent 命令，"
                               "另加 MT_WORKER_MOCK_GPU=1（mock 探针 + mock 训练 + mock 推理），"
                               "供无 GPU 的机器先行联调平台侧流程；建接入申请时请把节点名写成 mock- 开头")
    _add_agent_args(mock)
    run = commands.add_parser("run")
    run.add_argument("--spec", required=True)
    args = parser.parse_args()
    args.bundle = Path(sys.argv[0]).resolve()
    try:
        if args.command == "mock-agent":
            # mock 开关在进程内打开：探针、训练器、推理与子进程（runner 经环境变量继承）
            # 都走同一开关。
            os.environ[MOCK_GPU_ENV] = "1"
        if args.command in {"agent", "mock-agent"} and mock_gpu_enabled():
            # 启动日志打 mock 标记防误认（42-5 收口）：mock-agent 与直接设环境变量
            # 再跑 agent 两种入口都走这里，只打印一次；run 子命令不经过 Agent，
            # 其 mock 结果本身已标 mock，不另打横幅。
            print("Mock Worker（演示节点）：不跑真实训练、不加载真实模型，"
                  "设备、训练结果与推理结果均标 mock，仅供平台联调", flush=True)
        if args.command in {"agent", "mock-agent"}:
            from .agent import Agent
            Agent(args).run()
        elif args.command == "run":
            from .runner import run_job
            run_job(Path(args.spec))
    except Exception as error:
        # 错误只输出受控说明；不打印参数、输入的接入码或凭据。
        from .client import WorkerError
        message = str(error) if isinstance(error, (WorkerError, ValueError, RuntimeError)) else type(error).__name__
        parser.exit(1, "Worker 未完成：" + message + "\n")


if __name__ == "__main__":
    main()
