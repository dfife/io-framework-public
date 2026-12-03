"""Closed Einstein cosine core and independent trapped-vacuum ray control.

The two integrations are local benchmarks. They share no junction or clock.
Use x = phi/f, H0*t as time, and rho_crit,0 as the energy density unit.
"""

import argparse
import json

import numpy as np
from scipy.integrate import quad, solve_ivp
from scipy.optimize import brentq


C = 299792458.0
G = 6.67430e-11
MPC = 3.085677581491367e22
GYR = 1.e9 * 31557600
H0 = 68.e3 / MPC
KAPPA = 0.001
OMEGA_DUST = 0.310
# Photon density at 2.7255 K, with a massless-neutrino comparator.
OMEGA_RADIATION = 2.469e-5 * (1 + 0.2271073 * 3.046) / 0.68**2
A_INIT = 1.e-4
A_LAST_SCATTER = 1 / 1101
F_OVER_MPL = 1.0
V_MIN = -0.1
R0 = C / H0 / np.sqrt(KAPPA)
MASS_UNIT = C**2 * R0 / (2 * G)
KINETIC_FACTOR = F_OVER_MPL**2 / 6


def core(v_top, radiation, tol):
    v1 = (v_top - V_MIN) / 2

    def stress(a, x, dx):
        dust = OMEGA_DUST / a**3
        rad = radiation / a**4
        potential = V_MIN + v1 * (1 + np.cos(x))
        kinetic = KINETIC_FACTOR * dx**2
        return dust, rad, potential, kinetic

    def force(x):
        return 3 * v1 * np.sin(x) / F_OVER_MPL**2

    def expand(log_a, state):
        a = np.exp(log_a)
        x, dx, _ = state
        h = np.sqrt(sum(stress(a, x, dx)) - KAPPA / a**2)
        return np.array([dx, force(x) - 3 * h * dx, np.sqrt(KAPPA) / a]) / h

    before = solve_ivp(expand, (np.log(A_INIT), 0.), (0.30, 0., 0.),
                       method="DOP853", rtol=tol, atol=tol / 30, dense_output=True)
    assert before.success
    today = before.y[:, -1]
    return stress, force, before, today, v1


def run(radiation=OMEGA_RADIATION, tol=2.e-12):
    def normalization(v_top):
        stress, _, _, (x, dx, _), _ = core(v_top, radiation, tol)
        return sum(stress(1., x, dx)) - KAPPA - 1

    v_top = brentq(normalization, 0.65, 0.8, xtol=2.e-14)
    stress, force, before, (x0, dx0, chi0), v1 = core(v_top, radiation, tol)
    _, r0, v0, k0 = stress(1., x0, dx0)

    def evolve(_, state):
        a, h, x, dx, _ = state
        matter, rad, _, kinetic = stress(a, x, dx)
        dh = KAPPA / a**2 - 1.5 * (matter + 4 * rad / 3 + 2 * kinetic)
        return a * h, dh, dx, force(x) - 3 * h * dx, np.sqrt(KAPPA) / a

    def turnover(_, state):
        return state[1]

    turnover.direction = -1
    turnover.terminal = True

    def zero_pressure(_, state):
        a, _, x, dx, _ = state
        _, rad, potential, kinetic = stress(a, x, dx)
        return rad / 3 + kinetic - potential

    def dec_margin(_, state):
        a, _, x, dx, _ = state
        matter, rad, potential, _ = stress(a, x, dx)
        return matter + 2 * rad / 3 + 2 * potential

    evolution = solve_ivp(evolve, (0., 20.), (1., 1., x0, dx0, chi0),
                          method="DOP853", rtol=tol, atol=tol / 30, max_step=0.05,
                          dense_output=True, events=(turnover, zero_pressure, dec_margin))
    assert evolution.success and len(evolution.t_events[0]) == 1
    t_turn = evolution.t_events[0][0]
    a_turn, _, x_turn, dx_turn, chi_turn = evolution.y_events[0][0]
    dust, rad, potential, kinetic = stress(a_turn, x_turn, dx_turn)
    pressure = kinetic - potential + rad / 3
    density = KAPPA / a_turn**2

    time_grid = np.linspace(0., t_turn, 4097)
    a, h, x, dx, _ = evolution.sol(time_grid)
    friedmann_defect = h**2 + KAPPA / a**2 - sum(stress(a, x, dx))

    def mass(a, h):
        return MASS_UNIT * a * (1 + (a * h)**2 / KAPPA)

    mass_candidates = np.vstack((evolution.y[:, 0], evolution.y[:, -1],
                                  evolution.y_events[1]))
    peak = max(mass_candidates, key=lambda row: mass(*row[:2]))
    chi_cmb = chi0 - before.sol(np.log(A_LAST_SCATTER))[-1]
    a_i = A_INIT
    initial_stress = stress(a_i, 0.30, 0.)
    e_i = sum(initial_stress)
    m_i = MASS_UNIT * a_i**3 * e_i / KAPPA
    past_mass_upper = MASS_UNIT / KAPPA * (
        OMEGA_DUST + radiation / A_INIT + initial_stress[2]
    )  # E_phi decreases, and a^3 <= 1 on the pre-today expansion.
    peak_mass = mass(*peak[:2])
    assert past_mass_upper < peak_mass
    # A vacuum scalar needs V=V_x=0. Display the derivative at the root
    # of V=0 in (0, pi).
    x_zero = np.arccos(-V_MIN / v1 - 1)
    seam_at_r0 = vacuum_ray(MASS_UNIT / peak_mass)
    rs_light_Gyr = 2 * G * peak_mass / (C**3 * GYR)
    return {
        "omega_r": radiation,
        "V_top": v_top,
        "w_phi_today": (k0 - v0) / (k0 + v0),
        "q_today": 0.5 * (OMEGA_DUST + 2 * r0 + 4 * k0 - 2 * v0),
        "R0_Gly": R0 / (C * GYR),
        "a_turn": a_turn,
        "R_turn_Gly": a_turn * R0 / (C * GYR),
        "turn_from_today_Gyr": t_turn / (H0 * GYR),
        "turn_a_ddot_over_a_H0_sq": evolve(t_turn, evolution.y_events[0][0])[1],
        "turn_energy": {"dust": dust, "radiation": rad, "potential": potential,
                        "kinetic": kinetic, "density": density, "pressure": pressure,
                        "rho_minus_p": dust + 2 * rad / 3 + 2 * potential},
        "DEC_zeroes_from_today_Gyr": (evolution.t_events[2] / (H0 * GYR)).tolist(),
        "DEC_zeroes_a": evolution.y_events[2][:, 0].tolist(),
        "a_future_mass_peak": peak[0],
        "mass_kg_today_equator": mass(1., 1.),
        "mass_kg_initial_equator": m_i,
        "mass_kg_present_dust_equator": MASS_UNIT * OMEGA_DUST / KAPPA,
        "mass_kg_pre_today_equator_upper_bound": past_mass_upper,
        "mass_kg_future_equator_peak": peak_mass,
        "mass_kg_at_turn_equator": MASS_UNIT * a_turn,
        "r_turn_over_rs_at_peak_mass": MASS_UNIT * a_turn / peak_mass,
        "V_x_at_zero": -v1 * np.sin(x_zero),
        "vacuum_at_r0_and_peak_mass": {
            **seam_at_r0,
            "timelike_proper_time_ceiling_Gyr": (
                seam_at_r0["timelike_proper_time_ceiling_over_rs"] * rs_light_Gyr
            ),
        },
        "chi_cmb_today": chi_cmb,
        "delta_chi_today_turn": chi_turn - chi0,
        "delta_chi_initial_turn": chi_turn,
        "sampled_max_Friedmann_defect": np.max(np.abs(friedmann_defect)),
    }


