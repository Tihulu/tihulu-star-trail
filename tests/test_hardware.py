from types import SimpleNamespace

import pytest

from tihulu_star_trail.hardware import (
    HardwareBackend,
    backend_status,
    detect_hardware_backend,
    normalize_hardware_mode,
)


class FakeCuda:
    def __init__(self, devices: int) -> None:
        self.devices = devices

    def getCudaEnabledDeviceCount(self) -> int:
        return self.devices


class FakeOcl:
    def __init__(self, available: bool) -> None:
        self.available = available
        self.enabled = False

    def haveOpenCL(self) -> bool:
        return self.available

    def setUseOpenCL(self, enabled: bool) -> None:
        self.enabled = enabled

    def useOpenCL(self) -> bool:
        return self.enabled and self.available


class FakeCupyDevice:
    def use(self) -> None:
        return None


class FakeCupyRuntime:
    def __init__(self, devices: int) -> None:
        self.devices = devices

    def getDeviceCount(self) -> int:
        return self.devices


class FakeCupy:
    def __init__(self, devices: int) -> None:
        self.cuda = SimpleNamespace(
            runtime=FakeCupyRuntime(devices),
            Device=FakeCupyDevice,
        )


def test_hardware_modes_and_cpu_selection() -> None:
    assert normalize_hardware_mode("AUTO") == "auto"
    assert normalize_hardware_mode("gpu+cpu") == "hybrid"
    assert normalize_hardware_mode("mixed") == "hybrid"
    assert normalize_hardware_mode("unknown") == "auto"
    backend = detect_hardware_backend("cpu", cv2_module=object(), cupy_module=None)
    assert backend.kind == "cpu"
    assert backend_status(backend) == "Hardware acceleration: CPU"


def test_auto_prefers_opencv_cuda_then_cupy_then_opencl() -> None:
    cuda_backend = detect_hardware_backend(
        "auto",
        cv2_module=SimpleNamespace(cuda=FakeCuda(1), ocl=FakeOcl(True)),
        cupy_module=FakeCupy(1),
    )
    cupy_backend = detect_hardware_backend(
        "auto",
        cv2_module=SimpleNamespace(cuda=FakeCuda(0), ocl=FakeOcl(True)),
        cupy_module=FakeCupy(1),
    )
    opencl_backend = detect_hardware_backend(
        "auto",
        cv2_module=SimpleNamespace(cuda=FakeCuda(0), ocl=FakeOcl(True)),
        cupy_module=None,
    )

    assert cuda_backend.kind == "cuda"
    assert cuda_backend.provider == "opencv-cuda"
    assert cuda_backend.label == "NVIDIA CUDA (OpenCV)"
    assert cupy_backend.kind == "cuda"
    assert cupy_backend.provider == "cupy"
    assert cupy_backend.label == "NVIDIA CUDA (CuPy)"
    assert opencl_backend.kind == "opencl"
    assert opencl_backend.provider == "opencl"


def test_auto_still_falls_back_to_cpu_without_acceleration() -> None:
    backend = detect_hardware_backend(
        "auto",
        cv2_module=SimpleNamespace(cuda=FakeCuda(0), ocl=FakeOcl(False)),
        cupy_module=None,
    )
    assert backend.kind == "cpu"
    assert backend.available
    assert backend_status(backend) == "Hardware acceleration: CPU"


def test_hybrid_reports_gpu_plus_cpu_when_acceleration_exists() -> None:
    backend = detect_hardware_backend(
        "hybrid",
        cv2_module=SimpleNamespace(cuda=FakeCuda(0), ocl=FakeOcl(False)),
        cupy_module=FakeCupy(1),
    )
    assert backend.hybrid
    assert backend.kind == "cuda"
    assert backend.provider == "cupy"
    assert backend_status(backend) == "Hardware acceleration: NVIDIA CUDA (CuPy) + CPU"


def test_explicit_gpu_modes_fail_when_no_accelerator_exists() -> None:
    unavailable = SimpleNamespace(cuda=FakeCuda(0), ocl=FakeOcl(False))

    with pytest.raises(RuntimeError, match="GPU acceleration was explicitly requested"):
        detect_hardware_backend("gpu", cv2_module=unavailable, cupy_module=None)

    with pytest.raises(RuntimeError, match=r"GPU \+ CPU acceleration was explicitly requested"):
        detect_hardware_backend("hybrid", cv2_module=unavailable, cupy_module=None)


def test_explicit_gpu_runtime_failure_does_not_silently_use_cpu() -> None:
    messages: list[str] = []
    active = HardwareBackend(
        requested="gpu",
        kind="cuda",
        label="NVIDIA CUDA (CuPy)",
        provider="cupy",
    )

    with pytest.raises(RuntimeError, match="active NVIDIA CUDA \(CuPy\) backend failed"):
        active.fall_back(RuntimeError("driver stopped"), messages.append)

    assert not active.available
    assert active.kind == "cuda"
    assert len(messages) == 1


def test_auto_runtime_failure_can_still_fall_back_to_cpu() -> None:
    messages: list[str] = []
    active = HardwareBackend(
        requested="auto",
        kind="cuda",
        label="NVIDIA CUDA (CuPy)",
        provider="cupy",
    )
    active.fall_back(RuntimeError("driver stopped"), messages.append)
    active.fall_back(RuntimeError("again"), messages.append)
    assert active.kind == "cpu"
    assert active.provider == "cpu"
    assert active.available
    assert len(messages) == 1
