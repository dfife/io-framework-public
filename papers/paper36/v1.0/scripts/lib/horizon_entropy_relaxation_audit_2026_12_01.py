"""Closed-FLRW apparent-horizon entropy and conservative two-field cooling.

The homogeneous calculation uses an effective LQC early expansion and
Einstein late-time controls. The late collar is a Cauchy-slice witness.
Physical densities in the early calculation are in unreduced Planck units.
"""

import json
from math import asinh, exp, expm1, log, pi, sqrt

import numpy as np
from scipy.constants import G, c, hbar, elementary_charge, Boltzmann, parsec
from scipy.integrate import quad, solve_ivp
from scipy.optimize import brentq

from schwarzschild_holst_scalar_collar_2026_12_01 import F_HOLST, GAMMA_ENTROPY, shape
from schwarzschild_post_equator_vaidya_2026_12_01 import step
from schwarzschild_zero_cosine_collar_slice_2026_12_01 import (
    CORE_EDGE, FIELD_EDGE, MOMENTUM_EDGE, run as collar_slice,
)


H0 = 68_000/(1.e6*parsec)
PLANCK_TIME = sqrt(G*hbar/c**5)
PLANCK_ENERGY_EV = sqrt(hbar*c**5/G)/elementary_charge
PLANCK_DENSITY = c**7/(hbar*G**2)
DENSITY_DE = 5.25e-10
DENSITY_BBN = pi*pi/30*10.75*(1.e6/PLANCK_ENERGY_EV)**4
CRITICAL_TODAY = 3*H0*H0*c*c/(8*pi*G)
KAPPA = .002
DUST = .308
RAD = 9.17e-5


def bleed_off():
    age = 4.35e17
    duration = (age-PLANCK_TIME)/PLANCK_TIME
    ratio = (1.-PLANCK_TIME)/(age-PLANCK_TIME)
    target_density = .69*CRITICAL_TODAY/PLANCK_DENSITY
    target = -log(target_density)

    def log_alpha(k):
        return k*target+log(-expm1(-k*target))-log(k*duration)

    def log_drop_ratio(k):
        return -log(ratio + (1-ratio)*exp(-k*target))/k

    def effective_w(k):
        return -1 - expm1(-k*target)/(3*H0*(age-PLANCK_TIME)*k)

    def row(k):
        rad_ratio = exp(log_drop_ratio(k))*target_density/DENSITY_BBN
        return dict(p=k+1, log10_alpha=log_alpha(k)/log(10), w_today=effective_w(k),
                    BBN_fraction=rad_ratio/(1+rad_ratio), BBN_to_radiation=rad_ratio)

    k_bbn = brentq(lambda k: row(k)["BBN_fraction"]-.05, .1, 3.)
    k_w = brentq(lambda k: effective_w(k)+.8, .1, 3.)
    return dict(log_density_ratio=target, H0_t0=H0*age, p_BBN_min=1+k_bbn,
                p_w_min=1+k_w, at_p1p5=row(.5), at_p3=row(2.),
                alpha_at_w_boundary_log10=row(k_w)["log10_alpha"],
                order_one_alpha_p_range=[
                    1+brentq(lambda k: log_alpha(k)-log(alpha), .1,.9)
                    for alpha in (.1, 10.)
                ])


