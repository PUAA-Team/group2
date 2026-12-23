const CPU_DEVICE = ["cpu", "CPU"];
const GPU_DEVICE = ["cuda", "GPU"];
const LIGHTWEIGHT = {
  "text-cnn-v1": "字符级卷积，适合用短文本做 CPU 分类实验。",
  "image-depthwise-v1": "深度可分离卷积，适合用 CPU 做低分辨率图像分类。",
  "image-unet-v1": "小型 U-Net，用于带像素掩码的语义分割。",
  "smollm2-lora-v1": "约 1.35 亿参数，建议用短英文指令做 LoRA；Worker 需预装固定底模。",
};

export const isLoraTrainer = id => id === "qwen-lora-v1" || id === "smollm2-lora-v1";
export const recommendedDevice = (model, taskType = model?.task_type) =>
  taskType === "llm_sft" && model?.trainer_id !== "smollm2-lora-v1" ? "cuda" : "cpu";
export const trainingDevices = (model, taskType = model?.task_type, mock = false) =>
  mock || recommendedDevice(model, taskType) === "cuda" ? [GPU_DEVICE] : [CPU_DEVICE, GPU_DEVICE];

export function trainingRecipe(model) {
  const artifact = model.source_ref?.startsWith("artifact://") || model.source_ref?.startsWith("upload://");
  return isLoraTrainer(model.trainer_id) ? (artifact ? "从已有 Adapter 二次微调" : "从预训练底模做 LoRA") :
    (artifact ? "从已有权重继续训练" : "从零训练");
}

export const trainerDescription = model => LIGHTWEIGHT[model?.trainer_id];
export const lightweightTrainer = taskType => ({
  text_classification: "text-cnn-v1", image_classification: "image-depthwise-v1", image_segmentation: "image-unet-v1", llm_sft: "smollm2-lora-v1",
})[taskType];
