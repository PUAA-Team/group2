import { planQuestion } from "./agent-tools.js";

// Explicit navigation and built-in form actions stay local; substantive requests go to the Agent.
const localAffordances = new Set([
  "reviewSubmission", "configure", "blocked", "annotation", "logs", "failed",
  "hf_import", "local_import", "data_process", "manage_members", "manage_users", "manage_workspace",
  "permissions", "users", "members", "workspace", "evaluations", "services",
]);

export function assistantIntent(question, model, actions) {
  const tool = planQuestion(question).tool;
  const experiment = /实验流程|实验向导|完整实验|从数据到模型|端到端实验/.test(question) || (
    /(?:帮我|请|直接|尝试|替我|给我跑|开始|启动|执行)/.test(question)
    && /训练|微调|评估|跑完|实(?:验|训)|生成.*报告/.test(question)
    && !/怎么|怎样|如何|查看|查询|现有|只读|不(?:要|用)训练/.test(question)
  );
  const blocked = tool === "blocked" &&
    (!experiment || /删除|停止|终止|取消|重跑|重启|执行命令|改密码|撤销成员|创建用户|授予角色|改权限/.test(question));
  if (blocked || tool === "reviewSubmission") return { kind: "local" };
  if (!model) return { kind: tool === "help" || experiment ? "model-required" : "local" };
  if ((localAffordances.has(tool) || question.trim() === "诊断当前任务") && !experiment) return { kind: "local" };
  const readOnly = /(?:只|仅)(?:查|看|读|需了解)|不(?:要|用)(?:修改|写入|训练)|^(?:(?:请|帮我|当前|现在|本空间)\s*)?(?:有哪些|有多少|还有多少|列出|查看|查询)/.test(question.trim());
  const allowExperiment = !readOnly && ["datasets.read", "models.read", "training.read", "training.write"]
    .every(action => actions.includes(action));
  return { kind: "adaptive", allowExperiment };
}
