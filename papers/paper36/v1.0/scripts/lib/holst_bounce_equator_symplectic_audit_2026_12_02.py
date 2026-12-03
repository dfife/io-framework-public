"""Reproduce the two counting roots and symbolic bounce and corner checks."""

import argparse
import itertools
import json
from pathlib import Path

import mpmath as mp
import sympy as sp


class Form:
    """Sparse exterior form in four ordered basis one-forms."""

    def __init__(self, terms):
        self.terms = terms

    def __add__(self, other):
        if other == 0:
            return self
        terms = dict(self.terms)
        for basis, value in other.terms.items():
            terms[basis] = terms.get(basis, 0) + value
        return Form(terms)

    __radd__ = __add__

    def __neg__(self):
        return -1 * self

    def __sub__(self, other):
        return self + (-other)

    def __rmul__(self, coefficient):
        return Form({basis: coefficient * value for basis, value in self.terms.items()})

    def wedge(self, other):
        terms = {}
        for a, ca in self.terms.items():
            for b, cb in other.terms.items():
                if set(a) & set(b):
                    continue
                sign = (-1)**sum(i > j for i in a for j in b)
                basis = tuple(sorted(a + b))
                terms[basis] = terms.get(basis, 0) + sign * ca * cb
        return Form(terms)

    def diff(self, var):
        return Form({basis: sp.diff(value, var) for basis, value in self.terms.items()})

    def vanishes(self):
        return all(sp.expand(value) == 0 for value in self.terms.values())


def exterior_checks():
    # Pointwise polynomial jets. The independent general exterior identities
    # follow analytically from the graded Leibniz rule used by these checks.
    a, b, beta0 = sp.symbols("a b beta0")
    coframe = []
    coframe_d = []
    for i in range(4):
        coframe.append(Form({(j,): int(i == j) + (i + j + 1) * a + (i - j) * b
                             for j in range(4)}))
        coframe_d.append(Form({(j, k): i * j - k + (i - j + k) * a + (i * k - j) * b
                               for j, k in itertools.combinations(range(4), 2)}))

    def connection(i, j):
        return Form({(k,): (i - j) * (k + 1 + a * (i + j) + b * k) for k in range(4)})

    eta = (-1, 1, 1, 1)
    torsion = [coframe_d[i] + sum(
        eta[i] * connection(i, j).wedge(coframe[j]) for j in range(4)) for i in range(4)]
    Q = sum(eta[i] * coframe[i].wedge(torsion[i]) for i in range(4))
    beta = beta0 + 2 * a + 3 * b
    dbeta = Form({(0,): b, (1,): a + 2, (2,): 3 * a - b})
    by_variation, by_rewrite = [], []
    third = sp.Rational(1, 3)
    for parameter in (a, b):
        connection_term = sum(coframe[i].wedge(coframe[j]).wedge(connection(i, j).diff(parameter))
                              for i in range(4) for j in range(4))
        corner = sum(eta[i] * coframe[i].wedge(coframe[i].diff(parameter)) for i in range(4))
        dcorner = sum(eta[i] * (coframe_d[i].wedge(coframe[i].diff(parameter)) -
                                 coframe[i].wedge(coframe_d[i].diff(parameter))) for i in range(4))
        tetrad_torsion = sum(eta[i] * coframe[i].diff(parameter).wedge(torsion[i]) for i in range(4))
        assert (Q.diff(parameter) - 2 * tetrad_torsion + dcorner + connection_term).vanishes()
        theta = beta * connection_term + third * (beta * Q.diff(parameter) - dbeta.wedge(corner))
        regrouped = (2 * third * beta * (connection_term + tetrad_torsion) -
                     third * (beta * dcorner + dbeta.wedge(corner)))
        assert (theta - regrouped).vanishes()
        by_variation.append(theta)
        by_rewrite.append(regrouped)
    assert (by_variation[1].diff(a) - by_variation[0].diff(b) -
            by_rewrite[1].diff(a) + by_rewrite[0].diff(b)).vanishes()
    assert ((beta * Q).diff(a).diff(b) - (beta * Q).diff(b).diff(a)).vanishes()
    return "Exact polynomial checks of delta Q, both potentials, both currents and exact boundary shift passed."


