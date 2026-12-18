import numpy as np
import pytest

from piriview.core.display import PetColormap, PetDisplay
from piriview.rendering.pet import default_pet_range, pet_colormap_rgb, render_pet_slice


@pytest.mark.parametrize("low,high", [(0, 0), (2, 1), (float("nan"), 1),
                                    (0, float("inf")), (-1e308, 1e308)])
def test_invalid_ranges_are_rejected(low, high):
    with pytest.raises(ValueError):
        PetDisplay(low, high)


def test_colormap_names_are_explicit_and_unknown_names_are_rejected():
    with pytest.raises(ValueError):
        PetDisplay(0, 1, "misspelled-map")


@pytest.mark.parametrize("values,expected", [
    ([0, 1, 2, 3, 4], (0, 3.96)), ([-4, -3, -2, -1, 0], (-3.96, -0.04)),
    ([0, 0], (0, 1)), ([5, 5], (0, 5)), ([-5, -5], (-5, -4)),
    ([float("nan"), float("inf")], (0, 1)),
])
def test_auto_range_handles_sign_constant_and_nonfinite_values(values, expected):
    assert default_pet_range(np.array(values)) == pytest.approx(expected)


def test_color_endpoints_channel_order_and_inverse_gray_are_known():
    gray = np.array([[0, 85, 170, 255]], dtype=np.uint8)
    np.testing.assert_array_equal(pet_colormap_rgb(gray, PetColormap.HOT),
                                  [[[0, 0, 0], [255, 0, 0], [255, 255, 0], [255, 255, 255]]])
    for colormap in (PetColormap.GRAYSCALE, PetColormap.INVERSE_GRAY):
        expected = gray if colormap == PetColormap.GRAYSCALE else 255 - gray
        result = pet_colormap_rgb(gray, colormap)
        assert result.dtype == np.uint8 and result.flags.c_contiguous
        for channel in range(3):
            np.testing.assert_array_equal(result[..., channel], expected)
    np.testing.assert_array_equal(pet_colormap_rgb(gray[:, [0, 3]], PetColormap.RAINBOW),
                                  [[[0, 0, 127], [127, 0, 0]]])


@pytest.mark.parametrize("invert", [False, True])
def test_range_clipping_nonfinite_pixels_and_subunit_precision_do_not_mutate_source(invert):
    values = np.array([[-1, 0, .0025, .005, .01, np.nan, np.inf, -np.inf]], dtype=np.float32)
    before = values.copy()
    image = render_pet_slice(values[:, ::-1], PetDisplay(0, .005, PetColormap.GRAYSCALE), invert=invert)
    expected = np.array([[0, 0, 127, 254, 255, 0, 255, 0]], dtype=np.uint8)[:, ::-1]
    # Float32's representation of .005 lies just below the double-precision bound.
    np.testing.assert_array_equal(image[..., 0], 255 - expected if invert else expected)
    np.testing.assert_array_equal(values, before)
    assert image.shape == (1, 8, 3) and image.flags.c_contiguous


def test_rgb_output_owns_its_memory_and_rejects_nonimage_arrays():
    values = np.arange(6).reshape(2, 3)
    image = render_pet_slice(values, PetDisplay(0, 5))
    image[:] = 0
    np.testing.assert_array_equal(values, np.arange(6).reshape(2, 3))
    with pytest.raises(ValueError):
        render_pet_slice(np.zeros((2, 3, 4)), PetDisplay(0, 1))
