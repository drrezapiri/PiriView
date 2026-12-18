# Project storage and access

Save a standalone `.piriview` project to preserve workspace state. This edition writes format 46. Source references may still depend on external files. Keep those files with your project and validate geometry and alignment after relocation. Use a backup when opening older projects. Save an upgraded copy separately. The saved workspace can include viewer layout, vascular paths, segmentation history or results, measurement records and lung perfusion state. Check which series and derived results were saved before removing sources.

| File or context | Meaning |
|---|---|
| Standalone project | Creator and author fields record provenance. They do not provide an access-control list. Use filesystem permissions for confidentiality. |
| Local Batch project | Associated with the creating local profile. End the active case and save through Batch. A new local identity cannot assume the original owner's role. |
| Protected team project | Use a signed-in identity with the assigned role. The same display name, email or raw account number on another service does not grant access. |
| Assignment | Open through the authorized assignment workflow. Preserve recipient identity, project metadata and the associated files. |

Keep Batch indexes and their case directories together. Managed checkpoints are immutable workspace records. Do not open them as ordinary standalone files. Use the reviewed export workflow for deliberate sharing. File permissions and controlled storage must protect the originals, checkpoints, exports and backups. These controls do not encrypt files or prevent someone with unrestricted filesystem access from copying or editing records.

Opening a project does not transfer ownership. Signed-in legacy binding, where available, requires proof of a matching old profile and explicit confirmation. Historical authorship remains intact. Back up the entire project before a migration. No profile is imported automatically.

A portable Batch import creates a separate copy at a new destination. It leaves the original catalogue unchanged. Only the original local profile may import its own local project. For a team copy, sign in as an existing administrator and explicitly review mappings. The importing administrator owns the new copy. Keep the original export for its history. Two independently edited copies do not synchronize.
