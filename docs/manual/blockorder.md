# 104.3   Distinguish case identity from review order

Select Case A and choose **Rename…**. Keep the case name unique. Enter a patient/group ID only when the grouping is known. A case might be one visit. A group can connect all visits from one subject.

## Repair missing identifiers

1. End active Review. Check the intended cases and open **Item actions… → Suggest missing patient/group IDs…**. With no whole case checked, verify the highlighted case.
2. Review suggestions from the primary image. Assign the same stable study code to related visits. The operation fills missing group IDs and leaves existing IDs and case names alone.
3. For an incorrect existing ID, open Rename on that case. Verify related visits together before creating a Dataset. Grouping cases does not collapse several visits into one row of a case-average analysis.

## Change the sequence deliberately

Click a column heading to sort the visible list. To set the review sequence, clear filters and highlight Case C. Choose **Move up** once, then **Save order**. Reopen and verify A, C, B. Restore A, B, C the same way before continuing.

> **Remove selected** acts on checked cases. Read the names and count in the confirmation. Removal changes membership in the catalogue. It retains original images and immutable checkpoint files. Keeping files on disk does not provide an Undo command for catalogue membership.

[Filter cases without losing earlier checks](blockfind.md) · [Revise an existing case without duplicating it](blockstructure.md)
