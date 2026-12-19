"""只记录训练器产生的汇总值，避免向控制端转发节点标准输出。"""


def log_epoch(runtime, epoch, epochs, step, loss, validation_loss=None, accuracy=None, validation_accuracy=None):
    parts = [f"Epoch {epoch}/{epochs}", f"Step {step}", f"loss={loss:.6g}"]
    if accuracy is not None:
        parts.append(f"accuracy={accuracy:.4f}")
    if validation_loss is not None:
        parts.append(f"val_loss={validation_loss:.6g}")
    if validation_accuracy is not None:
        parts.append(f"val_accuracy={validation_accuracy:.4f}")
    runtime.log("  ".join(parts))
