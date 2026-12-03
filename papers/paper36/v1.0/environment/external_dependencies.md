# Upstream CLASS build and observations

The offline validation and the numbered local model calculations use the
bundled inputs. Fresh likelihood evaluation additionally requires the original
public observational products. Keep these in a separate working directory
named by the `PAPER36_EXTERNAL` environment variable. Paths below are
relative to that directory.

| Path | Obtaining the exact release |
|---|---|
| Pantheon+SH0ES.dat and Pantheon+SH0ES_STAT+SYS.cov | From [Pantheon+ DataRelease](https://github.com/PantheonPlusSH0ES/DataRelease/tree/main/Pantheon%2B_Data/4_DISTANCES_AND_COVAR). The selected analysis uses zHD > 0.01 and projects out one intercept. |
| desi_gaussian_bao_ALL_GCcomb_mean.txt and desi_gaussian_bao_ALL_GCcomb_cov.txt | The [DESI DR2 likelihood files](https://github.com/CobayaSampler/bao_data/tree/master/desi_bao_dr2) with the six anisotropic pairs in the released 13-row vector. |
| BOSS_DR12/ | The COMBINEDDR12_final_consensus_dM_Hz subdirectory of [MontePython](https://github.com/brinckmann/montepython_public/tree/5b365b093982099b926a0c0c169697c9dc6cbbc4/data), preserving the filenames in that release. Use the growth-only projected covariance. |
| planck-lite-py/ | Checkout [Planck-lite-py](https://github.com/heatherprince/planck-lite-py/tree/2c0d0f67e59ce781654cf62dd7fb10757b0e60be) with its official Planck 2018 TTTEEE inputs. The inputs originate from the [Planck Legacy Archive](https://pla.esac.esa.int/#cosmology). |
| NuFIT53/SKoff.xz and NuFIT53/SKyes.xz | Download the official normal-ordering projections from [SKoff](https://www.nu-fit.org/sites/default/files/v53.release-SKoff-NO.txt.xz) and [SKyes](https://www.nu-fit.org/sites/default/files/v53.release-SKyes-NO.txt.xz), then place them under the short names shown here. |
| planck_PR4_lensing/ | Checkout [PR4 lensing](https://github.com/carronj/planck_PR4_lensing/tree/7535f7426d2876a2cdc5d6972697c6b116dcad4d) at the stated revision. Install the package with requirements-class.txt. |
| cobaya_packages/ | Install the [native low-multipole likelihood data](https://github.com/CobayaSampler/planck_native_data) with Cobaya. Use the commander-derived low-TT and the SimAll EE controls. |

The core likelihood loader verifies the Pantheon+ and DESI SHA-256 pins.
The retained-point replay checks the selected NuFIT projection hash against
the archived release digest. The package uses separate observation releases,
with no supernova, acoustic, Planck or oscillation measurement arrays in
this bundle.

## Compile the archived modification

Use a clean upstream checkout. The source revision is pinned in
[class-source.json](class-source.json). The bundle's patch preserves the
actual implementation used by the retained points. This includes the
phase-dependent Dirac masses, collisionless momentum response, scalar
work source and the inherited transfer/recombination controls used by the
likelihood. The separately applied diagnostic readout patch is implemented
in the included kinetic diagnostic driver.

```bash
bundle="$(pwd)"
git clone https://github.com/lesgourg/class_public.git "$PAPER36_EXTERNAL/class-paper36"
git -C "$PAPER36_EXTERNAL/class-paper36" checkout e85808324f51fc694d12e3ed7439552a3c3f9540
git -C "$PAPER36_EXTERNAL/class-paper36" apply "$bundle/environment/class-paper36.patch"
make -C "$PAPER36_EXTERNAL/class-paper36" -j4 class
python3 -m pip install -r environment/requirements-class.txt
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python3 scripts/07_replay_class_point.py --executable "$PAPER36_EXTERNAL/class-paper36/class" --work "$PAPER36_EXTERNAL/work" --key 'nominal|fixed|SKoff'
python3 scripts/07_replay_class_point.py --executable "$PAPER36_EXTERNAL/class-paper36/class" --work "$PAPER36_EXTERNAL/work" --key 'nominal|fixed|SKyes' --pr4
```

Use nominal or rival, fixed or free, and either NuFIT release for a Wave 8
replay. The PR4 branch uses the nominal phase prescription and the retained
historical radiation normalization. Its added likelihood term is deliberately
additional to the old score. A C compiler, floating-point implementation
and build pathname can change the resulting binary digest. Verify the
modified source hashes and compare the regenerated likelihood components.

## Repeat bounded local profiling

The numbered retained-point script is an exact evaluation at the archived
coordinates. The original drivers below repeat their finite local searches
using the independently installed data. Use the same binary and coordinate
seeds, and compare attained scores through script 06 or the driver output.
Use a new scratch directory for each driver.

| Library entry under scripts/lib/ | Main options |
|---|---|
| kerr_cyclic_zero_mode_wave5_2026_12_02.py | Pass the executable, release directory, work directory, worker count, timeout and finite seconds budget. |
| kerr_wave8_nieh_yan_profile_2026_12_02.py | Same required paths, with archived 31 workers, four rounds, 420 s subprocess timeout and 1100 s outer budget. The retained nominal and rival release comparisons are both included. |
| kerr_wave9_static_flavor_anchor_2026_12_02.py | Same required paths, with --anchors Z3 for the 120-degree comparison, three rounds and the specified finite worker/time controls. |
| kerr_day1_pr4_lensing_2026_12_02.py | Use --what all, then --what h1, in separate work directories. The code distinguishes the historical retained score from the PR4-polished score and the +0.125 radiation trial. |
| kerr_day1_stability_2026_12_02.py | Use separate --what susceptibility, --what matched, --what modes and --what halofit runs. The matching diagnostic compiles a copy with its output/transfer correction. |

For example:

```bash
python3 scripts/lib/kerr_wave8_nieh_yan_profile_2026_12_02.py \
  --executable "$PAPER36_EXTERNAL/class-paper36/class" \
  --release-dir "$PAPER36_EXTERNAL/NuFIT53" --work "$PAPER36_EXTERNAL/profile-wave8" \
  --workers 31 --rounds 4 --timeout 420 --seconds 1100
```

The reported optimizer endpoints depend on the finite proposal history.
They are local, release-specific comparisons. Planck product likelihood,
NuFIT projection composite and BIC-proxy assumptions are stated in the
construction and scope reports.
