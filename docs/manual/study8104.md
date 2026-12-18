# 81.4   Check geometry before a large run

![Figure 285. Advanced contains geometry review, native image export and reference snapshot commands.](../assets/manual/c-285.png)

Choose **Advanced… → Audit selected / all**. With no checked cases the audit covers the available collection. Inspect flagged associations and use **Show geometry review queue only** to work through them. Clear the toggle afterwards. **Export QC report…** records findings separately from calculation results.

**Exact** describes grid agreement. **Valid different grid** allows a justified physical relationship. **Auto-repaired** and **Manually repaired** describe previous correction paths. **Automatic repair available** is a proposal. **Needs review**, **Incompatible**, **Missing reference** and **Unsupported** require investigation. Compare extent, spacing, axes and landmarks even for an exact match.

**Apply safe automatic repairs…** creates new checkpoints for eligible associations. Verify the proposed count, preserve prior results, then re-audit and inspect affected masks. Automatic repairs cannot identify the correct patient from geometry alone.

[Deliberate mismatch](study9501.md) · [Preflight checklist](study10102.md)
