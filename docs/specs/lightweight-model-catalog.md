# 轻量模型选型与训练规范

- 保留文本线性分类、TinyCNN 和 Qwen3-0.6B 模板及历史模型产物。新增文本 Tiny TextCNN（字符、局部顺序）、轻量图像 Depthwise CNN 和 SmolLM2-135M-Instruct LoRA。前两者只复用现有分类数据合同，语义分割仍随独立 PR。
- 模型登记、教学预置、训练类型授权、数据血缘、调度、取消、评估和推理沿用平台原合同。模型选型展示方法、推荐设备、来源与初始化方式。已有产物继续训练／二次微调重新创建优化器，不宣称恢复训练中断时的优化器或步数。所有权重只读受控 safetensors。
- 文本结构：最多 2,048 个训练集字符、128 个字符序列、16 维 embedding、32 通道宽度 3 一维卷积；未知与填充分开，数据集上限仍由平台约束。图像结构：32px 输入，两组 depthwise/pointwise 卷积和轻量分类头；不把名字包装成预训练 MobileNet。
- SmolLM2 基于 Apache-2.0 [官方发布](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/tree/12fd25f77366fa6b3b4b768ec3050bf629380bac)，固定 `12fd25f77366fa6b3b4b768ec3050bf629380bac`；演示用英文。已有指令 JSONL 合同，只在答案 token 上做监督，冻结基座，训练 q/v 投影 LoRA；支持 CPU 和 CUDA（若设备与依赖满足）。CPU 教学预置建议 1 轮、短序列、小样本，并不承诺训练速度或任务泛化质量。训练节点预置官方 snapshot，仅从本地缓存读、不执行自定义代码；调度能力报告区分缓存未就绪。Qwen 的 CUDA 约束保留。不引入从零预训练、DAPT、QLoRA 或在线取模型行为。
- 验收：三种新增模板可以按数据类型和授权发现；新 Worker 能领任务，缺少模板能力的旧 Worker 不领取。CPU 上真的前向/反向、生成和重新加载受控产物，兼容产物可接着微调。验证独立评估／推理、旧模型和跨空间、分类标签与训练权限不变；无模型缓存时应有提示；不得将隔离微小数据结果宣传为实际模型质量。

## 使用与预置

1. 新建训练 → 选择任务类型 → 点击「添加本类型轻量模型和样本」。动作只在当前空间具有模型和数据集写权限时提供，不会自动启动任务，也不会替换已有版本。
2. 文本和图像直接使用有对应模板能力的 PyTorch Worker。SmolLM2 需要已装项目 Worker 的 Transformers、PEFT、Accelerate 依赖并在对应 Worker 主机提前运行：

   ```bash
   python scripts/cache_smollm2.py --cache-dir /your/worker/model-cache
   ```

   缓存目录应与 Worker 的 `--model-cache` 一致；未指定时使用 Worker 状态目录下 `cache/huggingface` 。刷新节点运行时探测。固定原始 bf16 权重约 269 MB；CPU 使用 float32，模型载入还需要额外内存，不把文件大小称为 RAM 需求。Worker 与控制面接口仍为 v1；先更新控制面，再更新旧 Worker。旧 Worker 在新控制面仍接原有模板，但不会领取新增模板。
3. 先从基础模板训练/LoRA，得到可选的模型版本。要继续训练，选已有版本；SmolLM2 二次微调必须对同一基座、同一 rank。分类的已有权重继续训练必须保持原标签定义。独立评估时用另一个版本，不把内部验证结果当测试。
4. SmolLM2 的课程样本是英文，实际使用须依据目标任务选数据；现有中文 Qwen 仍受 CUDA 约束。没有量化、从零预训练或保存优化器断点的流程变更。
