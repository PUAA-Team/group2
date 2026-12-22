"""Small, deterministic summaries. Never send raw tensors or user inputs."""
from bisect import bisect_left
import math
import re

MAX_TENSORS = 4
MAX_SAMPLES = 2048
BINS = 16


def summarize(values, name, kind, elements):
    values = sorted(value for value in values if math.isfinite(value))
    if not values:
        return None
    lo, hi = values[0], values[-1]
    # Equal-width buckets on the sampled range, with inclusive upper edges.
    # Collapse duplicates after rounding (including constant parameters).
    edges = sorted(set([min(hi, lo + (hi - lo) * k / BINS) for k in range(1, BINS) if lo < hi] + [hi]))
    counts = [0] * len(edges)
    for value in values:
        counts[bisect_left(edges, value)] += 1

    def percentile(fraction):
        index = fraction * (len(values) - 1)
        base = int(index)
        return values[base] + (values[min(base + 1, len(values) - 1)] - values[base]) * (index - base)

    return {"name": name, "kind": kind, "elements": elements, "samples": len(values),
            "min": lo, "max": hi, "p05": percentile(.05), "p50": percentile(.50), "p95": percentile(.95),
            "sum": math.fsum(values), "sum_squares": math.fsum(v * v for v in values), "edges": edges, "counts": counts}


def monitored_parameters(model, *, adapters_only=False):
    choices = []
    for name, value in model.named_parameters():
        if not value.requires_grad or value.ndim < 2 or not re.fullmatch(r"[A-Za-z0-9_.]{1,120}", name):
            continue
        if adapters_only and not any(part in {"lora_A", "lora_B"} for part in name.split(".")):
            continue
        choices.append((name, value))
    if len(choices) <= MAX_TENSORS:
        return choices
    # Take early and late layers; not just the first block of a deep model.
    return choices[:2] + choices[-2:]


def sample_parameters(parameters, kind):
    out = []
    for name, parameter in parameters:
        tensor = parameter.grad if kind == "gradient" else parameter
        if tensor is None or not tensor.is_contiguous() or not tensor.numel():
            continue
        try:
            size = tensor.numel()
            # On CUDA, only the bounded strided sample is materialized on CPU.
            trim = tensor.detach().view(-1)[::max(1, (size + MAX_SAMPLES - 1) // MAX_SAMPLES)]
            stats = summarize(trim.float().cpu().tolist(), name, kind, size)
        except (RuntimeError, ValueError, OverflowError):
            # Observability cannot change whether an optimizer step succeeds.
            continue
        if stats:
            out.append(stats)
    return out
