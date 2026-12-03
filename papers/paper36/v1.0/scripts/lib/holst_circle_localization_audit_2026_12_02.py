"""Check circle overlaps and conditional compact-graph cutoff tolerances."""

import argparse
import json
from pathlib import Path

import numpy as np
from numpy.polynomial import Polynomial
from scipy.integrate import quad_vec
from scipy.optimize import brentq

from holst_weighted_ridge_entropy_audit_2026_12_02 import (
    joint_textures,
    schwarzschild_textures,
)

P = np.roll(np.eye(3), 1, axis=1)
IDENTITY = np.eye(3)
CUTOFFS = (1e12, 1e19, 2.435e27)
MONOMIALS = np.array([[1, 0, 0, 0], [0, 1, 0, 0],
                      [-1, 0, 2, 0], [0, -3, 0, 4]])
DERIVATIVE_MONOMIALS = MONOMIALS[:, 1:] * np.arange(1, 4)


def winding_sum(width, displacement):
    """The folded, unnormalized overlap with d=1 and L=3."""
    separations = displacement + 3 * np.arange(-8, 9)
    return np.sum(np.exp(-separations**2 / (4 * width**2)))


def vertex_weights(diagonal, hopping):
    q = np.array([1, diagonal[0] / hopping[0], np.prod(diagonal[:2] / hopping[:2])])
    return diagonal * q, 1 / q


def direct_overlap_report(diagonal, hopping, opposite):
    records = {}
    for separation in (4., 8., 12., 17.):
        width = np.sqrt(2) / separation
        eta = winding_sum(width, 1.5) / winding_sum(width, 0.5)
        positive = diagonal[:, :, None] * IDENTITY + hopping[:, :, None] * P
        signed = diagonal[:, :, None] * IDENTITY - hopping[:, :, None] * P
        far = opposite[:, :, None] * (P @ P)
        pair = np.prod(np.linalg.svd(signed + eta * far, compute_uv=False)[:, :2], axis=1)
        positive_minimum = np.linalg.svd(positive + eta * far, compute_uv=False)[:, -1]
        minimum = np.prod(diagonal, axis=1) * eta * (3 + eta**2) / pair
        records[str(separation)] = {
            "opposite_ratio": eta,
            "signed_ridge_mass_ev": [minimum.min(), minimum.max()],
            "positive_ridge_mass_ev": [positive_minimum.min(), positive_minimum.max()],
        }
    return records


def partition_metrics(separation, left_scales=(1., 1., 1.), right_scales=(1., 1., 1.)):
    """Exact integral diagnostics for independently chosen Gaussian widths, d=1."""
    left_widths = np.array(left_scales) / separation
    right_widths = np.array(right_scales) / separation
    images = 3 * np.arange(-4, 5)
    vertices = np.arange(3)
    midpoints = vertices + 0.5

    def integrand(y):
        x = y - vertices[:, None] - images
        log_gaussians = -x**2 / (4 * right_widths[:, None] ** 2)
        gaussians = np.exp(log_gaussians - log_gaussians.max())
        total = gaussians.sum()
        G = gaussians.sum(axis=1) / total
        derivative = (-x * gaussians / (2 * right_widths[:, None] ** 2)).sum(axis=1) / total
        Gprime = derivative - G * derivative.sum()
        x_left = y - midpoints[:, None] - images
        left = np.exp(-x_left**2 / (4 * left_widths[:, None] ** 2)).sum(axis=1)
        left /= 2 * np.sqrt(np.pi) * left_widths
        return np.stack((np.outer(G, G), np.outer(left, Gprime), np.outer(left, G) / 3))

    points = np.arange(0.25, 3, 0.25)
    (gram, derivative, phase), error = quad_vec(integrand, 0, 3, points=points,
                                               epsabs=1e-12, epsrel=1e-12)
    values, vectors = np.linalg.eigh(gram)
    whitening = (vectors * values**-0.5) @ vectors.T
    ridge, fluct = derivative @ whitening, phase @ whitening
    assert np.linalg.norm(derivative.sum(axis=1)) < 1e-13
    return {
        "opposite_at_ridge": derivative[(0, 1, 2), (2, 0, 1)].tolist(),
        "ridge_row_sum_max": np.abs(derivative.sum(axis=1)).max(),
        "gram_eigenvalues": values.tolist(),
        "gram_offdiag_01": gram[0, 1],
        "relative_trH_phase_squared_coefficient": np.linalg.norm(fluct)**2 / np.linalg.norm(ridge)**2,
        "quadrature_error": error,
    }


def combine(left, right):
    """Multiply Laurent matrices with exponents in (width factor, phase)."""
    result = {}
    for (k, j), array in left.items():
        for (l, m), other in right.items():
            key = (k + l, j + m)
            product = array @ other
            result[key] = result.get(key, 0) + product
    return result


def dagger(series):
    return {(k, -j): array.swapaxes(-1, -2) for (k, j), array in series.items()}


