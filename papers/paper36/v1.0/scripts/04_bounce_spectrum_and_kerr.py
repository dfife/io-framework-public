"""Recompute equator geometry, boundary-current identities and flavor tests."""
import json
from pathlib import Path
import sys

import mpmath as mp
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts/lib"))
from holst_bounce_equator_symplectic_audit_2026_12_02 import counting_root, exterior_checks, geometry
from kerr_theorem_wave4_bounce_and_triangle_2026_12_02 import area_benchmarks, static_checks
from kerr_theorem_wave5_spin_one_2026_12_02 import cyclic_and_rank_checks, endpoint_witness, row_bounds

def main():
    mp.mp.dps = 84
    s1, s2, lam = sp.symbols("S1 S2 lambda", positive=True)
    d = (s2/s1)**3
    poly = lam**3-s1*lam**2+s2*lam-d
    assert sp.cancel(poly.subs(lam,s2/s1)) == 0
    # The transcendence conclusion uses Gelfond–Schneider for an exact
    # algebraic input gamma. The number below uses the literal rounded input.
    gamma = mp.mpf("0.237532958")
    required_c = 1/(2*(1+mp.cos(mp.asinh(1/gamma))))
    # Kerr coordinate covector norms. On Delta<0, g^rr<0 and
    # g^tt>0 since both terms in the bracket are nonnegative.
    r, a, sigma, neg_delta = sp.symbols("r a Sigma minus_Delta", positive=True)
    sine_squared = sp.Symbol("sin_squared", nonnegative=True)
    radial = -neg_delta/sigma
    temporal = ((r*r+a*a)**2+a*a*neg_delta*sine_squared)/(sigma*neg_delta)
    assert radial.is_negative and temporal.is_positive
    # The proposed map reverses t, theta_BL and phi, leaving r fixed.
    jacobian = sp.diag(-1,1,-1,-1)
    assert jacobian.det()==-1 and jacobian[1,1]==1
    proper_time = sp.Symbol("proper_time", real=True)
    theta = sp.Function("theta")
    velocity = sp.Subs(sp.diff(theta(proper_time),proper_time),proper_time,0)
    reflected_velocity = -velocity
    assert sp.solve(velocity-reflected_velocity,velocity)==[0]
    print(json.dumps(dict(
        symplectic=exterior_checks(), DL_Meissner=counting_root(lambda k: 2),
        GM_ENP_asymptotic=counting_root(lambda k: k+1),
        bounce_geometry=geometry(ROOT/"data/models/bounce_benchmarks.json"),
        area_benchmarks=area_benchmarks(), static_triangle=static_checks(),
        equal_spacing_polynomial=str(sp.factor(poly)),
        C_for_rounded_gamma=mp.nstr(required_c,35),
        between_horizons=dict(g_inverse_rr=str(radial),g_inverse_tt=str(temporal),
                              orientation_jacobian=int(jacobian.det())),
        PT_even_bounce_velocity=0,
        spin_one=dict(nufit=row_bounds(),algebra=cyclic_and_rank_checks(),witness=endpoint_witness()),
    ),indent=2))

if __name__ == "__main__":
    main()
