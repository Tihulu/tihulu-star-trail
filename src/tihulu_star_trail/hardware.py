from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

VALID_HARDWARE_MODES = {"auto", "cpu", "gpu", "hybrid"}
HARDWARE_MODE_ALIASES = {
    "gpu+cpu": "hybrid",
    "gpu_cpu": "hybrid",
    "gpu-cpu": "hybrid",
    "mixed": "hybrid",
}
_CUPY_AUTO = object()


@dataclass
class HardwareBackend:
    requested: str
    kind: str = "cpu"
    label: str = "CPU"
    available: bool = True
    failure_logged: bool = False
    provider: str = "cpu"

    @property
    def accelerated(self) -> bool:
        return self.kind in {"cuda", "opencl"} and self.available

    @property
    def hybrid(self) -> bool:
        return self.requested == "hybrid"

    @property
    def explicit_acceleration(self) -> bool:
        return self.requested in {"gpu", "hybrid"}

    def fall_back(
        self,
        error: Exception | str,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        if self.explicit_acceleration:
            if not self.failure_logged and progress is not None:
                progress(
                    f"Hardware acceleration failed ({error}); explicit "
                    f"{_requested_label(self.requested)} mode will not fall back to CPU"
                )
            self.failure_logged = True
            self.available = False
            raise RuntimeError(
                f"{_requested_label(self.requested)} acceleration was explicitly requested, "
                f"but the active {self.label} backend failed: {error}. "
                "Use Auto/CPU or repair the GPU runtime."
            )

        if not self.failure_logged and progress is not None:
            progress(f"Hardware acceleration failed ({error}); continuing on CPU")
        self.failure_logged = True
        self.kind = "cpu"
        self.label = "CPU"
        self.provider = "cpu"
        self.available = True


def normalize_hardware_mode(mode: str) -> str:
    normalized = str(mode).strip().lower()
    normalized = HARDWARE_MODE_ALIASES.get(normalized, normalized)
    return normalized if normalized in VALID_HARDWARE_MODES else "auto"


def _requested_label(requested: str) -> str:
    return "GPU + CPU" if requested == "hybrid" else "GPU"


def _explicit_unavailable_error(requested: str) -> RuntimeError:
    return RuntimeError(
        f"{_requested_label(requested)} acceleration was explicitly requested, but no "
        "usable CUDA or OpenCL backend was found. The standard opencv-python wheels are "
        "CPU-only for CUDA; install the Tihulu NVIDIA runtime (CuPy CUDA 12/13) or use "
        "a CUDA-enabled OpenCV build. Run 'tihulu hardware --mode gpu' to verify the "
        "active engine environment."
    )


def _load_cupy(cupy_module: Any = _CUPY_AUTO) -> Any | None:
    if cupy_module is not _CUPY_AUTO:
        return cupy_module
    try:
        import cupy

        return cupy
    except Exception:
        return None


def _detect_cupy_backend(requested: str, cupy_module: Any = _CUPY_AUTO) -> HardwareBackend | None:
    cupy = _load_cupy(cupy_module)
    if cupy is None:
        return None
    try:
        if int(cupy.cuda.runtime.getDeviceCount()) <= 0:
            return None
        # Touch the active device so a broken/missing NVIDIA driver is rejected
        # during backend selection rather than halfway through a long render.
        cupy.cuda.Device().use()
        return HardwareBackend(
            requested=requested,
            kind="cuda",
            label="NVIDIA CUDA (CuPy)",
            provider="cupy",
        )
    except Exception:
        return None


def detect_hardware_backend(
    mode: str = "auto",
    *,
    cv2_module: Any | None = None,
    cupy_module: Any = _CUPY_AUTO,
) -> HardwareBackend:
    requested = normalize_hardware_mode(mode)
    if requested == "cpu":
        return HardwareBackend(requested="cpu")

    cv2 = cv2_module
    if cv2 is None:
        try:
            import cv2 as imported_cv2

            cv2 = imported_cv2
        except Exception:
            cv2 = None

    if cv2 is not None:
        try:
            cuda = getattr(cv2, "cuda", None)
            if cuda is not None and int(cuda.getCudaEnabledDeviceCount()) > 0:
                return HardwareBackend(
                    requested=requested,
                    kind="cuda",
                    label="NVIDIA CUDA (OpenCV)",
                    provider="opencv-cuda",
                )
        except Exception:
            pass

    cupy_backend = _detect_cupy_backend(requested, cupy_module=cupy_module)
    if cupy_backend is not None:
        return cupy_backend

    if cv2 is not None:
        try:
            ocl = getattr(cv2, "ocl", None)
            if ocl is not None and bool(ocl.haveOpenCL()):
                ocl.setUseOpenCL(True)
                if bool(ocl.useOpenCL()):
                    return HardwareBackend(
                        requested=requested,
                        kind="opencl",
                        label="OpenCL",
                        provider="opencl",
                    )
        except Exception:
            pass

    if requested in {"gpu", "hybrid"}:
        raise _explicit_unavailable_error(requested)
    return HardwareBackend(requested=requested)


def backend_status(backend: HardwareBackend) -> str:
    if backend.accelerated:
        if backend.hybrid:
            return f"Hardware acceleration: {backend.label} + CPU"
        return f"Hardware acceleration: {backend.label}"
    if backend.requested == "gpu" and not backend.available:
        return "GPU acceleration unavailable; using CPU"
    if backend.requested == "hybrid" and not backend.available:
        return "GPU + CPU acceleration unavailable; using CPU"
    return "Hardware acceleration: CPU"


def _cupy_resize(image: Any, size: tuple[int, int]) -> Any:
    import numpy as np

    cupy = _load_cupy()
    if cupy is None:
        raise RuntimeError("CuPy is not importable in the active tihulu environment")

    target_width, target_height = int(size[0]), int(size[1])
    if target_width <= 0 or target_height <= 0:
        raise ValueError("Resize target dimensions must be positive")
    source_height, source_width = image.shape[:2]
    if (source_width, source_height) == (target_width, target_height):
        return image.copy()

    source = cupy.asarray(image)
    work = source.astype(cupy.float32, copy=False)

    x = cupy.linspace(0.0, float(max(source_width - 1, 0)), target_width, dtype=cupy.float32)
    x0 = cupy.floor(x).astype(cupy.int32)
    x1 = cupy.minimum(x0 + 1, max(source_width - 1, 0))
    wx = x - x0.astype(cupy.float32)
    if work.ndim == 3:
        wx = wx.reshape(1, target_width, 1)
    else:
        wx = wx.reshape(1, target_width)
    horizontal = (work[:, x0] * (1.0 - wx)) + (work[:, x1] * wx)

    y = cupy.linspace(0.0, float(max(source_height - 1, 0)), target_height, dtype=cupy.float32)
    y0 = cupy.floor(y).astype(cupy.int32)
    y1 = cupy.minimum(y0 + 1, max(source_height - 1, 0))
    wy = y - y0.astype(cupy.float32)
    if horizontal.ndim == 3:
        wy = wy.reshape(target_height, 1, 1)
    else:
        wy = wy.reshape(target_height, 1)
    resized = (horizontal[y0] * (1.0 - wy)) + (horizontal[y1] * wy)

    dtype = np.dtype(image.dtype)
    if np.issubdtype(dtype, np.integer):
        limits = np.iinfo(dtype)
        resized = cupy.rint(cupy.clip(resized, limits.min, limits.max))
    resized = resized.astype(dtype, copy=False)
    result = cupy.asnumpy(resized)
    cupy.cuda.get_current_stream().synchronize()
    return result


def resize_image(
    image: Any,
    size: tuple[int, int],
    backend: HardwareBackend,
    *,
    progress: Callable[[str], None] | None = None,
) -> Any:
    import cv2

    if not backend.accelerated:
        return cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    try:
        if backend.kind == "cuda" and backend.provider == "opencv-cuda":
            gpu = cv2.cuda_GpuMat()
            gpu.upload(image)
            resized = cv2.cuda.resize(gpu, size, interpolation=cv2.INTER_AREA).download()
            del gpu
            return resized
        if backend.kind == "cuda" and backend.provider == "cupy":
            return _cupy_resize(image, size)
        source = cv2.UMat(image)
        resized = cv2.resize(source, size, interpolation=cv2.INTER_AREA).get()
        del source
        return resized
    except Exception as error:
        backend.fall_back(error, progress)
        return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def maximum_images(
    first: Any,
    second: Any,
    backend: HardwareBackend,
    *,
    progress: Callable[[str], None] | None = None,
) -> Any:
    import cv2
    import numpy as np

    if not backend.accelerated:
        return np.maximum(first, second)
    try:
        if backend.kind == "cuda" and backend.provider == "opencv-cuda":
            left = cv2.cuda_GpuMat()
            right = cv2.cuda_GpuMat()
            left.upload(first)
            right.upload(second)
            result = cv2.cuda.max(left, right).download()
            del left, right
            return result
        if backend.kind == "cuda" and backend.provider == "cupy":
            cupy = _load_cupy()
            if cupy is None:
                raise RuntimeError("CuPy is not importable in the active tihulu environment")
            left = cupy.asarray(first)
            right = cupy.asarray(second)
            result = cupy.asnumpy(cupy.maximum(left, right))
            cupy.cuda.get_current_stream().synchronize()
            return result
        left = cv2.UMat(first)
        right = cv2.UMat(second)
        result = cv2.max(left, right).get()
        del left, right
        return result
    except Exception as error:
        backend.fall_back(error, progress)
        return np.maximum(first, second)
