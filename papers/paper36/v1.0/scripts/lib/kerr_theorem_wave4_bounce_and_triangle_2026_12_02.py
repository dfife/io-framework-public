"""Reproduce the closed-bounce area benchmarks and static triangle algebra."""
from itertools import permutations
import json
from pathlib import Path

import mpmath as mp
import sympy as sp


ROOT = Path(__file__).resolve().parents[2]
WAVE8 = ROOT / 'data/profile_seeds/kerr_wave8_nieh_yan_joint_class_reprofile_2026_12_02.json'


def area_benchmarks():
    # c=1 in dimensionless Planck formulas. Restore c in lengths from H0.
    with mp.workdps(85):
        gamma = mp.mpf('0.237532958')
        rho_c = mp.sqrt(3) / (32 * mp.pi**2 * gamma**3)
        gap = mp.sqrt(4 * mp.sqrt(3) * mp.pi * gamma)
        c = mp.mpf(299792458)
        lp = mp.sqrt(mp.mpf('6.67430e-11') * mp.mpf('6.62607015e-34') / (2 * mp.pi * c**3))
        planck_T = mp.mpf('6.62607015e-34') * c / (2 * mp.pi * lp * mp.mpf('1.380649e-23'))
        n_species = mp.mpf('106.75')
        g_s0 = mp.mpf(43) / 11
        temperature_today = mp.mpf('2.7255')
        T_flat = planck_T * (30 * rho_c / (mp.pi**2 * n_species))**mp.mpf('.25')
        a_flat = temperature_today / T_flat * (g_s0 / n_species)**(mp.mpf(1) / 3)
        rows = {}
        for name, fit in json.loads(WAVE8.read_text())['rows'].items():
            if not name.startswith('nominal|'):
                continue
            state = fit['retained']['cosmo']
            H0 = mp.mpf(str(state['H0_derived']))
            K = abs(mp.mpf(str(state['Omega_k'])))
            r0 = c * mp.mpf('3.0856775814913673e22') / (1000 * H0 * mp.sqrt(K))
            def density_shift(a):
                angular_gap = gap * lp / (a * r0)
                return gamma**2 * angular_gap**2 + angular_gap**4 / 3 - 2 * angular_gap**6 / 45
            def equation(log_correction):
                a = a_flat * mp.exp(log_correction)
                return mp.expm1(-4 * log_correction) - density_shift(a)
            log_correction = mp.findroot(equation, (mp.mpf(0), -density_shift(a_flat) / 4), tol=mp.mpf('1e-146'))
            a_b = a_flat * mp.exp(log_correction)
            r_b = a_b * r0
            X = 4 * mp.pi * (r_b / lp)**2
            # Only the displayed Meissner logarithm, with its specified argument.
            fractional_gamma_log = -2 * mp.log(X) / X
            rows[name] = {
                'H0_km_s_Mpc': float(H0), 'Omega_k': -float(K), 'a_b': float(a_b),
                'curvature_radius_today_m': float(r0), 'equator_R_b_m': float(r_b),
                'A_b_over_lP2': float(X), 'rho1_over_rho_c': float(density_shift(a_b)),
                'fractional_gamma_log_only': float(fractional_gamma_log),
            }
        return {
            'rho_c_over_rho_P': float(rho_c), 'T_b_K_leading': float(T_flat),
            'R_min_over_lP_leading': float(2 * gamma * gap),
            'A_min_over_lP2_leading': float(16 * mp.pi * gamma**2 * gap**2),
            'rows': rows,
        }


