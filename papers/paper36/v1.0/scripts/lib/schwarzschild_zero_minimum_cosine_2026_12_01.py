"""Einstein–cosine expansion and exact-phase turnaround in H0 units.

The optionally prescribed decay rate transfers scalar kinetic work to a
separate radiation fluid starting at a=1. It is a phenomenological control.
"""

import json

import numpy as np
from numba import njit
from scipy.integrate import quad, solve_ivp
from scipy.optimize import brentq

from schwarzschild_cosine_core_containment_2026_12_01 import (
    A_INIT, A_LAST_SCATTER, C, G, GYR, H0, OMEGA_RADIATION,
)


K = 0.002
DUST = 0.308
R0 = C / (H0 * np.sqrt(K))
M_UNIT = C**2 * R0 / (2 * G)


def present():
    def trial(top):
        def rhs(n, state):
            x, v, _ = state
            inv_a = np.exp(-n)
            h = np.sqrt(DUST * inv_a**3 + OMEGA_RADIATION * inv_a**4
                        - K * inv_a**2 + v*v/6 + top*np.sin(x/2)**2)
            return v/h, -3*v - 1.5*top*np.sin(x)/h, np.sqrt(K)*inv_a/h

        sol = solve_ivp(rhs, (np.log(A_INIT), 0), (2.4, 0, 0), dense_output=True,
                        method="DOP853", rtol=3.e-13, atol=1.e-14)
        assert sol.success
        return sol

    def shoot(top):
        x, v, _ = trial(top).y[:, -1]
        return DUST + OMEGA_RADIATION - K + v*v/6 + top*np.sin(x/2)**2 - 1

    top = brentq(shoot, .7, 1., xtol=1.e-14)
    sol = trial(top)
    x, v, chi = sol.y[:, -1]
    return top, x, v, chi - sol.sol(np.log(A_LAST_SCATTER))[2], chi


@njit
def phase_rhs(q, top, omega, gamma):
    # S=a^3 rho_phi, p=a^(3/2) H/H0, L=log(a), D=a^4 rho_rad.
    # Y=sqrt(S) sin(theta)=sqrt(top)*a^(3/2)*sin(x/2),
    # Z=sqrt(S) cos(theta)=a^(3/2)*x_dot/sqrt(6).
    L, p, S, theta, D, _ = q
    inv_a = np.exp(-L)
    decay = np.sqrt(inv_a) * inv_a
    h = p * decay
    sine = np.sin(theta)
    harmonic = np.sqrt(1 - S / top * decay**2 * sine**2)
    co = np.cos(2 * theta)
    transfer = gamma * S * (1 + co)
    return np.array([h, -.5 * decay * (K / inv_a + D * inv_a + 3 * S * co),
                     -3 * h * S * co - transfer,
                     omega * harmonic + (1.5*h + .5*gamma)*np.sin(2*theta),
                     transfer / inv_a, np.sqrt(K) * inv_a])


@njit
def advance(q, step, top, omega, gamma):
    k1 = phase_rhs(q, top, omega, gamma)
    k2 = phase_rhs(q + step/2*k1, top, omega, gamma)
    k3 = phase_rhs(q + step/2*k2, top, omega, gamma)
    k4 = phase_rhs(q + step*k3, top, omega, gamma)
    return q + step/6*(k1 + 2*k2 + 2*k3 + k4)


@njit
def main_phase(q, top, omega, gamma, step):
    defect = 0.
    # Maximum equatorial mass in units M_UNIT/K. A pressure-work extremum
    # occurs where the pressure changes sign. The two resolutions audit the
    # sampled maximum alongside the late turn.
    peak_a = np.exp(q[0])
    max_mass = DUST + q[4]/peak_a + q[2]
    for i in range(int(3.e6 / step)):
        new = advance(q, step, top, omega, gamma)
        a = np.exp(new[0])
        mass = DUST + new[4]/a + new[2]
        if mass > max_mass:
            max_mass, peak_a = mass, a
        if i % 512 == 0 or new[1] <= 0 or (gamma > 0 and new[2] < 1.e-14):
            defect = max(defect, abs(new[1]**2 + K*a - mass))
        if new[1] <= 0:
            left, right = 0., step
            for _ in range(38):
                mid = (left + right)/2
                if advance(q, mid, top, omega, gamma)[1] > 0:
                    left = mid
                else:
                    right = mid
            mid = (left + right)/2
            return advance(q, mid, top, omega, gamma), i*step + mid, max_mass, peak_a, defect
        q = new
    raise ValueError("turn or radiation handoff outside integration interval")


