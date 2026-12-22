---
name: check-a-count
description: "Check whether recap's count of an image is trustworthy: compare with the approved corrected mask, look at QC flags and nucleus statistics, and suggest what to look at. Use when someone doubts a count or before relying on results."
---

# Checking a count

1. Get the image's summary: recap's count, ICP8+, QC flags, and whether its masks are approved
   (automatic or corrected by a person, with the corrected mask's counts).
2. If a corrected mask is approved: the difference in nuclei (%) and in % ICP8+ (points) between
   the automatic and the corrected masks. Within about 5% and 3 points is usually as good as two
   people.
3. QC flags name the usual problems: out of focus, high ICP8 background, many excluded nuclei.
4. Run `infection_summary` and read its area percentiles: a long tail of small objects suggests
   debris; very large ones merged nuclei.
5. Say what to look at in the app (step 4, Masks: ICP8+ and ICP8- outlines, and the tools to correct them)
   and which of the image's settings would change it.
Report numbers you got from the tools, and say plainly when there is not enough to judge.
