# 25.7   Check calibration and CT ranges

Use the source calibration button or **Details / Debug… → Series calibration…**. Check **Original pixel values**, evidence and the intended series. A verified declaration requires supporting acquisition records. **Unknown / clear declaration** removes a declaration. Do not assign units to the generic Field data to unlock a metric.

## Verified CT HU

Choose CT range metrics for an eligible CT source. Check **CT preset** and both inclusive bounds. Muscle range uses −29 to 150 HU, VAT range −150 to −50 and SAT range −190 to −30. **Custom HU range** lets you set limits. These numerical filters overlap and cannot identify anatomical compartments.

For a separate arithmetic example take four finite values −150, −50, 0 and 160 HU. Use VAT. **CT range samples** = 2 and **CT range fraction** = 2 / 4 = 0.5. With 1 mm² pixels, **CT range area** = 2 mm². In a volume with 2 mm³ voxels, **CT range volume** = 4 mm³. Physical results need complete finite coverage. Fraction uses the finite count.

## PET activity to SUVbw

For verified static Bq/mL data already corrected for attenuation and decay, enter patient weight W in kg, net administered dose D in MBq, radionuclide half-life H in seconds and pixel decay reference. **ADMIN** uses elapsed time t = 0. **START** uses injection-to-pixel-reference seconds. Check tracer, verification and evidence note.

SUVbw = activity × (1,000 W) × 2^(t / H) / (1,000,000 D). At ADMIN, 10,000 Bq/mL, 70 kg and 350 MBq give 2. **Verified source SUVbw** uses factor 1. Missing inputs, unknown counts and dynamic frames require review. Original pixels remain unchanged.

[PET metrics](uptake.md) · [Stored image values](singlemap.md)