def dust_radiation_turn(a, radiation):
    disc = np.sqrt(DUST**2 + 4*K*radiation)
    turn = (DUST + disc)/(2*K)
    lower = -radiation/(K*turn)
    # Substitution a=A_-+(A_+-A_-)*sin(theta)^2 removes the turn singularity.
    angle = np.arcsin(np.sqrt(np.clip((a - lower)/(turn - lower), 0, 1)))
    time = 2/np.sqrt(K)*quad(lambda x: lower + (turn - lower)*np.sin(x)**2,
                             angle, np.pi/2)[0]
    return turn, time, np.pi - 2*angle


def run(gamma, step, data):
    top, x, v, chi_cmb, chi_initial_today = data
    y, z = np.sqrt(top)*np.sin(x/2), v/np.sqrt(6)
    q = np.array([0., 1., y*y + z*z, np.arctan2(y, z), OMEGA_RADIATION, 0.])
    omega = np.sqrt(1.5*top)

    def scalar_gone(_, q):
        return q[2] - 1.e-14

    scalar_gone.direction = -1
    scalar_gone.terminal = True

    def pressure(_, q):
        return q[4]*np.exp(-q[0])/3 + q[2]*np.cos(2*q[3])

    early = solve_ivp(lambda t, q: phase_rhs(q, top, omega, gamma), (0., 800.), q,
                      method="DOP853", rtol=3.e-13, atol=1.e-15, max_step=.2,
                      events=(scalar_gone, pressure), dense_output=True)
    assert early.success
    elapsed = early.t[-1]
    state = early.y[:, -1]
    candidates = np.vstack((q, state, early.y_events[1]))

    def mass(q):
        return DUST + q[4]*np.exp(-q[0]) + q[2]

    sample = max(candidates, key=mass)
    peak, peak_a = mass(sample), np.exp(sample[0])
    defect = np.max(np.abs(early.y[1]**2 + K*np.exp(early.y[0]) - mass(early.y)))
    handoff = gamma > 0
    wkb_check = None
    if handoff:
        assert len(early.t_events[0]) == 1
    else:
        phase_start = state[3] - 2*np.pi
        cycle_start = brentq(lambda t: early.sol(t)[3] - phase_start, 790., elapsed)
        cycle_w = quad(lambda t: np.cos(2*early.sol(t)[3]), cycle_start, elapsed)[0]
        inv_a = np.exp(-state[0])
        wkb_check = dict(a=1/inv_a, H_over_small_amplitude_frequency=(state[1]*inv_a**1.5/omega),
                         angle_envelope=2*np.arcsin(np.sqrt(state[2]*inv_a**3/top)),
                         average_w_phi=cycle_w/(elapsed - cycle_start))
        state, additional, late_peak, late_peak_a, late_defect = main_phase(
            state, top, omega, gamma, step)
        elapsed += additional
        if late_peak > peak:
            peak, peak_a = late_peak, late_peak_a
        defect = max(defect, late_defect)

    a, phase, radiation = np.exp(state[0]), state[3], state[4]
    delta_chi = state[5]
    S = state[2]
    if handoff:
        a_turn, extra, angle = dust_radiation_turn(a, radiation)
        elapsed += extra
        delta_chi += angle
        hdot_turn = K/a_turn**2 - 1.5*DUST/a_turn**3 - 2*radiation/a_turn**4
    else:
        a_turn = a
        hdot_turn = (K*a - 1.5*DUST - 2*radiation/a
                     - 3*S*np.cos(phase)**2)/a**3
        # Track five periods beyond the first root to detect an immediate
        # oscillation-induced recrossing of zero.
        follow = solve_ivp(lambda t, q: phase_rhs(q, top, omega, gamma),
                           (0., 10*np.pi/omega), state, method="DOP853",
                           rtol=3.e-13, atol=1.e-15, max_step=.04)
        assert np.max(follow.y[1, 1:]) < 0.
    p_today = z*z - y*y + OMEGA_RADIATION/3
    return dict(gamma=gamma, step=step, top=top, x_today=x, xdot_today=v,
                w_phi_today=(z*z - y*y)/(z*z + y*y), q_today=(1 + K + 3*p_today)/2,
                a_turn=a_turn, turn_from_today_Gyr=elapsed/(H0*GYR),
                R0_Gly=R0/(C*GYR), R_turn_Gly=R0*a_turn/(C*GYR),
                M_turn_kg=M_UNIT*a_turn, M_peak_future_kg=M_UNIT*peak/K,
                a_peak_sampled=peak_a, hdot_turn=hdot_turn,
                chi_cmb=chi_cmb, delta_chi_today_turn=delta_chi,
                delta_chi_initial_turn=chi_initial_today + delta_chi,
                wkb_check=wkb_check,
                a_handoff=a if handoff else None, scalar_action_endpoint=S,
                radiation_action_endpoint=radiation, scaled_constraint_defect=defect)


if __name__ == "__main__":
    initial = present()
    result = [run(gamma, step, initial) for gamma in (0., .5, 1., 2.) for step in (.12, .06)]
    print(json.dumps(result, indent=2, allow_nan=False))
