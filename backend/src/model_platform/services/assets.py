from ..errors import Problem

SMOLLM2_TRAINER = "smollm2-lora-v1"
SMOLLM2_REPO = "HuggingFaceTB/SmolLM2-135M-Instruct"
SMOLLM2_REVISION = "12fd25f77366fa6b3b4b768ec3050bf629380bac"
LORA_TRAINERS = {"qwen-lora-v1", SMOLLM2_TRAINER}


TRAINERS = [
    {"id": "text-classifier-v1", "task_type": "text_classification", "name": "文本线性分类", "execution_available": True},
    {"id": "image-classifier-v1", "task_type": "image_classification", "name": "TinyCNN 图像分类", "execution_available": True},
    {"id": "text-cnn-v1", "task_type": "text_classification", "name": "Tiny TextCNN 文本分类", "execution_available": True},
    {"id": "image-depthwise-v1", "task_type": "image_classification", "name": "Depthwise CNN 图像分类", "execution_available": True},
    {"id": "image-unet-v1", "task_type": "image_segmentation", "name": "小型 U-Net 图像分割", "execution_available": True},
    {"id": "qwen-lora-v1", "task_type": "llm_sft", "name": "Qwen LoRA", "execution_available": True},
    {"id": SMOLLM2_TRAINER, "task_type": "llm_sft", "name": "SmolLM2‑135M LoRA", "execution_available": True},
]


def check_trainer(task_type, trainer_id):
    if not any(item["id"] == trainer_id and item["task_type"] == task_type for item in TRAINERS):
        raise Problem(422, "VALIDATION_ERROR", "任务与训练模板不匹配")