def horizon_history(model):
    f = F_HOLST
    initial_angle = asinh(1/GAMMA_ENTROPY)
    early = -log(1.e4)

    def solve(top, tol):
        def at(a, theta, velocity):
            value, slope = shape(theta, model)
            potential = top*value
            kinetic = f*f*velocity*velocity/6
            radiation = RAD/a**4
            density = DUST/a**3+radiation+kinetic+potential
            pressure = radiation/3+kinetic-potential
            return density, pressure, top*slope

        def deriv(loga, state):
            theta, velocity = state
            a = exp(loga)
            density, _, gradient = at(a, theta, velocity)
            h = sqrt(density-KAPPA/a**2)
            return velocity/h, -3*velocity-3*gradient/(f*f*h)

        orbit = solve_ivp(deriv, (early, 0.), (initial_angle, 0.), method="DOP853",
                          rtol=tol, atol=tol/100, dense_output=True)
        assert orbit.success
        return orbit, at

    def normalization(top):
        orbit, at = solve(top, 5.e-11)
        return at(1., *orbit.y[:, -1])[0]-1-KAPPA

    top = brentq(normalization, .65, 1.2, xtol=2.e-14)
    orbit, at = solve(top, 2.e-12)

    def coefficients(a, theta, velocity):
        density, pressure, gradient = at(a, theta, velocity)
        h2 = density-KAPPA/a**2
        w = pressure/density
        h = sqrt(h2)
        kinetic = f*f*velocity**2/6
        d_pressure = -4*RAD/(3*a**4)-6*kinetic-2*gradient*velocity/h
        d_w = d_pressure/density+3*w*(1+w)
        entropy_curvature = 3*((1+w)*(2+3*w)+d_w)
        dw_dt = d_w*h
        h_dot = KAPPA/a**2-1.5*(density+pressure)
        time_curvature = 3*((1+w)*h_dot+h*dw_dt+3*h2*(1+w)**2)
        return w, entropy_curvature, time_curvature

    def past(loga):
        return coefficients(exp(loga), *orbit.sol(loga))

    past_inflection = brentq(lambda x: past(x)[1], -log(6.), 0.)
    time_inflection = brentq(lambda x: past(x)[2], -log(6.), 0.)
    acceleration = brentq(lambda x: past(x)[0]+1/3, -log(6.), 0.)
    theta0, velocity0 = orbit.y[:, -1]

    def future_rhs(_, state):
        loga, theta, velocity = state
        density, _, gradient = at(exp(loga), theta, velocity)
        h = sqrt(density-KAPPA*exp(-2*loga))
        return h, velocity, -3*h*velocity-3*gradient/f**2

    def small_amplitude(_, state):
        _, theta, velocity = state
        value = shape(theta, model)[0]
        return f*f*velocity**2/6+top*value-1.e-5*top

    small_amplitude.terminal = True
    small_amplitude.direction = -1
    future = solve_ivp(future_rhs, (0., 5000.), [0., theta0, velocity0],
                       method="DOP853", max_step=.3, rtol=2.e-11, atol=2.e-13,
                       events=small_amplitude, dense_output=True)
    assert future.success and future.status == 1

    def after(t):
        n, theta, velocity = future.sol(t)
        return coefficients(exp(n), theta, velocity)

    grid = np.linspace(0., future.t[-1], 1501)
    samples = np.array([after(t)[1] for t in grid])
    crossings = np.flatnonzero(np.signbit(samples[:-1]) != np.signbit(samples[1:]))
    first = brentq(lambda t: after(t)[1], grid[crossings[0]], grid[crossings[0]+1])
    omega = sqrt((1.5 if model == 1 else 6)*top)/f
    n, theta, velocity = future.y[:, -1]
    a = exp(n)
    density, _, _ = at(a, theta, velocity)
    h = sqrt(density-KAPPA/a**2)
    comoving_scalar = a**3*f*f*((velocity+1.5*h*theta)**2+omega**2*theta**2)/6
    comoving_mass = DUST+comoving_scalar
    averaged_turn = (comoving_mass+sqrt(comoving_mass**2+4*KAPPA*RAD))/(2*KAPPA)
    early_angle = quad(lambda t: sqrt(KAPPA)*exp(-future.sol(t)[0]), 0., future.t[-1],
                       epsabs=1.e-8)[0]
    remaining_angle = np.arccos((2*KAPPA*a-comoving_mass)/sqrt(comoving_mass**2+4*KAPPA*RAD))
    return dict(model=model, top=top, theta0=theta0, theta_dot0=velocity0,
                z_scale_factor_entropy_inflection=expm1(-past_inflection),
                z_proper_time_entropy_inflection=expm1(-time_inflection),
                z_acceleration=expm1(-acceleration), at_today=past(0.),
                first_future_return_to_convex_a=exp(future.sol(first)[0]),
                future_exact_scale_factor_sign_crossings=len(crossings),
                harmonic_cut_a=a, harmonic_cut_H_over_frequency=h/omega,
                averaged_turn_a=averaged_turn, averaged_future_angle=early_angle+remaining_angle,
                late_entropy_curvature_min_max=[
                    min(samples[grid>future.t[-1]*.8]), max(samples[grid>future.t[-1]*.8])
                ])


