# Science skills in recap

These folders are skills from **Scientific Agent Skills** (formerly *Claude Scientific Skills*) by
K-Dense Inc., https://github.com/K-Dense-AI/scientific-agent-skills, copied unchanged at commit
`e4e38c16181e688f379e7fbe287a9fae882b447d` (2026-12-21). They are under the MIT license
([LICENSE.md](LICENSE.md)); each skill's own `license:` line names the license of the software it
is about.

recap includes the ones that bear on its work (statistics, plots, experimental design, microscopy
image analysis, scientific writing) so an assistant has them without a download:

cellprofiler, experimental-design, exploratory-data-analysis, histolab, matplotlib, pathml,
peer-review, polars, scientific-critical-thinking, scientific-visualization, scientific-writing,
scikit-learn, seaborn, statistical-analysis, statistical-power, statsmodels, uncertainty-and-units

The whole collection (177 skills, about 27 MB) is fetched on request: `recap ai science-skills
--fetch`, or AI setup > Get all science skills. It goes into recap's settings folder, not into a
workspace.

An assistant reads them through recap's tool `read_skill` (names `science-<skill>`). They are
instructions and reference texts; recap does not run their scripts.
