# 真图像分割录制数据准备

- [Oxford-IIIT Pet](https://www.robots.ox.ac.uk/~vgg/data/pets/) 的每张图有像素级 trimap。官网当前标示 CC BY-SA 4.0，原始压缩包 README 另写研究用途及原图片条款；用于课程研究演示，保留来源/署名，不随仓库或发布镜像分发原数据。有对外发布需要时先核对适用条款。原始 annotation README 核对：1 前景、2 背景、3 未分类；转换成 1、0、255（忽略）。以原始归档标签说明为准。
- 下载官网的 images 和 annotations 两个原始包到本机，展开到独立目录后运行：`python scripts/prepare_pet_segmentation.py /path/to/pets /path/to/new-demo-packs`。脚本不联网，从原始 trainval 与 test 各固定抽样，保存 source.json 样本 ID；生成两个 <=10 MiB 的平台 ZIP。两包分开导入「图像语义分割」，只把 pet-trainval 用于训练。平台再从 trainval 留出验证，不把官方 test 用于训练或调参。
- 添加示例资产可以只勾选图像分割，得到小型 U-Net 和明确写作合成的 24 对几何样本。它适合验证按钮和流程，不代替真实数据。已有图像分类数据要补像素掩码后另存为分割类型；原 TinyCNN 分类模型无需修改。
- 真训练结束后用产物创建独立评估，界面展示像素级 mIoU/Dice，以及原图、标注、预测和真实失败像素；推理服务测试返回 PNG 掩码。预训练模型只用来推理时不能说现场做了训练/微调。真实 Oxford 子集训练性能和质量未实测；先用同版 Worker 试跑再选择展示样本。
