# 88.1   Inspect CT units and thresholds

Open **Metrics and CT/PET options… → CT/PET and histograms**. Choose **Show CT range options**. Verify the CT preset, HU minimum and HU maximum. Use explicit CT metrics in Metrics. Confirm the source’s calibration during individual case preparation. Batch does not supply a separate per-case calibration editor here.

![Figure 302. Range settings and PET uptake selection. The controls apply a calculation policy to eligible cases.](../assets/manual/c-302.png)

**Muscle range** is −29 to 150, **VAT range** −150 to −50 and **SAT range** −190 to −30. Both boundaries count. **Custom HU range** supports limits within ±1,000,000. These filters overlap. They do not identify tissue independently.

A simulated CT label or role name cannot establish quantitative HU. The Case_001 CT mean in the two-source replay was −613 **source values**. Its calibrated interpretation would require evidence. For an arithmetic HU example, −150, −50, 0 and 160 give two VAT samples of four, fraction 0.5. With complete coverage at 2 mm³ this is 4 mm³.

[Calibration evidence](calibrated.md) · [PET choices](study8802.md)
