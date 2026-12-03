"""Recompute parameter and likelihood arithmetic from frozen model evaluations."""
import json
from math import isclose, log
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT/"data/profile_seeds"

def read(prefix):
    filename, = SEEDS.glob(prefix+"*.json")
    return json.loads(filename.read_text())

def require_close(a,b,name):
    if not isclose(a,b,rel_tol=0,abs_tol=5e-8):
        raise ValueError(f"{name}: {a} != {b}")

def scorecard():
    wave8 = read("kerr_wave8")
    day1 = read("kerr_day1_pr4")
    stability = read("kerr_day1_collisionless")
    anchor = read("kerr_wave9_static")
    n = wave8["n_sky_BIC_proxy"]
    if n != 2219:
        raise ValueError("Unexpected base sky component count")
    basic = {}
    for label, row in wave8["comparisons"].items():
        flat = row["scores"][0]
        table = {}
        for x in row["scores"]:
            require_close(sum(x[t] for t in ("SN","BAO","BOSS","plik","tau")),x["sky"],label)
            require_close(x["sky"]+x["NuFIT"],x["total"],label)
            k = x["k"]-flat["k"]
            delta = x["total"]-flat["total"]
            table[x["model"]] = dict(total=x["total"], parameters=x["k"], delta_total=delta,
                                      delta_AIC=delta+2*k, delta_BIC_proxy=delta+log(n)*k,
                                      solar=x.get("DMS_chi2"))
        basic[label]=table
    augmented={}
    for label,row in day1["summary"].items():
        if "total" not in row:
            continue
        require_close(sum(row["terms"].values())+row["NuFIT"],row["total"],label)
        if "PR4" in row["terms"]:
            require_close(row["PR4"],row["terms"]["PR4"],label)
        else:
            # Historical retained coordinates keep their original base score.
            flat_key = f"retained|FLAT|fixed|{label.split('|')[-1]}"
            flat = day1["summary"][flat_key]
            require_close(row["total"]+row["PR4"]-flat["total"]-flat["PR4"],
                          row["delta_augmented_vs_flat"],label)
        require_close(row["sigma8"]*(row["Omega_m"]/.3)**.5,row["S8"],label)
        augmented[label] = {k:row.get(k) for k in
           ("total","H0","PR4","Dl2_TT","max_TT","max_EE","S8","delta_augmented_vs_flat")}
    anchors={}
    for label,row in anchor["matched_comparisons"].items():
        require_close(row["total"]-row["baseline_phase_total"],row["dChi2_actual_birth"],label)
        require_close(row["total"]-row["flat_total"],row["dChi2_flat"],label)
        anchors[label]=row["dChi2_actual_birth"]
    threshold=max(x["kcrit_over_aH_max"] for x in stability["susceptibilities"].values())
    if threshold>=.809:
        raise ValueError("Frozen scalar-only criterion exceeded")
    return dict(N_sky=n,N_with_PR4=n+9,wave8=basic,day1=augmented,
                static_anchor_phases_rad=anchor["anchor_phases"],anchor_delta=anchors,
                halofit_PR4={k:v["PR4"] for k,v in day1["halofit"].items()},
                max_kcrit_over_aH=threshold)

if __name__=="__main__":
    print(json.dumps(scorecard(),indent=2))
