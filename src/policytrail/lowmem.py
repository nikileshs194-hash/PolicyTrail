"""Optional low-memory mode for small hosts (Render free tier, ~512 MB).

POLICYTRAIL_LAZY_MODELS=1 loads each ONNX model only when needed and frees it afterwards, so the
embedding model and the re-ranker are never in memory at the same time.
"""
from __future__ import annotations

import gc
import os


def lazy_models() -> bool:
    return os.environ.get("POLICYTRAIL_LAZY_MODELS", "1" if "PORT" in os.environ else "") == "1"


def give_memory_back() -> None:
    gc.collect()
    try:  # glibc: return freed heap pages to the OS (no-op on Windows / macOS)
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # not glibc: nothing to trim
        return
