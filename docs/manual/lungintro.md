# 55.1   What does the percentage measure?

Start with a physical location. An anatomical CT describes the structure at that location. A second image, such as a dual-energy CT iodine map, estimates a different quantity there. A **fusion** displays both. It keeps the background CT and the numerical overlay available separately.

Iodine distribution at acquisition reflects a particular time and reconstruction. Physiological perfusion concerns blood delivery to tissue over time. One map alone does not measure that process directly. Even identical colours on two maps can represent different values.

## Follow the decisions in order

1. **Where?** A segmentation identifies anatomical regions. Select one or more labels to form a lung mask. Allow only positions where both numerical layers can supply valid samples.
2. **Which class?** Compare each eligible overlay value with a chosen cutoff. A low or equal value receives **Perfusion defect**. A higher value receives **Normal perfusion**.
3. **How much?** Add the volumes of those two classes to obtain total classified volume. Divide defect volume by this sum and multiply by 100. In the first example, 7.130 mL out of 160.144 mL gives 4.4522%.
4. **Which result?** Postprocessing changes the shape or membership of the regions. Keep its result separate from the direct threshold result.

> The two class names describe an image analysis rule. Neither establishes a clinical finding. All values and cutoffs in these exercises are synthetic. They imply no diagnostic threshold or material unit.

[Choose files](lungfiles.md) · [Check the denominator](lungquick.md) · [Interpret scaling](lungscale.md)
