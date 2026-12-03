"""Offline validation of the frozen release, without external likelihood data."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]

def load(path):
    return json.loads((ROOT/path).read_text())

def close(a,b,rel=2e-7,absolute=0.0):
    return isclose(a,b,rel_tol=rel,abs_tol=absolute)

def check_payload(record):
    lines=(ROOT/"SHA256SUMS.txt").read_text().splitlines()
    actual=set()
    for line in lines:
        match=re.fullmatch(r"([0-9a-f]{64})  \./([a-zA-Z0-9_./+-]+)",line)
        if match is None:
            raise ValueError(f"Invalid checksum row: {line!r}")
        digest,name=match.groups()
        path=ROOT/name
        if ".." in Path(name).parts or path.is_symlink() or name in actual:
            raise ValueError(f"Invalid payload path: {name}")
        actual.add(name)
        record(f"SHA256 {name}", path.is_file() and sha256(path.read_bytes()).hexdigest()==digest)
    # Additional local build files do not change the frozen inventory.
    record("checksum manifest covers the numbered entry points",
           all(any(x.startswith(f"scripts/{n:02d}_") for x in actual) for n in range(1,9)))

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--release-ready",action="store_true",help="also require a complete manuscript crosswalk")
    args=cli.parse_args()
    status=Counter()
    def check(name,cond):
        outcome="PASS" if cond else "FAIL"
        status[outcome]+=1
        print(outcome,name)
    check_payload(check)

    constants=load("data/imported_constants.json")
    registry=load("data/postulate_theorem_boundary_registry.json")
    check("premises, postulates, theorem and boundary identifiers",
          set(registry["premises"])=={"P1","P2","P3"}
          and set(registry["postulates"])=={"36.P1a","36.P1b","36.P2","36.P3","36.P4"}
          and set(registry["theorems"])=={f"36.T{i}" for i in range(1,12)}
          and set(registry["boundaries"])=={f"36.B{i}" for i in range(1,7)})
    check("symbolic parent charge", "M_U > 0" in registry["premises"]["P3"])
    check("approved manuscript section inventory",
          len(registry["sections"])==11 and registry["sections"][0]["heading"]=="Abstract"
          and registry["sections"][-1]["heading"]=="Appendix A: Notation and Framework Terms"
          and all((ROOT/x["reproduction"]).is_file() for x in registry["theorems"].values()))
    if args.release_ready:
        check("approved manuscript matched to every numbered claim",
              all(registry["theorems"].values()) and all(registry["boundaries"].values())
              and bool(registry.get("approved_claim_source")))
    else:
        print("SCOPE frozen-output validation; use --release-ready for manuscript matching")

    grav=load("results/01_cartan_and_tensors.json")
    check("24 exact Cartan equations",grav["cartan"]["symbolic_zeros"]==24)
    check("Cartan substitution residual",grav["cartan"]["maximum_absolute_residual"]<2e-14)
    check("canonical width and axial contact",grav["normalized_width"]=="2*f_H/3" and grav["c0"]=="1 - k**2")
    check("tree tensor principal speed",grav["tensor_speed_squared"]==1)
    check("promoted-Holst canonical axial vertex",
          grav["h1_canonical_vertex"]=="sqrt(beta**2 + 1)/(4*f_H)")
    check("gapped Pontryagin determinant slope",grav["gapped_dargdet_dtheta"]==0)
    q=grav["spin_and_ridge"]
    check("eight vacuum spin and ridge comparisons",len(q["flavors"])==8)
    check("contact axial logarithm",max(abs(v["contact_current_GeV_inverse_per_log"]) for v in q["flavors"])<6.52e-80)
    check("EW left-current logarithm",max(v["light_left_current_max_GeV_inverse_per_log"] for v in q["flavors"])<1.27e-47)
    check("two-vertex ridge logarithm",max(abs(v["ridge_mass_eV_per_log"]) for v in q["flavors"])<1.42e-64)

    cyclic=load("results/02_cyclic_rank_and_circle.json")
    check("320 circle benchmarks",cyclic["circle"]["textures"]==320)
    check("weighted tree kernel contrasts",all(
        v["ranges"]["relative_null_error"][1]<1e-15
        for k,v in cyclic["ridge"].items() if k!="entropy"))
    for kind, row in (
        ("graph_orthogonal",(12.5023367445,14.8586946492,17.2633518379)),
        ("graph_gaussian_kinetic",(17.4117149747,20.7873178541,24.2197771165)),
    ):
        table=cyclic["circle"][kind]["cutoffs"]
        for cutoff,expected in zip((1e12,1e19,2.435e27),row):
            found=table[str(cutoff)]
            check(f"{kind} cutoff {cutoff:g}",
                  close(found["both_crossing"],expected) and
                  close(found["ratios_at_both_crossing"][0],1) and found["ratios_at_both_crossing"][1]<1)

    portal=load("results/03_singlet_portal_and_day1.json")
    day=portal["day1"]; r=day["ranges"]
    check("two separately calibrated aligned portals", set(portal["aligned"]["portal"])=={"SKoff","SKyes"})
    check("one-loop Scan size",day["textures"]==48 and day["points"]==20400)
    check("finite heavy correction near tiny y",close(r["heavy_vacuum_ev4"][1],3.2369e6,rel=5e-5))
    check("sampled electroweak two-loop threshold",close(
        max(map(abs,day["matched_finite_2loop_ev4_first_eight_textures"]["10000,0.01"]["sum"])),4.40837466902e-11))
    check("portal benchmark trapezoid",close(portal["benchmark_y_max"]["2"],.1922)
          and close(portal["benchmark_y_max"]["10"],.9))
    check("computed Ti/Pt envelope",r["eta_envelope"][1]<4.64e-94)
    check("one-zone wrong helicity",close(day["stellar"]["mass_rough_core_luminosity_erg_s"],6.60917565071e41))
    check("light Higgs invisible",day["stellar"]["higgs_invisible_branching_upper_reference"]<5.3e-23)
    check("dilute portal radiation",r["high_T_light_unit_rate_delta_neff"][1]<1.52e-10)
    check("dilute EC radiation at 1e16 GeV",close(day["ec"]["delta_neff_at_reheat_GeV"]["1e+16"],5.01793760339e-10))

    bounce=load("results/04_bounce_spectrum_and_kerr.json")
    check("Meissner and GM/ENP leading roots",close(float(bounce["DL_Meissner"]["gamma"]),.23753295796592066)
          and close(float(bounce["GM_ENP_asymptotic"]["gamma"]),.27406685823283))
    check("Gelfond–Schneider rounded-input comparison",close(float(bounce["C_for_rounded_gamma"]),1.0933087891301293))
    check("bounce parity rest and Kerr block orientation",
          bounce["PT_even_bounce_velocity"]==0 and
          bounce["between_horizons"]["orientation_jacobian"]==-1)
    for label, row in bounce["bounce_geometry"].items():
        check(f"{label} marginal sheet and radius",float(row["X"])>1 and
              close(float(row["marginal_tube_norm"]),float(row["X"])**2-1) and
              close(row["r_B_m"],.000190 if "fixed" in label else .000850,rel=.001))
    for release,row in bounce["spin_one"]["nufit"].items():
        check(f"Spin-1 isolated-row bounds {release}",
          row["e_P1_lower_minus_P3_upper"]>.616 and
          row["mu_P3_lower_minus_P1_upper"]>.0888 and
          row["tau_P3_lower_minus_P1_upper"]>.0537)

    for model in ("h1","ny1"):
        data=load(f"data/models/schwarzschild_{model}.json")
        check(f"{model} central cross-grid inventory",len(data["cases"])==12)
        for row in data["cases"]:
            label=f"{model} {row['set']} gamma={row['gamma']} k={row['kappa']}"
            m1,m2,m3=row["birth_mass_meV"]
            check(f"{label} birth and present closure",
                  close(m2*m2,m1*m3,rel=1e-9) and
                  abs(row["present_friedmann_residual"])<1e-8 and
                  row["work_relative_residual"]<5e-6 and len(row["flavor"])==8)
            if "collar" in row:
                geo=row["collar"]
                check(f"{label} present matching",
                      close(geo["mu_exterior_over_parent"],1) and
                      max(geo["vacuum_edge_U_plusminus_Gamma"])<0 and
                      geo["max_scaled_constraint_residual"]<1e-10)
    radial=load("results/radial_comparisons.json")
    for row in radial["radial"]:
        check(f"radial k={row['kappa']} n={row['n']} uniform={row['uniform']}",
          row["stop"]==1 and row["center_acceleration"]<0 and abs(row["center_velocity"])<1e-8
          and row["min_A_over_center"]>0 and isfinite(row["center_kretschmann_R0_units"]))

    repeated=load("results/05_background_collar_and_turnaround.json")
    for model in ("h1","ny1"):
        target=load(f"data/models/schwarzschild_{model}.json")["cases"]
        matched={(x["set"],x["gamma"],x["kappa"]):x for x in target}
        for row in repeated[model]:
            old=matched[row["set"],row["gamma"],row["kappa"]]
            check(f"{model} independent H0 and collar {row['set']} {row['kappa']} {row['gamma']}",
                  close(row["H0"],old["H0"],rel=0,absolute=1e-7)
                  and row["collar"]["mu_exterior_over_parent"]==1 and len(row["flavor"])==8)
    check("twelve late-launch controlled turnarounds on a fresh run",
          len(repeated["radial"])==12 and all(r["stop"]==1 and r["center_acceleration"]<0
              and abs(r["center_velocity"])<1e-8 for r in repeated["radial"]))

    # Recompute the scorecard without NumPy or external input files.
    import importlib
    score=importlib.import_module("06_scorecard").scorecard()
    check("frozen score replay and AIC/BIC arithmetic",score==load("results/06_scorecard.json"))
    check("likelihood dimension accounting", score["N_sky"]==constants["score"]["sky_entries"]==2219
          and score["N_with_PR4"]==constants["score"]["sky_entries_with_PR4"]==2228)
    check("sampled frozen scalar mode threshold",score["max_kcrit_over_aH"]<.809)

    replay=load("results/07_independent_replay_summary.json")
    check("fresh CLASS baseline scores near the retained point",
          max(map(abs,replay["class_point"]["base_component_deltas"].values()))<.02)
    check("fresh PR4 retained reconstruction score",
          close(replay["pr4_point"]["PR4"],11.85316351975,rel=0,absolute=5e-4))
    check("eight independent kinetic histories",
          len(replay["independent_susceptibility"])==8 and
          close(max(replay["independent_susceptibility"].values()),score["max_kcrit_over_aH"]))

    total=sum(status.values())
    print(f"SUMMARY total_checks={total} pass_count={status['PASS']} fail_count={status['FAIL']}")
    return int(status["FAIL"]!=0)

if __name__ == "__main__":
    sys.exit(main())