def static_checks():
    x, y, u, v, t = sp.symbols('x y u v t', positive=True)
    left = [x, y, 1 / (x * y)]
    right = [u, v, 1 / (u * v)]
    S1 = sum(left[i] * (right[i] + right[(i + 1) % 3]) for i in range(3))
    S2 = sum(1 / z for z in left) * sum(1 / z for z in right)
    difference = S2 - S1
    missing = sum(left[i] * right[(i + 2) % 3] for i in range(3))
    reciprocal_identity = (sum(left) * sum(right) - S1) - missing
    assert sp.expand(reciprocal_identity) == 0
    assert S1.subs({x: 4, y: sp.Rational(1, 2), u: 4, v: sp.Rational(1, 2)}) == sp.Rational(83, 4)
    assert S2.subs({x: 4, y: sp.Rational(1, 2), u: 4, v: sp.Rational(1, 2)}) == sp.Rational(289, 16)
    branch = sp.expand((-difference * t**4).subs({x: t**2, y: 1 / t, u: t**2, v: 1 / t}))
    assert sp.gcd(branch, sp.diff(branch, t)) == 1 and branch.subs(t, 1) < 0 < branch.subs(t, 2)
    b, A1, A2, A3 = sp.symbols('b A1 A2 A3', nonzero=True)
    quadratic = sp.Poly(v * (b * v - A1) * u**2 + (b - A2 * v**2) * u + b * v - A3, u)
    discriminant = sp.Poly(sp.discriminant(quadratic, u), v)
    assert discriminant.coeff_monomial(v**3) == -4 * b**2
    assert discriminant.coeff_monomial(v) == -4 * A1 * A3
    mask = {(i, i) for i in range(3)} | {(i, (i + 1) % 3) for i in range(3)}
    allowed = [(p, q) for p in permutations(range(3)) for q in permutations(range(3))
               if {(p[i], q[j]) for i, j in mask} == mask]
    assert len(allowed) == 6

    with mp.workdps(70):
        t0 = mp.findroot(sp.lambdify(t, branch, "mpmath"), (1.7, 2))
        weights = [t0**2, 1/t0, 1/t0]
        P = mp.matrix([[0,1,0],[0,0,1],[1,0,0]])
        def gram(phase):
            factor = mp.diag([mp.sqrt(j) for j in weights])
            M = factor * (mp.eye(3) - mp.exp(1j * phase) * P) * factor
            return M * M.H
        wanted = gram(-mp.pi/9)
        wrong = gram(-mp.pi/3)
        def spectrum(h):
            return mp.eighe(h, eigvals_only=True)
        eigen = spectrum(wanted)
        assert abs(eigen[1]**2/(eigen[0]*eigen[2])-1) < mp.mpf('1e-65')
        assert abs(mp.det(wanted)-1) < mp.mpf('1e-65')
        assert abs(mp.det(wrong)-4) < mp.mpf('1e-65')
        # Dimensionless illustration: scale the soft Gram eigenvalues by eps^2.
        eps = mp.mpf('.01')
        det_diff = eps**6 * (mp.re(mp.det(wrong))-mp.re(mp.det(wanted)))
        def heavy(gram_matrix):
            return sum((1+eps**2*j)**2 * mp.log1p(eps**2*j) for j in spectrum(gram_matrix))
        dirac_factor = -1 / (16 * mp.pi**2)
        exact = dirac_factor * (heavy(wrong)-heavy(wanted))
        leading = dirac_factor * det_diff
        return {
            'symmetric_zero_t': float(t0), 'symmetric_zero_weights': [float(z) for z in weights],
            'symmetric_zero_gram_spectrum': [float(z) for z in eigen],
            'symmetric_zero_polynomial': str(branch),
            'normalized_monomial_permutations': allowed,
            'det_correct_link': float(mp.re(mp.det(wanted))),
            'det_proposed_link': float(mp.re(mp.det(wrong))),
            'heavy_threshold_example_exact_over_MN4': float(exact),
            'heavy_threshold_example_leading_over_MN4': float(leading),
            'heavy_threshold_example_exact_over_leading': float(exact / leading),
        }


if __name__ == '__main__':
    print(json.dumps({'horizon': area_benchmarks(), 'flavor': static_checks()}, indent=2))