def trace_coefficients(series):
    """Return coefficients in cos(n * delta) and powers of kappa."""
    width_degree = max(k for k, _ in series)
    sample = next(iter(series.values()))
    coeff = np.zeros((len(sample), width_degree + 1, 4))
    for (k, j), array in series.items():
        trace = np.trace(array, axis1=-2, axis2=-1)
        if j % 3 or abs(j) > 9:
            assert not np.any(trace)
        else:
            coeff[:, k, abs(j) // 3] += trace
    return coeff


def graph_polynomials(diagonal, hopping, opposite, overlap_kinetic):
    """Build exact trace numerators for the specified Wilson graph."""
    mass = {
        (0, 0): diagonal[:, :, None] * IDENTITY,
        (0, 1): -hopping[:, :, None] * P,
        (2, -1): 3 * opposite[:, :, None] * (P @ P),
        (2, 2): -3 * opposite[:, :, None] * (P @ P),
    }
    adjugate = {(0, 0): IDENTITY}
    if overlap_kinetic:
        adjugate.update({
            (2, 0): -IDENTITY, (1, 1): -P, (1, -1): -P.T,
            (2, 2): P @ P, (2, -2): P.T @ P.T,
        })
    numerator = combine(combine(mass, adjugate), dagger(mass))
    return trace_coefficients(numerator), trace_coefficients(combine(numerator, numerator))


def phase_range_bound(series, kappa, overlap_kinetic, power):
    """Calculate range around theta=0 and certify monotonicity in cos(delta)."""
    coefficients = np.einsum("j,ijm->im", kappa**np.arange(series.shape[1]), series)
    d0 = 1 - 3 * kappa**2 if overlap_kinetic else 1.
    d1 = 2 * kappa**3 if overlap_kinetic else 0.
    denominator = Polynomial([d0, d1])
    # Sum-of-absolute-coefficients bounds the derivative remainder on [-1, 1].
    # These small degree polynomials use the fixed exact Chebyshev-to-monomial map.
    numerator_monomials = coefficients @ MONOMIALS
    first_derivative = coefficients @ DERIVATIVE_MONOMIALS
    sign_polynomial = np.pad(d0 * first_derivative, ((0, 0), (0, 1)))
    sign_polynomial[:, 1:] += d1 * first_derivative
    sign_polynomial -= power * d1 * numerator_monomials
    monotone = np.abs(sign_polynomial[:, 0]) > np.abs(sign_polynomial[:, 1:]).sum(axis=1)
    # Subtract endpoints without subtracting the dominant, constant trace.
    numerator_minus = coefficients @ np.array([1, -1, 1, -1])
    numerator_change = 2 * (coefficients[:, 1] + coefficients[:, 3])
    dminus, dplus = denominator(-1), denominator(1)
    stable_d_change = 2 * d1 * (1 if power == 1 else dplus + dminus)
    range_trace = (numerator_change - numerator_minus * stable_d_change / dminus**power) / dplus**power
    return np.abs(range_trace), monotone


def certify_width_monotonicity(series, overlap_kinetic, power, start):
    """Certify endpoint-range monotonicity and phase extremum on a full interval."""
    kmax = np.exp(-start**2 / 8)
    d0 = Polynomial([1, 0, -3]) if overlap_kinetic else Polynomial([1])
    d1 = Polynomial([0, 0, 0, 2]) if overlap_kinetic else Polynomial([0])
    low, high = d0 - d1, d0 + d1
    denominator = (low * high)**power
    for row in series:
        p = [Polynomial(column) for column in (row @ MONOMIALS).T]
        dp = [Polynomial(column) for column in (row @ DERIVATIVE_MONOMIALS).T]
        dp.append(Polynomial([0]))
        phase_sign = [d0 * dp[j] - power * d1 * p[j] for j in range(4)]
        for j in range(1, 4):
            phase_sign[j] += d1 * dp[j - 1]
        first_nonzero = np.flatnonzero(phase_sign[0].coef != 0)[0]
        leading = abs(phase_sign[0].coef[first_nonzero])
        remainder = sum(abs(value) * kmax**(k - first_nonzero)
                        for j, poly in enumerate(phase_sign) for k, value in enumerate(poly.coef)
                        if (j, k) != (0, first_nonzero))
        assert leading > remainder
        endpoint_difference = sum(p[j] for j in (1, 3)) * 2 * low**power
        endpoint_difference -= sum((-1)**j * p[j] for j in range(4)) * (high**power - low**power)
        slope = endpoint_difference.deriv() * denominator - endpoint_difference * denominator.deriv()
        sign = np.sign(phase_sign[0].coef[first_nonzero])
        first_nonzero = np.flatnonzero(slope.coef != 0)[0]
        remainder = sum(abs(value) * kmax**(k - first_nonzero)
                        for k, value in enumerate(slope.coef) if k > first_nonzero)
        assert sign * slope.coef[first_nonzero] > remainder


def conditional_bounds(diagonal, hopping, opposite, phase_here, kinetic):
    # Evaluate the ideal, tree-level neutrino thresholds in eV units.
    def eigenvalues(delta):
        phases = np.asarray(delta).reshape(-1, 1, 1)
        matrix = diagonal[:, :, None] * IDENTITY - np.exp(1j * phases / 3) * hopping[:, :, None] * P
        return np.maximum(np.linalg.eigvalsh(matrix @ matrix.swapaxes(-1, -2).conj()), 0.)

    current_masses2 = eigenvalues(phase_here - np.pi)
    vacuum_masses2 = eigenvalues([-np.pi])
    log_scale = np.sqrt(current_masses2[:, -1])

    def cw(values):
        return -np.sum(values**2 * np.log(np.maximum(values, 1e-100)), axis=1) / (16 * np.pi**2)

    height = cw(current_masses2) - cw(vacuum_masses2)
    budget = 1e-3 * height
    assert np.all(budget > 0)
    first, second = graph_polynomials(diagonal, hopping, opposite, kinetic)
    certify_width_monotonicity(first, kinetic, 1, start=5.)
    certify_width_monotonicity(second, kinetic, 2, start=7.)
    link_product = diagonal * hopping
    if kinetic:
        leading_first = -2 * link_product.sum(axis=1)
        leading_second = -4 * (link_product * np.roll(link_product, -2, axis=1)).sum(axis=1)
        assert np.allclose(first[:, 2, 1], leading_first, rtol=1e-14, atol=0)
        assert np.allclose(second[:, 1, 1], leading_second, rtol=1e-14, atol=0)
    else:
        loops = opposite * diagonal * np.roll(link_product, -2, axis=1)
        loops += opposite * hopping * np.roll(link_product, -1, axis=1)
        assert np.allclose(first[:, 4, 1], -18 * (opposite**2).sum(axis=1), rtol=1e-14, atol=0)
        assert np.allclose(second[:, 2, 1], 12 * loops.sum(axis=1), rtol=1e-14, atol=0)
    result = {}
    for cutoff in CUTOFFS:
        def ratios(separation, power):
            array = first if power == 1 else second
            kappa = np.exp(-separation**2 / 8)
            difference, monotone = phase_range_bound(array, kappa, kinetic, power)
            assert np.all(monotone)
            factor = (cutoff**2 / (16 * np.pi**2) if power == 1
                      else np.log((cutoff / log_scale)**2) / (64 * np.pi**2))
            return difference * factor / budget

        first_root = brentq(lambda t: ratios(t, 1).max() - 1, 5, 30, xtol=1e-12)
        second_root = brentq(lambda t: ratios(t, 2).max() - 1, 7, 30, xtol=1e-12)
        crossing = max(first_root, second_root)
        result[str(cutoff)] = {
            "quadratic_crossing": first_root,
            "log_crossing": second_root,
            "both_crossing": crossing,
            "ratios_at_both_crossing": [ratios(crossing, power).max() for power in (1, 2)],
            "max_ratios_at_8": [ratios(8, power).max() for power in (1, 2)],
            "max_ratios_at_17": [ratios(17, power).max() for power in (1, 2)],
        }
    return {"delta_cw_ev4": [height.min(), height.max()], "cutoffs": result}


def schwarzschild_phases(path):
    rows = json.loads(path.read_text())["cases"]
    return [row["theta0"] for row in rows for _ in row["flavor"]]


def joint_phases(path):
    data = json.loads(path.read_text())
    rows = [row["retained"] for row in data["rows"].values()]
    for group in ("alternate_gamma", "nearer_flat_unprofiled"):
        rows.extend(data.get(group, {}).values())
    return [row["cosmo"]["theta0"] for row in rows for _ in range(8)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schwarzschild_wave5", type=Path)
    parser.add_argument("schwarzschild_wave8", type=Path)
    parser.add_argument("joint_wave5", type=Path)
    parser.add_argument("joint_wave8", type=Path)
    args = parser.parse_args()
    phase_here, data = [], []
    for path, textures, phases in (
        (args.schwarzschild_wave5, schwarzschild_textures, schwarzschild_phases),
        (args.schwarzschild_wave8, schwarzschild_textures, schwarzschild_phases),
        (args.joint_wave5, joint_textures, joint_phases),
        (args.joint_wave8, joint_textures, joint_phases),
    ):
        data.extend(textures(path))
        phase_here.extend(phases(path))
    diagonal, hopping = np.asarray(data).transpose(1, 0, 2) * 1e-3
    ell, right = np.asarray([vertex_weights(u, y) for u, y in zip(diagonal, hopping)]).transpose(1, 0, 2)
    opposite = ell * np.roll(right, -2, axis=1)
    result = {
        "textures": len(data),
        "direct": direct_overlap_report(diagonal, hopping, opposite),
        "partition": {str(t): partition_metrics(t) for t in (8., 17., 32.)},
        "partition_unequal": partition_metrics(8., (0.9, 1., 1.1), (0.9, 1.05, 1.1)),
        "graph_orthogonal": conditional_bounds(diagonal, hopping, opposite, np.array(phase_here), False),
        "graph_gaussian_kinetic": conditional_bounds(diagonal, hopping, opposite, np.array(phase_here), True),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
