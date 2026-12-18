"""Headless ordered patch transforms. No persistent images, masks or UI state.

Channels-first aligned 2D/3D arrays; linear image and nearest label interpolation.
The registry is controlled, with an explicit executor for every supported operation.
"""

import math
import numpy as np

from .augmentation import OPERATIONS, AugmentationConfiguration


def _geometry(image, segmentation, matrix):
    from scipy.ndimage import affine_transform

    shape = image.shape[1:]
    center = (np.asarray(shape) - 1) / 2
    offset = center - matrix @ center
    images = np.stack(
        [
            affine_transform(
                c,
                matrix,
                offset,
                output_shape=shape,
                order=1,
                mode="constant",
                cval=0,
                prefilter=False,
            )
            for c in image
        ]
    )
    labels = np.stack(
        [
            affine_transform(
                c,
                matrix,
                offset,
                output_shape=shape,
                order=0,
                mode="constant",
                cval=-1,
                prefilter=False,
            )
            for c in segmentation
        ]
    )
    return images, labels


def _rotation(image, segmentation, bounds, rng):
    ndim = image.ndim - 1
    matrix = np.eye(ndim)
    for a, b in [(0, 1)] if ndim == 2 else [(0, 1), (0, 2), (1, 2)]:
        angle = math.radians(rng.uniform(*bounds))
        rotation = np.eye(ndim)
        rotation[a, a] = rotation[b, b] = math.cos(angle)
        rotation[a, b], rotation[b, a] = -math.sin(angle), math.sin(angle)
        matrix = rotation @ matrix
    return _geometry(image, segmentation, matrix)


def _scaling(image, segmentation, bounds, rng):
    return _geometry(image, segmentation, np.eye(image.ndim - 1) / rng.uniform(*bounds))


def _noise(image, segmentation, bounds, rng):
    sigma = rng.uniform(*bounds)
    return image + rng.normal(0, sigma, image.shape).astype(image.dtype), segmentation


def _blur(image, segmentation, bounds, rng):
    from scipy.ndimage import gaussian_filter

    return np.stack(
        [gaussian_filter(c, rng.uniform(*bounds), mode="nearest") for c in image]
    ), segmentation


def _brightness(image, segmentation, bounds, rng):
    return np.stack([c * rng.uniform(*bounds) for c in image]), segmentation


def _contrast(image, segmentation, bounds, rng):
    output = []
    for c in image:
        mean = c.mean()
        result = (c - mean) * rng.uniform(*bounds) + mean
        output.append(np.clip(result, c.min(), c.max()))
    return np.stack(output), segmentation


def _gamma(image, segmentation, bounds, rng):
    output = []
    for c in image:
        lo, hi = c.min(), c.max()
        span = hi - lo
        result = (
            c.copy()
            if span == 0
            else ((c - lo) / span) ** rng.uniform(*bounds) * span + lo
        )
        # Retain statistics explicitly, as documented for this operation.
        if result.std() > 0:
            result = (result - result.mean()) / result.std() * c.std() + c.mean()
        output.append(result)
    return np.stack(output), segmentation


def _low_resolution(image, segmentation, bounds, rng):
    from scipy.ndimage import zoom

    output = []
    for c in image:
        factor = rng.uniform(*bounds)
        reduced_shape = np.maximum(1, np.rint(np.asarray(c.shape) * factor)).astype(int)
        reduced = zoom(
            c,
            reduced_shape / np.asarray(c.shape),
            order=0,
            mode="nearest",
            prefilter=False,
        )
        restored = zoom(
            reduced,
            np.asarray(c.shape) / reduced_shape,
            order=1,
            mode="nearest",
            prefilter=False,
        )
        output.append(restored)
    return np.stack(output), segmentation


EXECUTORS = dict(
    rotation=_rotation,
    scaling=_scaling,
    gaussian_noise=_noise,
    gaussian_blur=_blur,
    brightness=_brightness,
    contrast=_contrast,
    gamma=_gamma,
    low_resolution=_low_resolution,
)


def apply_recipe(configuration, image, segmentation, rng):
    """Return private arrays; target labels are never intensity-transformed."""
    if (
        not isinstance(configuration, AugmentationConfiguration)
        or configuration.mode == "engine_default"
    ):
        raise ValueError("Native engine augmentation is executed by its provider")
    image = np.asarray(image)
    segmentation = np.asarray(segmentation)
    if (
        image.ndim not in (3, 4)
        or segmentation.ndim != image.ndim
        or image.shape[1:] != segmentation.shape[1:]
        or not np.issubdtype(image.dtype, np.floating)
        or not np.issubdtype(segmentation.dtype, np.signedinteger)
    ):
        raise ValueError(
            "augmentation requires aligned channels-first 2D/3D continuous Images and signed integer Segmentation labels"
        )
    images, labels = image.copy(), segmentation.copy()
    if configuration.mode == "custom":
        for operation in configuration.operations:
            OPERATIONS.get(operation.operation_id)
            execute = EXECUTORS.get(operation.operation_id)
            if execute is None:
                raise ValueError(
                    f"Unsupported backend operation: {operation.operation_id}"
                )
            if operation.enabled and rng.uniform() < operation.probability:
                bounds = next(iter(operation.parameters.values()))
                images, labels = execute(images, labels, bounds, rng)
    return images.astype(image.dtype, copy=False), labels.astype(
        segmentation.dtype, copy=False
    )


class SeededTransform:
    """Picklable worker transform; seeds follow nnU-Net worker seeds, never PIDs."""

    def __init__(self, transform):
        self.transform = transform
        self.initialized = False

    def __call__(self, **data):
        if not self.initialized:
            import torch

            torch.manual_seed(int(np.random.randint(0, 2**32, dtype=np.uint32)))
            self.initialized = True
        return self.transform(**data)


class RecipeTransform:
    """Applied before mandatory nnU-Net target formatting/deep supervision."""

    def __init__(self, configuration, patch_size):
        self.configuration = configuration.to_dict()
        self.patch_size = tuple(int(v) for v in patch_size)

    def __call__(self, **data):
        import torch

        if any(
            data.get(k) is not None for k in ("regression_target", "keypoints", "bbox")
        ):
            raise ValueError(
                "augmentation does not support regression, keypoint or bounding-box targets"
            )
        image, seg = data["image"], data["segmentation"]
        if image.device.type != "cpu" or seg.device.type != "cpu":
            raise ValueError(
                "augmentation patch transforms require CPU training-loader tensors"
            )
        # nnU-Net tensors may use floats for discrete segmentation transport.
        labels = seg.numpy()
        if not np.isfinite(labels).all() or not np.equal(labels, np.rint(labels)).all():
            raise ValueError("Training labels must be discrete finite IDs")
        images, labels = apply_recipe(
            AugmentationConfiguration.from_dict(self.configuration),
            image.numpy(),
            labels.astype(np.int64),
            np.random,
        )
        if len(self.patch_size) != image.ndim - 1 or any(
            want > have for want, have in zip(self.patch_size, images.shape[1:])
        ):
            raise ValueError("Training patch cannot satisfy the required model shape")
        slices = (
            slice(None),
            *[
                slice((have - want) // 2, (have - want) // 2 + want)
                for have, want in zip(images.shape[1:], self.patch_size)
            ],
        )
        data["image"] = torch.from_numpy(np.ascontiguousarray(images[slices])).to(
            dtype=image.dtype
        )
        data["segmentation"] = torch.from_numpy(
            np.ascontiguousarray(labels[slices])
        ).to(dtype=seg.dtype)
        return data
