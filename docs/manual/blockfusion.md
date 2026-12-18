# 103.6   Review fusion and paired manifests

Two images from one study may appear together during proposal review. A shared study identifier is a grouping suggestion. It does not confirm registration or the intended quantitative channels.

## Decide whether to fuse

1. Set both source roles to Image. Ctrl-click two image rows and choose **Pair selected images / Configure fusion…**. Choose a CT Base. The second image supplies the Overlay. If several partners are plausible, use **Separate** and select the intended two explicitly.
2. Follow the [fusion review](fusion.md). Check landmarks in more than one plane. Confirm the alignment and fusion. Select the actual primary image for each mask. A manually associated mask can still require a separate proposal preview.
3. Inspect the role order. The proposed pair supplies Base first and Overlay second. Recheck requirements before Add ready. If the sources belong to different cases use Separate and inspect each resulting proposal.

## Import a previously exported pair

Use **Add files…** with the PiriView paired **_manifest.json** and keep its corresponding payloads in place. The importer validates the pair. Review the proposed case name and patient/group ID and confirm the case. Repeat for further pairs and review any ordinary files in the proposal window.

> A label-name sidecar is different from a paired manifest. Keep it alongside the mask. If a paired export is incomplete or changed, recover the original set or export it again. Never edit its identifiers to force a match.

[Bind two original images to one case](blockchannels.md) · [Read the tree before using a command](blocktree.md)
