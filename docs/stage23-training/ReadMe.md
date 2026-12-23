# 训练监控与实验对比

手动体验材料见 [CPU 文本情感分类](./cpu-example/操作说明.md)，包含 16 条 CSV 数据、内置模型登记参数和训练配置。

基线为 `gly/training` 上的 `6ffc290`。已选定 A 用于单次训练详情、B 用于训练列表多选对比。[独立样例](../../frontend/design-review/training/) 只演示交互。真实页面通过 Vue 和 ECharts 展示授权工作空间的训练事件。运行步骤见 [本地运行与验收](./运行与验收.md)。

## 先看哪一类信息

**A · 训练监控** 面向一次训练。先看进度、耗时和验证指标，再对照训练与验证曲线，检查同一时段的资源变化。时间轴控制整页，暂停只影响回放。分类结果在同一任务内切换查看。

**B · 实验对比** 面向同一验证集的多次实验。先选实验、查看指标与配置差异，再按轮次叠加曲线。每条曲线对应一个实验，选中实验名称可以查看该次分类结果。两套方案共享同一份按轮次生成的合成记录。

两种入口均保留任务名称和数据版本，蓝色名称用于可点击的详情。正文和图表标签从 14 px 起，标题 20 px，面板标题 16 px。控件高至少 32 px，表格行高至少 40 px，使用 6 px 控件、8 px 面板和 10 px 对话框圆角。窄屏将图表改为单列，表格独立滚动。参考 [云管控型模板](../stage4/云管控型前端模板提示词.md)、[Apache ECharts](https://github.com/apache/echarts) 和 [TensorBoard](https://github.com/tensorflow/tensorboard)。

## 数据与接口边界

原基线的详情页每次从头读取事件，最多 25 批。本分支通过 `GET /api/v1/workspaces/{workspace_id}/jobs/{job_id}/events?after=...` 每批读取至多 200 条，按同一空间、任务和执行序号继续读取，切换执行后重新加载。文本与图像分类每轮上报训练及验证损失、准确率，Qwen LoRA 上报损失。轮次与优化步是两个独立横轴。缺少验证样本时不展示占位零值，缺少实际采样时保留缺失。

样例使用三个文本分类实验，固定五类、同一验证集。准确率取混淆矩阵对角线总数除以样本数，按实际类别统计召回率，按预测类别统计精确率，Macro F1 为各类 F1 的算术平均。平滑只影响线条，导出和结果统计用原值。真实分类任务只展示已有结果，不从最终矩阵反推历史样本。语言模型应单独展示验证损失、困惑度与响应 Token 数。

## 正式实现契约

保留原有任务详情、日志和产物操作。指标页以任务和执行 ID 为边界，按已读取的最后序号拉取后续事件。对比通过原有接口分别请求 2 至 6 个训练任务，只允许同任务类型、同数据版本、同验证比例与种子。比较原始值，平滑只影响折线。图表依赖在 Vue 中按需加载，旧静态入口保留基础表格与曲线。

Worker 每轮结束发送一条数值型 metric，沿用 epoch、step、loss、accuracy、val_loss 和 val_accuracy。补充 learning_rate、elapsed_seconds（从训练循环开始计时）、samples_per_second（本轮训练样本数除以含验证的本轮秒数）、validation_samples。cpu_percent、ram_percent 为所在主机占用，gpu_percent、vram_percent 仅采集已分配 GPU 的设备占用。可选指标缺失时省略，不改变数据库。分类最终矩阵和语言模型困惑度只用于最终结果。

`GET /api/v1/workspaces/{workspace_id}/jobs/{job_id}/tensorboard` 复用任务读取鉴权。返回下载型 `application/octet-stream` 文件，按上报顺序写 TensorBoard Event，横轴优先优化步，缺失时使用轮次。仅允许已知数字标量。非训练任务或无可用标量返回 409，超出允许事件数返回 413，未登录、无权、跨空间沿用现有错误。文件不含样本、日志、凭据和模型文件。下载时权限有效，下载后由持有人管理副本。现行版本另可通过 [官方 TensorBoard](../官方TensorBoard运行与验收.md) 直接打开每个训练任务独立的原生程序；本地下载脚本仍保留。

## 实现边界

接口定义见 [OpenAPI](./openapi.json)。导出最多 2000 条指标事件，采用 TFRecord 和标量 Event 的二进制格式。编码参考 [TensorBoard RecordWriter](https://github.com/tensorflow/tensorboard/blob/master/tensorboard/summary/writer/record_writer.py) 和 [Event 协议](https://github.com/tensorflow/tensorboard/blob/master/tensorboard/compat/proto/event.proto)。本机已在独立环境验证 TensorBoard 2.22.0 读取，不需要在控制端安装 TensorFlow。历史任务不回填设备采样，已下载的文件不会随空间权限变动被收回。
