"""Verify the local Cartan reduction and the archived birth flavor test."""

import argparse
import json
from itertools import combinations, product
from pathlib import Path

import numpy as np
import sympy as sp


def cartan():
    indices = range(4)
    metric = (-1, 1, 1, 1)
    h, alpha, m2 = sp.symbols("h alpha M_Pl_squared", real=True)
    gradient = sp.symbols("w:4", real=True)
    current = sp.symbols("j:4", real=True)
    pairs = tuple(combinations(indices, 2))
    keys = tuple(product(indices, pairs))
    components = sp.symbols("K:24")
    variables = dict(zip(keys, components))

    def contortion(mu, a, b):
        if a < b:
            return variables[mu, (a, b)]
        if a > b:
            return -variables[mu, (b, a)]
        return 0

    def curvature(a, b, mu, nu):
        return sum(
            metric[c] * (contortion(mu, a, c) * contortion(nu, c, b)
                         - contortion(nu, a, c) * contortion(mu, c, b))
            for c in indices
        )

    def torsion(a, b, c):
        return contortion(b, a, c) - contortion(c, a, b)

    trace = [sum(metric[a] * torsion(a, a, mu) for a in indices) for mu in indices]
    axial = [
        sum(sp.LeviCivita(mu, a, b, c) * metric[a] * metric[b] * metric[c]
            * torsion(a, b, c) for a, b, c in product(indices, repeat=3))
        for mu in indices
    ]

    def dot(left, right):
        return sum(sign * lhs * rhs for sign, lhs, rhs in zip(metric, left, right))

    # Local frame with lower internal contortion indices and eps_0123 = +1.
    # The Holst term is +h e^a wedge e^b wedge R_ab.
    raw = sum(metric[a] * metric[b] * curvature(a, b, a, b)
              for a, b in product(indices, repeat=2))
    for a, b, c, d in product(indices, repeat=4):
        epsilon = sp.LeviCivita(a, b, c, d)
        if epsilon:
            raw += epsilon * (h * curvature(c, d, a, b) / 2
                              - gradient[a] * contortion(b, c, d))

    # w = d(h - n). The additional LC divergence term -(d alpha).J/2
    # is independent of contortion and enters after stationary elimination.
    lagrangian = raw + dot(axial, current) / (4 * m2) + alpha * dot(trace, current) / m2
    equations = [sp.diff(lagrangian, component) for component in components]
    hessian, _ = sp.linear_eq_to_matrix(equations, components)
    determinant = sp.factor(hessian.det(method="domain-ge"))
    assert determinant == 2**32 * (1 + h**2)**12

    solved_axial = [
        6 * (p - (1 + h * alpha) * j / (2 * m2)) / (1 + h**2)
        for p, j in zip(gradient, current)
    ]
    solved_trace = [h * a / 4 + 3 * alpha * j / (4 * m2)
                    for a, j in zip(solved_axial, current)]
    solution = {}
    for (mu, (a, b)), key in variables.items():
        vector = (int(mu == a) * metric[a] * solved_trace[b]
                  - int(mu == b) * metric[b] * solved_trace[a]) / 3
        axial_part = -sum(sp.LeviCivita(mu, a, b, d) * metric[d] * solved_axial[d]
                          for d in indices) / 12
        solution[key] = vector + axial_part

    residuals = [sp.cancel(eq.subs(solution, simultaneous=True)) for eq in equations]
    assert residuals == [0] * 24
    contact = 1 - (alpha - h)**2 / (1 + h**2)
    bulk = (-sp.Rational(3, 2) * dot(gradient, gradient) / (1 + h**2)
            + sp.Rational(3, 2) * (1 + h * alpha) * dot(gradient, current)
            / (m2 * (1 + h**2))
            - sp.Rational(3, 8) * contact * dot(current, current) / m2**2)
    assert sp.cancel(lagrangian.subs(solution, simultaneous=True) - bulk) == 0

    rng = np.random.default_rng(618)
    arguments = (h, alpha, m2, *gradient, *current)
    evaluate_k = sp.lambdify(arguments, list(solution.values()), "numpy")
    evaluate_eq = sp.lambdify((*arguments, *components), equations, "numpy")
    maximum = 0.
    for _ in range(64):
        sample = (*rng.uniform(-6, 6, 2), rng.uniform(.5, 2), *rng.normal(size=8))
        maximum = max(maximum, np.max(np.abs(evaluate_eq(*sample, *evaluate_k(*sample)))))
    return dict(determinant=str(determinant), symbolic_zeros=len(residuals),
                maximum_absolute_residual=maximum)


