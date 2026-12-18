# 61.3   Determine which centres count

Separate four objects. Sides is the original anatomy. The selected codes form a union. The derived images contain that region on each source grid. The **valid domain** is the subset of reference centres that can be classified.

1. The mask is categorical. Membership on each numerical grid follows corresponding locations and nearest label sampling. Each layer retains its own spacing and direction. An independent copy carries the chosen codes.
2. With cropping enabled each grid uses a tight rectangular index box around the selection. Its first retained centre becomes the new origin. This changes indices and can reduce memory and export size. It does not align two different grids or fill the corners of the box.
3. Outside the mask, excluded samples are NaN. A measured zero inside the mask is valid. The analysis tests selected anatomy and finite background, then maps the centre into the masked overlay using the reviewed geometry.
4. Trilinear sampling combines up to eight neighbours. A nonfinite neighbour with positive weight invalidates the sample. A zero-weight neighbour is irrelevant. Exact centres therefore need no adjacent finite measurement. The centre bounds allow a numerical tolerance of 0.0000001 index units.
5. Outside coverage, NaN and infinity contribute to neither class. The numerical defect test uses the sampled value, never the displayed colour or a count of illuminated pixels.

A rectangular full-size image can contain many excluded positions. Use the actual classified counts. Correcting Sides later does not rebuild a derived series. Repeat masking from the originals and verify its copied labels.

[Coverage experiment](coverage.md) · [Mask validity](validity.md) · [Class counts](lungquick.md)
