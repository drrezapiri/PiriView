# 119.4   Verify a slice export and resolve size errors

Select the stack job for axial slices 5–8. Choose a combined export with Results and Per-slice. Filter the slice table to A, Block and Mean. Expect four values, 101.5, 111.5, 121.5 and 131.5. In Results the stack mean is 116.5. Repeat in Excel and CSV ZIP.

## If something is missing

- **Metric not recorded**. A saved export preset can request a metric absent from this run. Remove that choice or calculate the metric in a new job.
- **No Per-slice table**. Verify that native slice results were recorded and selected. An ordinary Whole volume job cannot supply a plane table.
- **Workbook limit**. Configured quantitative exports split long provenance into numbered parts. For a remaining cell or sheet limit, try CSV ZIP. The workbook writer allows 32,767 text characters per cell, 1,048,575 data rows and 16,384 columns per sheet.
- **Cohort result limit**. A quantitative export exceeding 64 MiB of retained results needs smaller calculation groups. Selecting fewer output columns may leave the input size unchanged.

After a cancellation verify the destination before retrying. Keep the saved job and choose a fresh target. Avoid distributing incomplete files.

[Locate measurements and provenance in the ZIP](blocktables.md) · [Trace a cohort score back to a pair](blockmatchout.md)
