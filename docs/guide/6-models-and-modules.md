# 6. Models and modules

[← 5. Assistants](5-assistants.md) · [Guide](README.md)

Most work needs neither. Come here when StarDist keeps making the same mistake on your images, or
when you want a measurement recap does not have.

## The counting method

Step 3 > **About** (beside *Method*) shows the method the image is counted with: what it needs,
its settings and its training.

![The counting method](../images/method_window.png)

## Train StarDist on your corrected masks

With five or more images approved with corrected masks (from more than one staining), recap can
fine-tune StarDist on them: the method's **Training** tab, or `recap train`. Each training makes a
new version (`v1`, `v2`, ...) and never overwrites one. Choose a version for an image in step 3 A
like any other setting; images already run keep the model they were run with.

![Training](../images/training_window.png)

Terminal: `recap models list`, `recap models compare`, `recap models use VERSION`.

The classical method (threshold and watershed) needs no model and suits sparse, clean images.

## Modules

A module adds counting methods or analyses to a workspace. Home > **Modules** lists them and adds,
updates, pins or removes them. recap comes with `hsv1-nuclei` (the counting), `quantify` (ICP8
signal, spots, colocalization, localization) and `npc-neurons`.

![Modules](../images/modules_window.png)

| To | Do |
|---|---|
| Open an analysis | Choose it under *Analyses* > **Open its notebook** |
| Write a module | [modules.md](../modules.md), or ask an assistant ([page 5](5-assistants.md)) |
| Enable a module an assistant wrote | It is enabled when its tests pass; tick *Ask me before...* in AI setup to enable it yourself under *Drafts* |
