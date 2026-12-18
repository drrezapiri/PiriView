# 125.1   From an image to a proposed mask

**Begin with a question.** Can a computer outline a structure on a new image after seeing examples traced by a reader? Artificial intelligence is a broad term for systems that perform tasks such as recognition. In machine learning, examples influence the rules used to make predictions.

In supervised segmentation each training example supplies an image and a target map. At a voxel the reader might assign 0 for background, 1 for Core or 2 for Branch. A neural network combines many adjustable numerical weights. Deep learning uses successive layers to combine local patterns into more complex spatial information.

![Figure 418. Explanatory diagram. A request passes from the desktop to an engine. The researcher decides what to retain.](../assets/manual/a-architecture.png)

**PiriView includes no pretrained AI models.** You can inspect a Dataset and design an experiment before installing an engine. For new predictions you need a compatible trained model from your research group or a trusted source, and a working runtime.

[Follow one case through a study](ailearn.md)
