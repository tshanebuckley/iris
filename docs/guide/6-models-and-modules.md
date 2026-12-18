# 6. Models and modules

[← 5. Assistants](5-assistants.md) · [Guide](README.md)

Most work needs neither. Come here when StarDist keeps making the same mistake on your images, or
when you want a measurement recap does not have.

## Train StarDist on your corrected masks

Once several images (five or more, from more than one staining) have approved corrected masks,
recap can fine-tune StarDist on them: **Method > About > Training** in step 3 (sub-step A), or
`recap train FOLDER`. Each training makes a new version (`v1`, `v2`, ...) and never overwrites one;
`recap models list` shows them with their validation scores and `recap models compare` runs them
side by side. Choose a version for an image in sub-step A like any other setting. Images already run
keep the model they were run with.

The classical method (threshold and watershed) needs no model and is there for sparse, clean
images. Cellpose was removed in 5.14.

## Modules

A module is a folder of Python that adds counting methods or analyses to a workspace. Home >
**Modules** lists the workspace's modules and adds, updates, pins or removes them. recap comes with
its own (`quantify`: ICP8 signal, spots, colocalization; `npc-neurons`). Each counting method keeps
its own results and its own settings per image. Writing one: [docs/modules.md](../modules.md); an
assistant can draft one for you; it is enabled when its tests pass (or, if you ticked *Ask me before...* in AI setup, once you enable it in Modules > Drafts).
