# 42.2   Understand which points can move

**Original polyline** joins the controls in order with straight segments. **Smooth Path** uses a centripetal Catmull–Rom curve through each control. It rounds the joins without averaging away noise in the controls themselves.

## How the curve is sampled

The knot interval is the square root of the physical distance between adjacent controls. Neighbouring chords guide the departure and arrival directions of each cubic segment. Reflected end points supply the missing neighbours. Two controls alone stay straight.

Each interval uses 16 represented chords. Nine controls therefore give 129 samples including both endpoints. These samples need not be equally spaced in millimetres. CPR subsequently samples by physical distance. Turns of about 120° or more, spacing ratios over 100, backtracking or a sideways excursion over 15% of chord length can trigger a local straight fallback.

## What changes during editing

Ctrl+drag an unambiguous smooth span to refine it. Local support can add handles near the drag and its boundaries. Target spacing is 5 mm on bends and 10 mm on nearly straight sections. The local test examines deviations up to 10 mm on either side. Newly visible handles can therefore appear after an edit.

Tracked paths can store a dense reference curve independently of the handles. Choosing Smooth Path again replaces that support with interpolation through the present controls. Older Chaikin paths can also be converted. Save a copy first. **Original polyline** drops local support.

[Flexible edits](influence.md) · [Reconstruction changes](bendcheck.md)
