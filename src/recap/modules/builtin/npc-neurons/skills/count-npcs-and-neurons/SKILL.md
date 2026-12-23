---
name: count-npcs-and-neurons
description: Count ICP8+ and ICP8- NPCs (nuclei surrounded by Vimentin, the marker channel) and neurons (the other nuclei), per image, batch or workspace; compare ICP8 between them.
---

# NPCs and neurons by ICP8 status (module npc-neurons)

The lab's organoids: an NPC (neural progenitor cell) is a nucleus that Vimentin (the
workspace's **marker** channel; red in the example image) surrounds; every other nucleus is
counted as a neuron. ICP8+ / ICP8- comes from the counting method (with a person's marks first).

- `npc_neurons`: per image, `npc`, `neuron`, `npc_icp8_pos`, `npc_icp8_neg`, `neuron_icp8_pos`,
  `neuron_icp8_neg`, `pct_icp8_pos_of_npc`, `pct_icp8_pos_of_neuron`, `pct_npc_of_icp8_pos`, and a
  table with each nucleus's `surround` (0-1), `cell_type`, `icp8_pos` and `group`.
- `icp8_by_cell_type`: ICP8 (background subtracted) in each nucleus, with its group; mean per group.

Parameters: `channel` (vimentin: a stain name, `marker`, or a channel number), `ring_px` (5), `threshold` (triangle | otsu | a number),
`min_surround` (0.5: half way round), `sigma` (1). If the counts look wrong, look at the overlay
in the Measure tab (each group is a layer) before changing `min_surround` or `threshold`, and say
which you changed.

Run: `recap_command(["modules", "run", "npc-neurons", "npc_neurons"])` for every image (saved),
or its notebook for one (open_notebook with module and analysis). The image needs a channel named vimentin (chosen in step 2 Channels, or `recap channels IMAGE dapi=N icp8=M vimentin=K`) and a
counting run first; if the module is not in the workspace yet, `recap modules add
builtin:npc-neurons` adds it (ask first). In a notebook: `recap.notebook_data.load_analysis(ws,
"npc-neurons", "npc_neurons")`. Report counts as numbers; percentages of small groups (under about
20 nuclei) are uncertain, so say so.
