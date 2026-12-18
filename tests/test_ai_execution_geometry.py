"""Independent physical-coordinate tests; no ML dependency or model execution."""
import numpy as np
import pytest

from piriview.ai.execution.geometry import (
    SpatialData, content_digest, geometry_digest, select_label_slice, validated_affine,
    nifti_transport, validate_nifti_labels,
)


def image():
    # Permuted/reflected axes, anisotropic spacing and translated LPS origin.
    affine = np.array([[0., -2., 0., 41.], [3., 0., 0., -17.], [0., 0., -5., 90.], [0., 0., 0., 1.]])
    return SpatialData.original(np.arange(6 * 4 * 3, dtype=np.float32).reshape(6, 4, 3), affine)


def test_slice_preserves_exact_lps_and_original_values():
    source = image()
    values = np.zeros(source.values.shape, dtype=np.uint16)
    values[3:5] = 4
    labels = source.with_labels(values, (0, 4))
    selected = select_label_slice(source, labels, ((0, "background"), (4, "L4")),
                                  "L4", "extent_midpoint_nearest_even")
    assert selected.slice_index == 4  # ties-to-even: 3.5 -> 4
    assert selected.coverage == "single_slice" and selected.values.shape == (1, 4, 3)
    np.testing.assert_array_equal(selected.values[0], source.values[4])
    np.testing.assert_array_equal(selected.affine @ [2, 1, 0, 1], source.affine @ [2, 1, 4, 1])
    assert selected.spacing_zyx == (5, 2, 3)
    assert not selected.values.flags.writeable and not selected.affine.flags.writeable
    assert selected.source_shape == source.values.shape


@pytest.mark.parametrize("rule,k", [("voxel_centroid_nearest_even", 1), ("extent_midpoint_nearest_even", 2)])
def test_centroid_and_extent_are_distinct_specified_rules(rule, k):
    source = image()
    values = np.zeros(source.values.shape, dtype=np.uint16)
    values[1] = 3
    values[4, 0, 0] = 3
    labels = source.with_labels(values, (0, 3))
    selected = select_label_slice(source, labels, ((3, "L3"),), "L3", rule)
    assert selected.slice_index == k  # weighted mean 16/13; extent 2.5 -> 2


@pytest.mark.parametrize("problem", ["missing", "ambiguous", "empty", "rule", "override", "grid", "fractional"])
def test_selection_never_falls_back_or_guesses(problem):
    source = image()
    values = np.ones(source.values.shape, dtype=np.uint16)
    if problem == "empty":
        values[:] = 0
    names = ((1, "L4"), (2, "L4")) if problem == "ambiguous" else ((1, "L4"),)
    labels = source.with_labels(values, (0, 1, 2))
    if problem == "grid":
        changed = source.affine.copy()
        changed[0, 3] += 1
        labels = SpatialData.original(values, changed)
    with pytest.raises(ValueError):
        select_label_slice(source, labels, names, "L3" if problem == "missing" else "L4",
                           "guess" if problem == "rule" else "voxel_centroid_nearest_even",
                           6 if problem == "override" else 1.5 if problem == "fractional" else None)


def test_manual_override_is_explicit_and_bounded():
    source = image()
    labels = source.with_labels(np.ones(source.values.shape, dtype=np.uint16), (0, 1))
    result = select_label_slice(source, labels, ((1, "target"),), "target", "extent_midpoint_nearest_even", 0)
    assert result.slice_index == 0


@pytest.mark.parametrize("problem", ["nan", "shear", "singular", "bottom", "shape"])
def test_bad_geometry_rejected(problem):
    affine = np.eye(4)
    if problem == "nan":
        affine[0, 3] = np.nan
    elif problem == "shear":
        affine[0, 1] = .2
    elif problem == "singular":
        affine[2, 2] = 0
    elif problem == "bottom":
        affine[3, 0] = 1
    else:
        affine = affine[:3]
    with pytest.raises(ValueError):
        validated_affine(affine)


@pytest.mark.parametrize("problem", ["fractional", "unknown", "nan", "shape", "empty"])
def test_invalid_predictions_are_not_adoptable(problem):
    source = image()
    values = np.ones(source.values.shape)
    if problem == "fractional":
        values[0, 0, 0] = .25
    elif problem == "unknown":
        values[0, 0, 0] = 42
    elif problem == "nan":
        values[0, 0, 0] = np.nan
    elif problem == "shape":
        values = values[:1]
    else:
        values[:] = 0
    with pytest.raises(ValueError):
        source.with_labels(values, (0, 1), require_foreground=True)


def test_empty_is_task_specific_and_hashes_include_geometry_shape_and_type():
    source = image()
    labels = source.with_labels(np.zeros(source.values.shape), (0, 1), require_foreground=False)
    assert not labels.values.any()
    assert content_digest(labels.values) != content_digest(labels.values.astype(np.uint8))
    assert content_digest(labels.values) != content_digest(labels.values.reshape(4, 6, 3))
    affine = source.affine.copy()
    affine[0, 3] += 1
    assert geometry_digest(source.values.shape, affine) != geometry_digest(source.values.shape, source.affine)


def test_cannot_pad_one_slice_or_lie_about_coverage():
    source = image()
    with pytest.raises(ValueError, match="coverage"):
        SpatialData(source.values, source.affine, source.source_shape, source.source_affine, 0)
    with pytest.raises(ValueError, match="coverage"):
        SpatialData(source.values[:1], source.affine, source.source_shape, source.source_affine)


def test_nifti_xyz_ras_roundtrip_independently_checks_coordinates():
    source = image()
    xyz, ras = nifti_transport(source)
    assert xyz.shape == (3, 4, 6)
    assert xyz[2, 1, 4] == source.values[4, 1, 2]
    np.testing.assert_array_equal(ras @ [2, 1, 4, 1], [-39., 11., 70., 1.])
    labels = (xyz > 30).astype(np.uint16)
    result = validate_nifti_labels(source, labels, ras, (0, 1))
    np.testing.assert_array_equal(result.values, source.values > 30)
    np.testing.assert_array_equal(result.affine, source.affine)
    with pytest.raises(ValueError, match="units"):
        validate_nifti_labels(source, labels, ras, (0, 1), units="unknown")
    moved = ras.copy()
    moved[0, 3] += .1
    with pytest.raises(ValueError, match="affine"):
        validate_nifti_labels(source, labels, moved, (0, 1))