def vacuum_ray(radius):
    # The outgoing radial null equation in advanced EF time, inverted to avoid
    # its divergent dr/dv at the singular endpoint. The ingoing family is v=const.
    def dv_dr(x):
        return 2 * x / (x - 1)

    numeric = quad(dv_dr, radius, 0., epsabs=1.e-14)[0]
    analytic = -2 * (radius + np.log1p(-radius))
    # With x = radius * y^2 the proper-time quadrature stays well conditioned
    # even for an extremely small x and at the center endpoint.
    proper_integral = quad(lambda y: y**2 / np.sqrt(1 - radius * y**2),
                           0., 1., epsabs=1.e-14)[0]
    maximum_tau = 2 * radius**1.5 * proper_integral
    assert abs(numeric - analytic) < 1.e-13
    return {"r_over_rs": radius, "outgoing_delta_v_over_rs": numeric,
            "timelike_proper_time_ceiling_over_rs": maximum_tau}


def path5_ray():
    """Outgoing ray on the exact ingoing pulse of the prior one-slice witness."""
    from schwarzschild_post_equator_vaidya_2026_12_01 import (
        PULSE_END, PULSE_START, run as path5_slice, step,
    )

    slice_data = path5_slice()
    seed = slice_data["seed_mass"]

    def mass(x):
        return seed + (1 - seed) * step((PULSE_START - x) / (PULSE_START - PULSE_END))[0]

    def radius_on_slice(_, state):
        x = state[0]
        return [1 - np.sqrt(mass(x) / x)]

    def pulse_end(_, state):
        return state[0] - PULSE_END

    pulse_end.terminal = True
    pulse = solve_ivp(radius_on_slice, (0., 0.02), [PULSE_START],
                      method="DOP853", rtol=2.e-13, atol=2.e-15,
                      max_step=1.e-4, events=pulse_end, dense_output=True)
    assert pulse.success and len(pulse.t_events[0]) == 1
    end = pulse.t_events[0][0]
    assert abs(end - slice_data["pulse_advanced_time_span"]) < 1.e-12

    def outgoing(v, state):
        # Integrate squared radius so the derivative is finite at the endpoint.
        return [np.sqrt(max(0., state[0])) - mass(pulse.sol(min(v, end))[0])]

    def zero_radius(_, state):
        return state[0]

    zero_radius.terminal = True
    ray = solve_ivp(outgoing, (0., 0.1), [PULSE_START**2], method="DOP853",
                    rtol=2.e-12, atol=2.e-16, max_step=1.e-4, events=zero_radius)
    assert ray.success and len(ray.t_events[0]) == 1
    arrival = ray.t_events[0][0]
    seed_cap = seed * vacuum_ray(PULSE_START / seed)["outgoing_delta_v_over_rs"]
    assert vacuum_ray(PULSE_START)["outgoing_delta_v_over_rs"] < arrival < seed_cap
    return {"pulse_delta_v_over_rs": end, "initial_r_over_rs": PULSE_START,
            "outgoing_singularity_delta_v_over_rs": arrival,
            "constant_seed_latest_delta_v_over_rs": seed_cap,
            "initial_slice_constraint_defect": slice_data["max_constraint_residual"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path5", action="store_true", help="Also rerun the prior Vaidya slice and rays")
    args = parser.parse_args()
    results = {"core": run(), "tighter": run(tol=3.e-13),
               "radiation_omitted_control": run(radiation=0.),
               "vacuum_ray_controls": [vacuum_ray(r) for r in (0.04, 0.5, 0.9)]}
    if args.path5:
        results["separate_path5_ray"] = path5_ray()
    print(json.dumps(results, indent=2, allow_nan=False))
