from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

import tihulu_star_trail.grouping as grouping
from tihulu_star_trail.gpu_matching import cupy_mutual_ratio_matches
from tihulu_star_trail.grouping import ImageSignature, score_signatures
from tihulu_star_trail.hardware import HardwareBackend


def _cpu_mutual_ratio_matches(
    first: np.ndarray,
    second: np.ndarray,
    ratio: float,
) -> list[tuple[int, int, float]]:
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)

    def ratio_matches(query: np.ndarray, train: np.ndarray):
        result = []
        for pair in matcher.knnMatch(query, train, k=2):
            if len(pair) == 2 and pair[0].distance < ratio * pair[1].distance:
                result.append(pair[0])
        return result

    forward = ratio_matches(first, second)
    reverse = ratio_matches(second, first)
    reverse_pairs = {(match.trainIdx, match.queryIdx) for match in reverse}
    return sorted(
        (int(match.queryIdx), int(match.trainIdx), float(match.distance))
        for match in forward
        if (match.queryIdx, match.trainIdx) in reverse_pairs
    )


def test_cupy_hamming_matcher_matches_opencv_reference_with_numpy_backend() -> None:
    rng = np.random.default_rng(2026)
    first = rng.integers(0, 256, (180, 32), dtype=np.uint8)
    second = rng.integers(0, 256, (220, 32), dtype=np.uint8)
    for index in range(24):
        second[index] = first[index]

    expected = _cpu_mutual_ratio_matches(first, second, 0.75)
    actual = sorted(
        cupy_mutual_ratio_matches(
            first,
            second,
            0.75,
            cupy_module=np,
            chunk_size=19,
        )
    )

    assert actual == expected


def test_score_signatures_uses_cupy_matcher_for_explicit_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []

    def fake_gpu_matches(first: np.ndarray, second: np.ndarray, ratio: float):
        calls.append((len(first), len(second)))
        return [(0, 0, 0.0), (1, 1, 0.0), (2, 2, 0.0), (3, 3, 0.0)]

    monkeypatch.setattr(grouping, "cupy_mutual_ratio_matches", fake_gpu_matches)
    points = np.float32([[10, 10], [90, 10], [90, 90], [10, 90]])
    descriptors = np.zeros((4, 32), dtype=np.uint8)
    first = ImageSignature(Path("first.jpg"), points, descriptors, 100, 100)
    second = ImageSignature(Path("second.jpg"), points.copy(), descriptors.copy(), 100, 100)
    backend = HardwareBackend(
        requested="gpu",
        kind="cuda",
        label="NVIDIA CUDA (CuPy)",
        provider="cupy",
    )

    result = score_signatures(first, second, hardware_backend=backend, min_matches=4)

    assert calls == [(4, 4)]
    assert result.good_matches == 4
    assert result.inliers == 4


def test_explicit_gpu_matching_failure_does_not_silently_fall_back(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_gpu_matches(*_args, **_kwargs):
        raise RuntimeError("synthetic CUDA failure")

    monkeypatch.setattr(grouping, "cupy_mutual_ratio_matches", fail_gpu_matches)
    points = np.float32([[10, 10], [90, 10], [90, 90], [10, 90]])
    descriptors = np.zeros((4, 32), dtype=np.uint8)
    signature = ImageSignature(Path("same.jpg"), points, descriptors, 100, 100)
    backend = HardwareBackend(
        requested="gpu",
        kind="cuda",
        label="NVIDIA CUDA (CuPy)",
        provider="cupy",
    )

    with pytest.raises(RuntimeError, match="explicitly requested"):
        score_signatures(signature, signature, hardware_backend=backend, min_matches=4)