def counting_root(weight):
    count = 250
    spins = [mp.sqrt(k * (k + 2)) for k in range(1, count + 1)]

    def f(gamma):
        return mp.fsum(weight(k) * mp.exp(-mp.pi * gamma * spin)
                       for k, spin in enumerate(spins, 1)) - 1

    def tail(gamma):
        q = mp.exp(-mp.pi * gamma)
        # Majorize either weight by k+1 and sqrt(k(k+2)) by k from below.
        return q**(count+1) * ((count+2) - (count+1)*q) / (1-q)**2

    root = mp.findroot(f, (mp.mpf(".23"), mp.mpf(".29")))
    radius = mp.mpf("1e-73")
    lower, upper = root - radius, root + radius
    assert f(lower) > 0 and f(upper) + tail(upper) < 0
    return {
        "gamma": mp.nstr(root, 58),
        "theta_asinh_inverse_gamma": mp.nstr(mp.asinh(1/root), 40),
        "tail_bound": mp.nstr(tail(lower), 12),
    }


def geometry(bounce_record):
    chi = sp.Symbol("chi", real=True)
    H, Hdot, r = sp.symbols("H Hdot r", real=True, finite=True)
    sheet_velocity = -r * (Hdot + H**2) / (1 + (r * H)**2)
    causal_norm = (r**2 * sheet_velocity**2 - 1).subs(H, 0)
    assert sp.expand(causal_norm - (r**4 * Hdot**2 - 1)) == 0
    area = 4 * sp.pi * r**2 * sp.sin(chi)**2
    assert sp.diff(area, chi, 2).subs(chi, sp.pi/2) == -8 * sp.pi * r**2
    t = sp.Symbol("t", real=True)
    rb = sp.Symbol("r_B", positive=True)
    scale = rb * sp.cosh(t/rb)
    hubble = sp.diff(scale, t)/scale
    assert sp.simplify(hubble**2 + scale**-2 - rb**-2) == 0
    assert sp.simplify(sp.diff(hubble, t) - scale**-2) == 0
    inherited = json.loads(bounce_record.read_text())
    rho_c = mp.mpf(str(inherited["rho_c_over_rho_P"]))
    gamma = mp.mpf(counting_root(lambda k: 2)["gamma"])
    data = {}
    for name, row in inherited["rows"].items():
        area_planck = mp.mpf(str(row["A_b_over_lP2"]))
        D = mp.sqrt(16 * mp.sqrt(3) * mp.pi**2 * gamma / area_planck)
        rho_1 = rho_c * ((1 + gamma**2) * D**2 - mp.sin(D)**2)
        D_rho_1_prime = rho_c * D * (2*(1+gamma**2)*D - mp.sin(2*D))
        X = area_planck * (4*(rho_c + rho_1) - D_rho_1_prime) / 3
        assert X > 1
        data[name] = {
            "r_B_m": row["equator_R_b_m"],
            "X": mp.nstr(X, 13),
            "marginal_tube_norm": mp.nstr(X**2 - 1, 13),
            "formal_ABK_level_if_imported": mp.nstr(area_planck / (4 * mp.pi * gamma), 13),
        }
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bounce_record", type=Path, help="pinned Kerr Wave 4 bounce data")
    args = parser.parse_args()
    mp.mp.dps = 84
    result = {
        "symbolic": exterior_checks(),
        "DL_Meissner": counting_root(lambda k: 2),
        "GM_ENP_asymptotic": counting_root(lambda k: k+1),
        "bounce_geometry": geometry(args.bounce_record),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
