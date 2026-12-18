# 70.1   Track a value from storage to export

Identify the reconstruction and intended quantity before assigning the overlay. Confirm that the iodine map contains scalar values and check how the source encodes its units.

1. Inspect the source series and [DICOM information](headers.md). For a conventional linear rescale, decoded value = stored pixel × Rescale Slope + Rescale Intercept. Check applicable frame metadata. A synthetic stored 250 with slope 0.2 and intercept −10 yields 40. Applying the same transform again would give the wrong value.
2. Inspect a known point in the imported scalar image, Slab Off. Compare the cursor and [ROI samples](sampling.md) to an authorized reference. Verify units separately. Neither modality text nor a colour bar proves concentration.
3. Set a colour span and toggle opacity. A value of 40 can saturate at a display maximum of 30 yet remain 40 for the numerical test. The threshold operates on eligible sampled overlay values.
4. Verify a derived or exported numerical array at corresponding physical locations. Masking can introduce NaN and a different origin. Interpolation can change a sampled value. A PNG records a display, while a label map records class codes.

Keep the accepted import scale with each result. A different acquisition, timing, reconstruction, calibration, vendor or geometry can alter the distribution even when the displayed images match. Do not transfer a threshold on appearance alone.

[Review the map](mapreview.md) · [Factor-of-ten test](tenfold.md)
