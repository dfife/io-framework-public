# Numerical environment

Use CPython 3.11 for the pinned environment. The separate offline validator
uses the standard library. Production histories, phase brackets, retained
starting points and study bounds are supplied in the bundle. The principal
profile drivers use specified starting points, bounded local heuristics and
finite stopping budgets. Parallel scheduling and numerical library or
compiler differences can affect which final optimizer proposal is retained.
Use exact retained-coordinate replay and per-component comparison for
cross-platform verification.

Set `PYTHONHASHSEED=0`, `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1`.
Tests of Cartan coefficient substitution in the original implementation use
its fixed pseudorandom seed. Those tests supplement its symbolic residual.
