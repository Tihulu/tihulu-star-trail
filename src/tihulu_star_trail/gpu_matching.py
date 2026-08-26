from __future__ import annotations

from typing import Any

import numpy as np

DescriptorMatch = tuple[int, int, float]


def cupy_mutual_ratio_matches(
    first_descriptors: np.ndarray,
    second_descriptors: np.ndarray,
    ratio: float,
    *,
    cupy_module: Any | None = None,
    chunk_size: int = 128,
) -> list[DescriptorMatch]:
    """Run ORB Hamming nearest-neighbour matching on CUDA through CuPy.

    The descriptor arrays stay byte-packed. Hamming distances are evaluated in
    bounded row chunks so the temporary XOR tensor cannot grow to
    n_query*n_train*descriptor_bytes for the whole comparison. The compact
    uint16 distance matrix is retained long enough to evaluate the forward and
    reverse Lowe ratio tests without recomputing the pairwise distances.

    ``cupy_module`` is injectable so the algorithm can be regression-tested
    with NumPy on CI runners that do not have an NVIDIA GPU.
    """

    if cupy_module is None:
        try:
            import cupy as cupy_module
        except Exception as error:  # pragma: no cover - exercised on GPU hosts
            raise RuntimeError("CuPy is not importable in the active tihulu environment") from error

    cp = cupy_module
    first = cp.asarray(first_descriptors, dtype=cp.uint8)
    second = cp.asarray(second_descriptors, dtype=cp.uint8)
    if first.ndim != 2 or second.ndim != 2:
        raise ValueError("ORB descriptors must be two-dimensional")
    if first.shape[1] != second.shape[1]:
        raise ValueError("ORB descriptor widths do not match")
    if first.shape[0] < 2 or second.shape[0] < 2:
        return []

    rows = int(first.shape[0])
    columns = int(second.shape[0])
    chunk_size = max(1, int(chunk_size))

    # 0..255 byte popcount lookup table. Keeping descriptors byte-packed avoids
    # the 8x memory blow-up of unpackbits on the complete descriptor set.
    host_values = np.arange(256, dtype=np.uint8)[:, None]
    host_popcount = np.unpackbits(host_values, axis=1).sum(axis=1).astype(np.uint8)
    popcount = cp.asarray(host_popcount)
    distances = cp.empty((rows, columns), dtype=cp.uint16)

    for start in range(0, rows, chunk_size):
        stop = min(start + chunk_size, rows)
        xor = cp.bitwise_xor(first[start:stop, None, :], second[None, :, :])
        distances[start:stop] = popcount[xor].sum(axis=2, dtype=cp.uint16)
        del xor

    forward_indices, forward_values = _nearest_two(distances, cp)
    reverse_indices, reverse_values = _nearest_two(distances.T, cp)

    forward_ok = forward_values[:, 0].astype(cp.float32) < (
        float(ratio) * forward_values[:, 1].astype(cp.float32)
    )
    reverse_ok = reverse_values[:, 0].astype(cp.float32) < (
        float(ratio) * reverse_values[:, 1].astype(cp.float32)
    )

    query_indices = cp.arange(rows)
    train_indices = forward_indices[:, 0]
    mutual = (
        forward_ok
        & reverse_ok[train_indices]
        & (reverse_indices[train_indices, 0] == query_indices)
    )

    accepted_query = _as_numpy(cp, query_indices[mutual]).astype(np.int32, copy=False)
    accepted_train = _as_numpy(cp, train_indices[mutual]).astype(np.int32, copy=False)
    accepted_distance = _as_numpy(cp, forward_values[:, 0][mutual]).astype(
        np.float32, copy=False
    )

    return [
        (int(query_idx), int(train_idx), float(distance))
        for query_idx, train_idx, distance in zip(
            accepted_query,
            accepted_train,
            accepted_distance,
            strict=True,
        )
    ]


def _nearest_two(distances: Any, cp: Any) -> tuple[Any, Any]:
    indices = cp.argpartition(distances, kth=1, axis=1)[:, :2]
    values = cp.take_along_axis(distances, indices, axis=1)
    order = cp.argsort(values, axis=1)
    indices = cp.take_along_axis(indices, order, axis=1)
    values = cp.take_along_axis(values, order, axis=1)
    return indices, values


def _as_numpy(cp: Any, value: Any) -> np.ndarray:
    converter = getattr(cp, "asnumpy", None)
    if converter is not None:
        return np.asarray(converter(value))
    return np.asarray(value)
