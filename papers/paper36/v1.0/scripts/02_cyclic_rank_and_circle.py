"""Reproduce phase invariants, frozen-ridge checks and finite-graph crossings."""
import json
from pathlib import Path
import subprocess
import sys

import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts/lib"

def main():
    u = sp.symbols("u1:4", positive=True)
    y = sp.symbols("y1:4", positive=True)
    z = sp.symbols("z", nonzero=True)
    mass = sp.Matrix([[u[0],y[0],0],[0,u[1],y[1]],[y[2]*z,0,u[2]]])
    gram = mass * mass.T.subs(z, 1/z)
    s1 = sp.expand(sp.trace(gram))
    s2 = sp.expand((s1**2-sp.trace(gram**2))/2)
    assert z not in s1.free_symbols | s2.free_symbols
    assert sp.expand(mass.det() - sp.prod(u) - z*sp.prod(y)) == 0
    var = sp.Symbol("variance_over_f_squared", nonnegative=True)
    dressing = sp.exp(-var/72)
    assert sp.expand(sp.prod(dressing*t for t in u) - dressing**3*sp.prod(u)) == 0
    files = [ROOT/"data/models"/f"schwarzschild_{model}.json" for model in ("h1","ny1")]
    files += [ROOT/"data/profile_seeds"/name for name in (
        "kerr_cyclic_zero_mode_wave5_equal_step_joint_results_2026_12_02.json",
        "kerr_wave8_nieh_yan_joint_class_reprofile_2026_12_02.json",
    )]
    runs = {}
    for label, module in (("ridge","holst_weighted_ridge_entropy_audit"),("circle","holst_circle_localization_audit")):
        proc = subprocess.run([sys.executable, str(LIB/f"{module}_2026_12_02.py"),*map(str,files)],
                              check=True, capture_output=True, text=True)
        runs[label] = json.loads(proc.stdout)
    print(json.dumps({"S1":str(s1),"S2":str(s2),"Gaussian_dressing":str(dressing),**runs}, indent=2))

if __name__ == "__main__":
    main()
