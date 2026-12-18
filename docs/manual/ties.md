# 62.3   Trace a single comparison

At each eligible reference centre compare the finite sampled overlay value x against the accepted cutoff t. The low class includes equality. The split uses the numerical sample, with no rounding to the displayed decimal precision first.

| Sample at t = 20 | Result | Reason |
|---|---|---|
| −5 or 0 | Perfusion defect | Both are valid and low. |
| 19.5 | Perfusion defect | x < t |
| 20 | Perfusion defect | x = t |
| 20.5 | Normal perfusion | x > t |
| NaN or infinity | Background code 0 | No finite observation. |
| Missing support or excluded anatomy | Background code 0 | Outside the domain. |

Signal has 15 eligible samples at −5 and another 15 at zero. A map containing negative values can have a negative minimum. Do not silently clamp them to the display minimum. A real intensity zero and an excluded label code zero mean different things.

There are 504 centres at exactly 20. Changing the comparison to a strict inequality would remove all 504 and give 3,061 instead of 3,565. The application and independently generated label map agree at all centres.

Noninteger coordinates can create interpolated values absent from the source array. Float32 sample precision, geometry and the cutoff entered all matter at a boundary. Record the numeric value and the rule. A number rounded for the screen is insufficient for a near-tie audit.

[Check seven cutoffs](sweep.md) · [Sampling](lungdomain.md)
