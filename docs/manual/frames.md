# 43.1   Build a moving frame

Imagine walking from P1 along a vessel. Your forward direction is the **tangent** T. Hold a card across the tube. Its two axes, N and B, are perpendicular to T and to each other. The card cuts a cross-section at your current distance s along the path.

![Figure 171. The cyan line on the cross-section identifies the CPR direction. The gold marker on the longitudinal view places the section at the waist.](../assets/manual/v-frame.png)

At the start PiriView projects the positive L axis into the card. If parallel to the tangent, it chooses a less aligned patient axis. Normalizing the result gives N. The cross product T × N gives B. A point on the card is centre(s) + uN + vB for distances u, v in mm.

Moving through each bend rotates the frame with the path. This parallel transport limits unintended twist. Ordinary polylines use segment directions and bisectors at corners. Paths with dense captured support can interpolate vertex frames. An exact reversal has no unique physical roll. Inspect and correct a reversal before interpreting the result.

At 0° the straightened sheet follows N. At 90° it follows B. Intermediate angles use N cos θ + B sin θ. The orthogonal card itself stays across the vessel.

[Sampling](samplesv.md) · [Change the angle](anglepath.md)
