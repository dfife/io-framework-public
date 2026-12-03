# Bundle manifest

- README.md, VERSION.md, CITATION.cff and CONSTRUCTION_SUMMARY.md give the
  reproduction route, citation and physical scope.
- environment/ gives the tested environment, upstream CLASS revision and its
  scoped source patch, plus independent external data instructions.
- data/models/ contains the numerical central-model and bounce inputs.
- data/profile_seeds/ contains derived parameter coordinates, scalar and
  neutrino predictions, model spectra summaries and scores used by retained
  comparisons and optimizer starts.
- data/imported_constants.json records normalization and laboratory inputs.
- data/postulate_theorem_boundary_registry.json indexes the manuscript claims.
- scripts/ contains the numbered entry points and their local numerical
  dependencies in scripts/lib/.
- results/ contains frozen local calculation summaries and score checks.
- reports/ records the source lineage and the red-team limits.
- SHA256SUMS.txt authenticates the staged payload. SHA256SUMS_RELEASE.txt
  refers to the separately generated deterministic compressed archive.

External observation releases, workspace caches, review transcripts, historic
idea materials and compiled CLASS binaries are excluded. The upstream C patch
is relative to the pinned CLASS checkout. The scientific scripts retain the
same formulas and numerical choices, with input and output paths adapted
for a fresh clone. The model-input lookup for historical FIRAS radiation is
implemented directly in the bundle. It reproduces the original dimensionless
normalization and does not identify the reference length with the current
parent charge.