def logs_and_modes(branch, theta):
    matrix = np.diag(branch["u_meV"]).astype(complex)
    matrix[(0, 1, 2), (1, 2, 0)] = branch["y_meV"] * np.array([1., 1., np.exp(1j * theta)])
    values, vectors = np.linalg.eigh(matrix @ matrix.conj().T)
    logs = np.log(values)
    logs -= np.mean(logs)
    return (vectors * logs) @ vectors.conj().T, vectors


def common_involution(logs, antiunitary=False):
    identity = np.eye(3)
    matrices = [
        np.kron(identity, x) + np.kron((x.conj() if antiunitary else x).T, identity)
        for x in logs
    ]
    return np.linalg.svd(np.vstack(matrices), compute_uv=False)[-1]


def schwarzschild_rows(path):
    record = json.loads(path.read_text())
    rows = record["cases"]
    for row in rows:
        row["angles"] = {
            "supplied": (.307, .02203, .572),
            "no_SK": (.307, .02203, .572),
            "with_SK": (.307, .02224, .454),
        }[row["set"]]
    return rows


def joint_rows(path):
    record = json.loads(path.read_text())
    rows = {name: cell["retained"] for name, cell in record["rows"].items()}
    for group in ("alternate_gamma", "nearer_flat_unprofiled"):
        rows.update({f"{group}|{name}": cell for name, cell in record[group].items()})
    for name, cell in rows.items():
        cosmo = cell["cosmo"]
        terrestrial = cell["terrestrial"]
        flavors = []
        for witness in terrestrial["all_eight_phase_witnesses"]:
            entries = witness["positive_texture_entries_meV"]
            flavors.append(dict(u_meV=entries[:3], y_meV=entries[3:],
                                delta_deg=witness["delta_deg"]))
        yield dict(set=name, kappa=abs(cosmo["Omega_k"]), gamma=cosmo["gamma"],
                   theta_i=cosmo["theta_i"], theta0=cosmo["theta0"],
                   angles=terrestrial["lab"][:3], flavor=flavors)


def spectrum_checks(rows):
    results = []
    for row in rows:
        assert len(row["flavor"]) == 8
        angles = row["angles"]
        scale = []
        data = []
        for branch in row["flavor"]:
            birth, birth_vectors = logs_and_modes(branch, row["theta_i"])
            today, today_vectors = logs_and_modes(branch, row["theta0"])
            c12, _, c23 = np.sqrt(1 - np.array(angles))
            s12, s13, s23 = np.sqrt(angles)
            expected_tau = abs(-c12 * s23 - s12 * c23 * s13
                               * np.exp(1j * np.deg2rad(branch["delta_deg"])))
            assert abs(abs(today_vectors[2, 1]) - expected_tau) < 1.e-10
            u_minus, u_middle, u_plus = birth_vectors.T
            swap = np.column_stack((u_plus, u_middle, u_minus))
            reverse_basis = swap @ birth_vectors.conj().T
            conjugate_basis = swap @ birth_vectors.T
            scale.append(birth)
            rotation_error = None
            if "alpha_deg" in branch:
                alpha = np.deg2rad(branch["alpha_deg"])
                c, s = np.cos(alpha), np.sin(alpha)
                rotation = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
                rotation_error = abs(abs((rotation @ today_vectors)[2, 1])
                                     - abs(today_vectors[2, 1]))
            data.append(dict(
                delta_deg=branch["delta_deg"], birth_middle=np.abs(u_middle).tolist(),
                today_middle=np.abs(today_vectors[:, 1]).tolist(),
                tau_today_rotation_error=rotation_error,
                tau_today_PDG_error=abs(abs(today_vectors[2, 1]) - expected_tau),
                max_birth_log_diagonal=float(np.max(np.abs(np.diag(birth)))),
                birth_middle_log=float(np.linalg.eigvalsh(birth)[1]),
                today_middle_log=float(np.linalg.eigvalsh(today)[1]),
                explicit_unitary_residual=float(np.linalg.norm(
                    birth @ reverse_basis + reverse_basis @ birth)),
                explicit_antiunitary_residual=float(np.linalg.norm(
                    birth @ conjugate_basis + conjugate_basis @ birth.conj())),
            ))
        results.append(dict(set=row["set"], gamma=row["gamma"], kappa=row["kappa"],
                            common_unitary_min_singular=float(common_involution(scale)),
                            common_antiunitary_min_singular=float(common_involution(scale, True)),
                            branches=data))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wave5_record", type=Path)
    parser.add_argument("--joint-results", type=Path)
    args = parser.parse_args()
    output = dict(cartan=cartan(), spectra=spectrum_checks(schwarzschild_rows(args.wave5_record)))
    if args.joint_results:
        output["joint_spectra"] = spectrum_checks(joint_rows(args.joint_results))
    print(json.dumps(output, indent=2))
