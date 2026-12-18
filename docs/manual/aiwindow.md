# 147.1   Understand overlapping windows

![Figure 470. Explanatory diagram. The network works on prepared data. The review concerns restored labels.](../assets/manual/a-predict.png)

**Sliding window.** When a volume exceeds the planned patch, the predictor covers it with overlapping patches. A short dimension may need padding. A 128-sample patch advancing by about half its width shares roughly 64 positions with its neighbor. Real starts are redistributed to reach the far edge. Smaller steps mean more patch evaluations.

**Gaussian weighting** gives central predictions more influence than edge predictions when combining overlaps. PiriView leaves step and weighting to the stock nnU-Net predictor (standard step fraction 0.5 and Gaussian weighting). These are not sliders. The installed framework version matters.

**Test-time augmentation** can combine predictions for allowed mirror axes after undoing their reflections. More orientations require more computation. The adapter uses the explicit package setting and requires compatible checkpoint axes. Local experiment exports and the external folder conversion disable it. The training recipe does not toggle this option.

[Inspect one component without adopting it](aicomponent.md) · [Know what the worker returns](aiscores.md)
