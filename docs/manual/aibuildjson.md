# 145.2   Review declarations before packaging

Open **AI/Design/trachea.package-draft.json** in a text viewer. Compare its component with **l3.package-draft.json**, which declares two. These schema examples deliberately lack usable weights and resolved digests.

![Figure 465. Technical declarations in the new-package editor. A draft can be meaningful without being runnable.](../assets/manual/a-detailscard.png)

**Load model JSON…** loads existing metadata. **Technical declarations (JSON)** describes components, input/output ports, adapter settings and artifacts. **Validate / preview** displays the canonical result in **Validated model.json**. Preview is a structural operation. **Save model JSON…** writes metadata without copying weights.

![Figure 466. Package controls. Saving a description and exporting a package have different storage consequences.](../assets/manual/a-actions.png)

For an authorized resolved record, use **Browse…** beside **Artifact source** and **Fingerprint declared files** for explicit paths. **Recover imported settings** is limited to eligible legacy drafts with retained information. Read every declaration. Confirm the privacy and permission checkbox only after reviewing the metadata and artifacts. Choose **Export package folder…** for a new folder. Import that folder separately to install it. **Close** does not register it.

[Describe a package without running it](aibuilder.md) · [Save trained weights for inference](aiexport.md)
