# 78.5   Recognize a paired training export

When you have a PiriView training pair, keep the exported manifest, label description, segmentation and image together. This route is distinct from selecting a mask independently.

1. In a one-channel project choose **Add files…** and the paired manifest filter. Select the original file ending in _manifest.json. A folder scan also looks for that suffix.

2. Validation checks the PiriView training pair format, schema, file identities and geometry. If accepted, inspect **Case name** and **Patient / group ID**. Both start from the pair’s case identifier. Change the latter when two visits belong to one subject.

3. Choose **Continue** to register the reviewed pair. Inspect the saved case before calculating.

Recognized pairs are processed before remaining ordinary files. Claimed image, mask and label files are excluded from the ordinary list. Two manifests claiming the same source cannot be treated as independent pairs in one scan. Do not select a label dictionary as the manifest.

**If validation fails**, return to the original export. Never edit checksums to force acceptance. For ordinary exported NIfTI files, select the image and maps explicitly using the [round trip](study9803.md).

[File organization](study7703.md) · [AI preparation](study9901.md)
