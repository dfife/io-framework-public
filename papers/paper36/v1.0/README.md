# Paper 36 v1.0 reproducibility bundle

**Dark Energy from Neutrino Masses and Black Hole Horizons**
*A Zero-Parameter Model of Dynamic Cosmic Acceleration in a Closed Universe*
David Fife, December 2026

The title's parameter statement refers to no additional continuously fitted
dark-energy coordinates in the specified light-loop forward model. It is
conditional on the action, texture, birth and vacuum choices. The joint
profiles vary cosmological and terrestrial coordinates. The optional heavy
portal has independent masses and Yukawa couplings. Its finite thresholds
remain part of the effective-theory matching problem.

## Quickstart

After cloning the release, enter this directory and run the offline validator.

```bash
git clone --branch paper36-v1.0 https://github.com/dfife/io-framework-public.git
cd io-framework-public/papers/paper36/v1.0
python3 scripts/08_validate_expected_outputs.py
```

Expected final line

```text
SUMMARY total_checks=232 pass_count=232 fail_count=0
```
The validator checks the bundled checksums, numerical identities, frozen
benchmarks and composite-score arithmetic. It uses Python's standard library.
The full computations and the external likelihood replay have separate entry
points.

## Reproduce the calculations

Create a virtual environment using the Python version in
[environment](environment/python_version.txt), then install
`environment/requirements.txt`. Run with `OPENBLAS_NUM_THREADS=1` and
`OMP_NUM_THREADS=1` to limit threads when launching several local jobs.
Numbered scripts write JSON to standard output, so redirect output to a
scratch directory for a fresh run.

| Script | Reproduction |
|---|---|
| 01 | Eliminates 24 contortion components, checks the local shift choice, the quadratic auxiliary-field elimination and the gapped determinant phase, and evaluates the two spin logarithms. |
| 02 | Rebuilds the cyclic trace identities, tests the weighted tree kernel and solves both separate periodic finite-graph cutoff tolerances over 320 archived textures. |
| 03 | Rebuilds the aligned portal and the Day-1 experimental and thermal estimates. Use `--two-loop` for the archived finite electroweak samples. |
| 04 | Recomputes the bounce-equator geometry, symplectic identities and counting roots, the birth spectral identity, static-triangle and Spin-1 comparisons, and the Kerr inverse-metric signature check. |
| 05 | Runs both homogeneous scalar–relic backgrounds at the supplied fixed inputs and reconstructs the eight CP solutions and present collar. Use `--full --radial` for all central and late-launch radial controls. |
| 06 | Recomputes nominal information criteria, matched-release score arithmetic and the retained PR4, growth and kinetic diagnostics. |
| 07 | Rebuilds a retained joint score using a fresh CLASS execution and independently obtained data. Use `--pr4` to include the PR4 term and low-multipole diagnostics. |
| 08 | Validates the frozen outputs and release inventory offline. |

For the upstream sources, patch and installation paths, see
[external dependencies](environment/external_dependencies.md).
Individual retained fits are finite numerical evaluations on the reported
fit domains. Replaying a retained point and repeating the optimizer are
different tasks. The full drivers, seed coordinates and iteration settings
are supplied separately in the environment notes.

## Scope and citation

The scalar, spectral, numerical junction and fixed-profile checks use the
stated hypotheses in [construction summary](CONSTRUCTION_SUMMARY.md).
The bounce-to-isolated-horizon identification is a postulate. The
Schwarzschild and Kerr area comparisons are conditional on their identified
charge and radius maps. The present and excised radial calculations do not
establish the history of a formed parent.

The scripts reproduce the displayed model checks and numerical calculations.
The reports cite general results from quantum field theory, isolated-horizon
quantization, general relativity and transcendence theory. The effective
bounce inputs, prior observations and likelihood releases retain their
original domains. Planck, Pantheon+, DESI, BOSS and NuFIT raw products are
obtained from their sources. They are absent from the bundle. The retained
score files contain model evaluations, fit settings and summaries.

Cite David Fife, *Paper 36 v1.0 Reproducibility Bundle*, Interior Observer
Framework public reproducibility repository, December 2026,
[paper36-v1.0](https://github.com/dfife/io-framework-public/releases/tag/paper36-v1.0).
See [CITATION.cff](CITATION.cff) for machine-readable metadata.
