from __future__ import annotations

import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

HARDWARE_GPUS: tuple[str, ...] = ("T4", "L4", "A100", "H100", "G4", "CPU")
GPU_CHOICES: tuple[str, ...] = ("AUTO", *HARDWARE_GPUS)
DEFAULT_UNAVAILABLE_TTL_S = 900.0

CATALOG_SIZES_GB: dict[str, float] = {
    "qwen4:35b-a3b": 37.0,
    "qwen4:35b-a3b-q4_k_m": 37.0,
    "qwen4:35b-a3b-gguf-bf16": 114.0,
    "qwen3.5:4b": 4.0,
    "qwen3.5:9b": 7.6,
    "qwen3.6:27b": 19.0,
    "qwen3.6:27b-coding": 19.0,
    "qwen3.6:35b": 23.0,
    "deepseek-r1:8b": 5.2,
    "deepseek-r1:14b": 9.0,
    "deepseek-r1:32b": 20.0,
    "deepseek-r1:70b": 43.0,
    "deepseek-coder-v2:16b": 8.9,
    "hf.co/katya228/apertus-v1.5-70b-text-gguf:apertus-70b-q4_k_m.gguf": 43.0,
}


@dataclass(frozen=True)
class UnavailableRecord:
    gpu: str
    status: int
    recorded_at: float


def canonical_gpu(label: str) -> str:
    """Normalize hardware labels such as 'Tesla T4' or 'NVIDIA A100-SXM4-40GB' to a GPU code."""
    upper = label.strip().upper()
    if upper in GPU_CHOICES:
        return upper
    for code in ("H100", "A100", "L4", "T4", "G4"):
        if re.search(rf"(?<![A-Z0-9]){code}(?![A-Z0-9])", upper):
            return code
    if "CPU" in upper or upper == "NONE":
        return "CPU"
    return upper


def estimate_model_size_gb(model: str) -> float | None:
    key = model.strip().lower()
    if key in CATALOG_SIZES_GB:
        return CATALOG_SIZES_GB[key]
    match = re.search(r"(?:^|[:/._-])(\d+(?:\.\d+)?)b(?=$|[:/._-])", key)
    if not match:
        return None
    params_b = float(match[1])
    if any(token in key for token in ("bf16", "fp16", "f16")):
        return round(params_b * 2.1, 1)
    return round(params_b * 0.62, 1)


def default_gpu_order(model: str) -> list[str]:
    size = estimate_model_size_gb(model)
    if size is not None and size >= 35:
        return ["H100", "A100", "G4", "L4", "T4"]
    if size is not None and size >= 18:
        return ["A100", "L4", "G4", "H100", "T4"]
    return ["L4", "T4", "A100", "G4", "H100"]


def auto_gpu_candidates(
    model: str,
    eligible_gpus: Sequence[str] | None = None,
    custom_order: Sequence[str] = (),
    unavailable: Mapping[str, UnavailableRecord] | None = None,
) -> list[str]:
    base: list[str] = []
    source = custom_order if custom_order else default_gpu_order(model)
    for item in source:
        code = canonical_gpu(item)
        if code in HARDWARE_GPUS and code not in base:
            base.append(code)
    if not base:
        base = default_gpu_order(model)

    if eligible_gpus is not None:
        allowed = {canonical_gpu(item) for item in eligible_gpus}
        filtered = [
            gpu for gpu in base if gpu in allowed or (gpu == "CPU" and "CPU" in custom_order)
        ]
        if filtered:
            candidates = filtered
        else:
            extras = [
                canonical_gpu(item)
                for item in eligible_gpus
                if canonical_gpu(item) in HARDWARE_GPUS
            ]
            candidates = list(dict.fromkeys(extras)) or ["CPU"]
    else:
        candidates = base

    if not unavailable:
        return candidates

    fresh = [gpu for gpu in candidates if gpu not in unavailable]
    demoted = sorted(
        (gpu for gpu in candidates if gpu in unavailable),
        key=lambda gpu: unavailable[gpu].recorded_at,
    )
    return fresh + demoted


class GpuAvailabilityTracker:
    def __init__(self, ttl_s: float = DEFAULT_UNAVAILABLE_TTL_S) -> None:
        self.ttl_s = ttl_s
        self._records: dict[str, UnavailableRecord] = {}

    def mark_unavailable(self, gpu: str, status: int, now: float | None = None) -> None:
        code = canonical_gpu(gpu)
        if code not in HARDWARE_GPUS:
            return
        stamp = time.monotonic() if now is None else now
        self._records[code] = UnavailableRecord(code, status, stamp)

    def mark_available(self, gpu: str) -> None:
        self._records.pop(canonical_gpu(gpu), None)

    def active_failures(self, now: float | None = None) -> dict[str, UnavailableRecord]:
        current = time.monotonic() if now is None else now
        expired = [
            gpu
            for gpu, record in self._records.items()
            if current - record.recorded_at > self.ttl_s
        ]
        for gpu in expired:
            del self._records[gpu]
        return dict(self._records)

    def snapshot(self, now: float | None = None) -> dict[str, dict[str, int]]:
        current = time.monotonic() if now is None else now
        return {
            gpu: {
                "status": record.status,
                "age_s": max(0, int(current - record.recorded_at)),
            }
            for gpu, record in self.active_failures(current).items()
        }