def early_relaxation(top, coefficient):
    # Positive kinetic and radiation sources share one energy budget.
    # The late scalar potential is bounded above by this shelf through BBN.
    rho_b = .41
    shelf_upper = top*CRITICAL_TODAY/PLANCK_DENSITY
    shelf = shelf_upper*shape(asinh(1/GAMMA_ENTROPY), 1)[0]
    initial_kinetic = .9*(rho_b-shelf)
    initial_rad = .1*(rho_b-shelf)
    normalization = 8*pi/3

    def time_rhs(_, state):
        n, h, kinetic, radiation = state
        rho = kinetic+radiation+shelf
        source = 2*coefficient*radiation*kinetic
        return h, -4*pi*(2*kinetic+4*radiation/3)*(1-2*rho/rho_b), -6*h*kinetic-source, -4*h*radiation+source

    def first_cut(_, state):
        return state[0]-.5
    first_cut.terminal = True
    time = solve_ivp(time_rhs, (0., 50.), [0.,0.,initial_kinetic,initial_rad],
                     events=first_cut, method="DOP853", rtol=3.e-13, atol=3.e-15)
    assert time.status == 1
    n0, h0, kinetic0, radiation0 = time.y[:, -1]

    def scale_rhs(_, state):
        kinetic, radiation = np.exp(state)
        rho = kinetic+radiation+shelf
        h = sqrt(normalization*rho*(1-rho/rho_b))
        return -6-2*coefficient*radiation/h, -4+2*coefficient*kinetic/h

    def bbn(_, state):
        return state[1]-log(DENSITY_BBN)
    bbn.terminal = True
    history = solve_ivp(scale_rhs, (n0, 65.), np.log([kinetic0,radiation0]), events=bbn,
                        method="DOP853", rtol=2.e-12, atol=2.e-13, dense_output=True)
    assert history.status == 1
    n = history.t[-1]
    kinetic, radiation = np.exp(history.y[:,-1])
    entropy_ratio = (radiation*exp(4*n)/initial_rad)**.75

    def planck_time_integrand(loga):
        rho = sum(np.exp(history.sol(loga)))+shelf
        return 1/sqrt(normalization*rho*(1-rho/rho_b))

    bbn_time_seconds = PLANCK_TIME*(time.t[-1]+quad(planck_time_integrand, n0, n, epsrel=2.e-9)[0])
    field_displacement_bound = 3*top*(H0*bbn_time_seconds)**2/(4*F_HOLST**2)
    # For an always expanding baseline with w_r <= 1/3 and Q >= 0.
    kinetic_ratio_bound = (initial_kinetic/initial_rad)*sqrt(DENSITY_BBN/initial_rad)
    today_kinetic_fraction_bound = kinetic*PLANCK_DENSITY/CRITICAL_TODAY*(
        RAD*CRITICAL_TODAY/(DENSITY_BBN*PLANCK_DENSITY))**1.5
    constraint = (time.y[1]**2-normalization*(time.y[2]+time.y[3]+shelf)
                  *(1-(time.y[2]+time.y[3]+shelf)/rho_b))
    return dict(coefficient=coefficient, BBN_log_a_over_bounce=n, BBN_kinetic_over_radiation=kinetic/radiation,
                BBN_total_pixel_fraction_bound=kinetic_ratio_bound+shelf_upper/DENSITY_BBN,
                BBN_time_seconds=bbn_time_seconds, field_displacement_bound=field_displacement_bound,
                comoving_radiation_entropy_ratio=entropy_ratio,
                extra_comoving_radiation_fraction=entropy_ratio**(4/3)-1,
                bounce_constraint_max_abs=float(max(abs(constraint))),
                GR_switch_LQC_fraction=float((sum(np.exp(history.sol(6.)))+shelf)/rho_b),
                retained_shelf_energy_equivalent_K=(top*CRITICAL_TODAY/PLANCK_DENSITY)**.25
                                          *PLANCK_ENERGY_EV*elementary_charge/Boltzmann,
                kinetic_today_fraction_bound=today_kinetic_fraction_bound)


