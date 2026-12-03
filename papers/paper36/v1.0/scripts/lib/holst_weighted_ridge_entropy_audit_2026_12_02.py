"""Reproduce the archived ridge-kernel and Meissner counting checks."""

import argparse
import json
from pathlib import Path

import mpmath as mp
import numpy as np


def schwarzschild_textures(path):
    rows = json.loads(path.read_text())["cases"]
    for row in rows:
        assert len(row["flavor"]) == 8
        for texture in row["flavor"]:
            yield texture["u_meV"], texture["y_meV"]


def joint_textures(path):
    archive = json.loads(path.read_text())
    rows = [row["retained"] for row in archive["rows"].values()]
    for group in ("alternate_gamma", "nearer_flat_unprofiled"):
        rows.extend(archive.get(group, {}).values())
    for row in rows:
        witnesses = row.get("eight_witnesses")
        if witnesses is None:
            witnesses = row["terrestrial"]["all_eight_phase_witnesses"]
        assert len(witnesses) == 8
        for witness in witnesses:
            entries = witness["positive_texture_entries_meV"]
            yield entries[:3], entries[3:]


def ridge_metrics(diagonal, hopping):
    diagonal, hopping = np.array(diagonal), np.array(hopping)
    assert np.all(diagonal > 0) and np.all(hopping > 0)
    ratios = diagonal / hopping
    q = np.array([1.0, ratios[0], ratios[0] * ratios[1]])
    ell = diagonal * q
    q /= np.linalg.norm(q)
    hop = np.zeros((3, 3))
    hop[(0, 1, 2), (1, 2, 0)] = hopping
    ridge = np.diag(diagonal) - hop
    left, singular, _ = np.linalg.svd(ridge)
    slope = -1j * (np.diag(diagonal) + hop) / 6
    projected = abs(left[:, -1].conj() @ slope @ q)
    determinant_slope = np.prod(diagonal) / np.prod(singular[:2])
    clock = np.exp(2j * np.pi * np.arange(3) / 3)
    shifted_kernels = q[:, None] * clock[:, None] ** np.arange(3)
    return {
        "product_error": abs(np.prod(ratios) - 1),
        "relative_null_error": np.linalg.norm(ridge @ q) / singular[0],
        "relative_hop_error": np.max(np.abs(ell / (np.roll(ell / diagonal, -1) * hopping) - 1)),
        "clock_min_singular": np.linalg.svd(shifted_kernels, compute_uv=False)[-1],
        "normalized_right_link_breaking": np.linalg.norm(slope @ q) / singular[0],
        "relative_projected_slope_error": abs(projected / determinant_slope - 1),
    }


def ridge_report(textures):
    rows = [ridge_metrics(*texture) for texture in textures]
    ranges = {key: [min(row[key] for row in rows), max(row[key] for row in rows)] for key in rows[0]}
    assert all(ranges[key][1] < 1e-7 for key in ranges if key.endswith("error"))
    assert ranges["clock_min_singular"][0] > 0
    assert ranges["normalized_right_link_breaking"][0] > 0
    return {"textures": len(rows), "ranges": ranges}


def entropy_report():
    mp.mp.dps = 76
    count = 240
    spins = [mp.sqrt(k * (k + 2)) for k in range(1, count + 1)]

    def f(gamma):
        return 2 * mp.fsum(mp.exp(-mp.pi * gamma * spin) for spin in spins) - 1

    def tail_bound(gamma):
        ratio = mp.exp(-mp.pi * gamma)
        return 2 * ratio ** (count + 1) / (1 - ratio)

    gamma = mp.findroot(f, (mp.mpf("0.23"), mp.mpf("0.24")))
    lower = gamma - mp.mpf("1e-70")
    upper = gamma + mp.mpf("1e-70")
    assert f(lower) > 0 and f(upper) + tail_bound(upper) < 0
    area_entropy = mp.mpf(1000)
    exact_width = 1 / (area_entropy - 1)
    assert mp.almosteq(mp.exp(-area_entropy * exact_width / (1 + exact_width)), 1 / mp.e)
    return {
        "gamma_M": mp.nstr(gamma, 55),
        "theta_for_gamma_M": mp.nstr(mp.asinh(1 / gamma), 40),
        "theta_for_rival_gamma": mp.nstr(mp.asinh(1 / mp.mpf("0.274067")), 40),
        "root_tail_bound": mp.nstr(tail_bound(lower), 10),
        "finite_area_one_efold_example": mp.nstr(exact_width, 16),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schwarzschild_wave5", type=Path)
    parser.add_argument("schwarzschild_wave8", type=Path)
    parser.add_argument("joint_wave5", type=Path)
    parser.add_argument("joint_wave8", type=Path)
    args = parser.parse_args()
    result = {
        "schwarzschild_wave5": ridge_report(schwarzschild_textures(args.schwarzschild_wave5)),
        "schwarzschild_wave8": ridge_report(schwarzschild_textures(args.schwarzschild_wave8)),
        "joint_wave5": ridge_report(joint_textures(args.joint_wave5)),
        "joint_wave8": ridge_report(joint_textures(args.joint_wave8)),
        "entropy": entropy_report(),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
