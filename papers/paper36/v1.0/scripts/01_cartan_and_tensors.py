"""Recompute the 24-variable Cartan elimination, shift choice and spin diagnostics."""
import json
from pathlib import Path
import sys

import sympy as sp

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from holst_shift_and_birth_involution_audit_2026_12_02 import cartan
from holst_nyh_leak_free_audit_2026_12_02 import quantum_comparison

def main():
    beta, k, p = sp.symbols("beta k p", real=True)
    f_h, planck = sp.symbols("f_H M_Pl", positive=True)
    alpha = beta + k*sp.sqrt(1+beta**2)
    contact = 1-(alpha-beta)**2/(1+beta**2)
    vertex = 3*p*(1+beta*alpha)/(4*(1+beta**2))-sp.diff(alpha,beta)/2
    assert sp.simplify(contact-(1-k**2)) == 0
    assert sp.simplify(vertex.subs(p, sp.Rational(2,3))) == 0
    assert sp.simplify(sp.diff(vertex, p).subs(beta,0)) == sp.Rational(3,4)
    h1_canonical_vertex = sp.simplify(
        vertex.subs({p:1, k:0}) / (f_h/sp.sqrt(1+beta**2))
    )
    assert h1_canonical_vertex == sp.sqrt(1+beta**2)/(4*f_h)
    kinetic = (f_h*p/sp.sqrt(1+beta**2))**2
    f_eff = sp.simplify(sp.sqrt(kinetic.subs(p,sp.Rational(2,3))*(1+beta**2)))
    assert f_eff == 2*f_h/3

    # Algebraic elimination commutes with the quadratic variation.
    u, v, w, h, aux = sp.symbols("u v w h a", real=True)
    action = (u*h*h+2*v*h*aux+w*aux*aux)/2
    eliminated = sp.solve(sp.diff(action,aux),aux)[0]
    assert sp.simplify(sp.diff(action.subs(aux,eliminated),h,2)-(u-v*v/w)) == 0
    # For EH plus a canonical scalar the TT kinetic and gradient share
    # this positive normalization, with gradient in physical units.
    a = sp.Symbol("a", positive=True)
    tt_weight = planck**2*a**3/8
    delta = sp.Symbol("delta", real=True)
    det = -2*sp.I*sp.sin(delta/2)
    assert sp.simplify(sp.im(sp.diff(det,delta)/det)) == 0
    print(json.dumps(dict(cartan=cartan(), scalar_gradient=str(kinetic), c0=str(sp.simplify(contact)),
        normalized_width=str(f_eff), h1_canonical_vertex=str(h1_canonical_vertex),
        tensor_hessian=str(tt_weight), tensor_speed_squared=1,
        gapped_dargdet_dtheta=0, spin_and_ridge=quantum_comparison()), indent=2,
        default=lambda value: value.tolist()))
if __name__ == "__main__":
    main()