def late_slice(history, relic):
    # The early scalar is constant in space, with a smoothly tapered momentum.
    top = history["top"]
    phi0, velocity0 = F_HOLST*history["theta0"], F_HOLST*history["theta_dot0"]
    spectator = relic["kinetic_today_fraction_bound"]
    h = 1/sqrt(KAPPA)
    e8 = 3*(1+h*h)

    def potential(phi):
        return top*shape(phi/F_HOLST, 1)[0]

    def sources(r):
        field, derivative = step((r-FIELD_EDGE)/(MOMENTUM_EDGE-FIELD_EDGE))
        momentum, _ = step((r-MOMENTUM_EDGE)/(CORE_EDGE-MOMENTUM_EDGE))
        phi_gradient = -sqrt(1-r*r)*phi0*derivative/(MOMENTUM_EDGE-FIELD_EDGE)
        pi_phi = h*velocity0*momentum
        s8 = .5*(phi_gradient**2+pi_phi**2)+3*h*h*(potential(phi0*field)+spectator*momentum**2)
        r8 = 3*h*h*RAD*momentum
        return s8,r8,e8-s8-r8,-pi_phi*phi_gradient

    # The analytic 40/9 derivative bound and Gamma^2 <= 1 suffice.
    conservative_gradient = (phi0*(40/9)/(MOMENTUM_EDGE-FIELD_EDGE))**2/2
    bound = max(3*h*h*potential(phi0)+conservative_gradient,
                3*h*h*(potential(phi0)+RAD+spectator)+.5*(h*velocity0)**2)
    assert bound < e8
    return collar_slice((top,phi0,velocity0,None,None), potential, radiation=RAD,
                        custom_sources=(sources,e8-bound))


def exponent_check():
    action = 16/GAMMA_ENTROPY**2
    f_ny = sqrt(1.5)*GAMMA_ENTROPY/sqrt(1+GAMMA_ENTROPY**2)
    unit = pi*sqrt(6)/(4*f_ny)
    # Check the Kaul–Sengupta dimensionless integral with a0 scaled to one.
    half_radial, _ = quad(lambda x: 1/sqrt(1-x*x), 0., 1.)
    return dict(inverse_gamma_squared=1/GAMMA_ENTROPY**2, candidate_action=action,
                candidate_density_J_m3=PLANCK_DENSITY*exp(-action),
                candidate_density_ratio=PLANCK_DENSITY*exp(-action)/DENSITY_DE,
                target_action=log(PLANCK_DENSITY/DENSITY_DE),
                coefficient_needed=GAMMA_ENTROPY**2*log(PLANCK_DENSITY/DENSITY_DE),
                dual_axion_unit_half_action=unit, dual_axion_charge_42_action=42*unit,
                kaul_dimensionless_radial_integral=half_radial/2)


if __name__ == "__main__":
    horizons = [horizon_history(model) for model in (1, 2)]
    early = [early_relaxation(horizons[0]["top"], strength) for strength in (0., 1.)]
    print(json.dumps(dict(horizons=horizons, single_power=bleed_off(), early_relaxation=early,
                          late_slice=late_slice(horizons[0], early[-1]),
                          exponent=exponent_check()), indent=2, allow_nan=False))
