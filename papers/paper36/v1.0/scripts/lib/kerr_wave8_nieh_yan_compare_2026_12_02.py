"""Combine Wave 8 and matched archived controls, checking each retained branch."""
import argparse
from copy import deepcopy
import json
from math import log, sqrt
from pathlib import Path

import numpy as np

from kerr_wave8_nieh_yan_profile_2026_12_02 import WAVE5, WAVE6, scalar_today
from kerr_cyclic_zero_mode_wave5_2026_12_02 import WAVE4, EqualStep, sky
from kerr_cyclic_zero_mode_wave4_verify_2026_12_02 import verify


def project(row, count, label):
    cosmo, lab = row["cosmo"], row["terrestrial"]
    parts = cosmo["parts"]
    assert abs(sum(parts.values())-cosmo["chi2"]) < 1e-6
    assert abs(cosmo["chi2"]+lab["score"]-row["total"]) < 1e-6
    out = {"model":label, "k":count, **parts,
           "sky":cosmo["chi2"], "NuFIT":lab["score"], "total":row["total"],
           "H0":cosmo.get("H0_derived",cosmo["H0"]), "Omega_k0":cosmo["Omega_k"]}
    if "masses_meV" in cosmo:
        out.update(masses_meV=cosmo["masses_meV"], sum_meV=sum(cosmo["masses_meV"]))
    if "theta0" in cosmo:
        out.update(theta0=cosmo["theta0"], delta_CP_degree=lab["delta"],
                   all_CP_branches_deg=row["texture_verification"]["degrees_dense"],
                   DMS_eV2=cosmo["splits"][0], DMS_chi2=lab["terms"]["DMS"])
    for q in ("w_phi0","wa_phi0"):
        if q in cosmo:
            out[q] = cosmo[q]
    if "future" in row:
        future = row["future"]
        assert future["hdot"]<0
        assert abs(future["M_ext"]/future["M_schw"]-sqrt(2))<1e-10
        out.update({key:future[key] for key in
                    ("a_turn","time_Gyr","radius_Gly","M_schw","M_ext",
                     "cut_fraction","adiabaticity","residual")})
    return out


def compare(row, baseline, sample_count):
    fit_keys = ("plik","tau","SN","BAO","BOSS","sky","NuFIT","total")
    delta = {name:row[name]-baseline[name] for name in fit_keys}
    dk = row["k"]-baseline["k"]
    return {**delta, "delta_k":dk, "delta_AIC":delta["total"]+2*dk,
            "delta_BIC_proxy":delta["total"]+log(sample_count)*dk}


def all_branches(row):
    roots = row["texture_verification"]["degrees_dense"]
    assert len(roots)==8
    results = []
    for delta in roots:
        candidate = {"cosmo":row["cosmo"],"terrestrial":{**row["terrestrial"],"delta":delta}}
        test = verify(candidate)
        results.append({name:test[name] for name in
                        ("positive_texture_entries_meV","mixing_moduli_max_error",
                         "mass_squared_max_error_eV2","ridge_det_abs_eV3","J_CP")})
    return results


def collect(raw, result_path):
    wave4 = json.loads(WAVE4.read_text())["rows"]
    wave5 = json.loads(WAVE5.read_text())
    wave6 = json.loads(WAVE6.read_text())["rows"]
    count = wave5["n_sky_proxy"]
    src = sky.Scores().source
    comparisons = {}
    for curvature in ("fixed","free"):
        k = 10 if curvature=="fixed" else 11
        for tag in ("SKoff","SKyes"):
            pair = f"{curvature}|{tag}"
            flat = project(wave4[f"flat|{tag}"]["best"],12,"Wave 4 flat LCDM, 60 meV")
            old = deepcopy(wave5["rows"][pair]["retained"])
            info = old["cosmo"]
            model,_ = EqualStep(abs(info["Omega_k"]),info["splits"]).solve(src,*info["inventory"][:2])
            info.update(scalar_today(model))
            holst = project(old,k,"Wave 5 Z0-H1")
            holst_rival = project(wave6[pair]["best"],k,"Wave 6 rival Z0-H1")
            models = [flat,holst,holst_rival]
            for name in ("nominal","rival"):
                row = raw["rows"][f"{name}|{pair}"]["retained"]
                tests = all_branches(row)
                row["eight_witnesses"] = tests
                models.append(project(row,k,f"Wave 8 Z0-NY1 {name}"))
            new, rival = models[-2:]
            comparisons[pair] = {
                "scores":models,
                "nominal_vs_flat":compare(new,flat,count),
                "nominal_vs_holst":compare(new,holst,count),
                "rival_vs_flat":compare(rival,flat,count),
                "rival_vs_matched_holst":compare(rival,holst_rival,count),
                "rival_vs_nominal":compare(rival,new,count),
                "previous_width_rival_vs_nominal":compare(holst_rival,holst,count),
            }
    raw["comparisons"] = comparisons
    raw["n_sky_BIC_proxy"] = count
    result_path.write_text(json.dumps(raw,indent=2,allow_nan=False)+"\n")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    collect(json.loads(args.input.read_text()),args.output)
