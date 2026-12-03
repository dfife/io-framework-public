"""Smooth Einstein initial data with a signed-radius throat and an ingoing pulse."""

import json

import numpy as np
from scipy.integrate import quad
from scipy.special import expit

from schwarzschild_sweeping_collar_2026_12_01 import History, PS_DENSITY_PER_ALPHA, q161


OUTER_TAPER, INNER_TAPER = .15, .135
PULSE_START, PULSE_END = .05, .04
SCALAR_AMPLITUDE = 1.e-5
NECK_LENGTH = .02


def step(x):
    if x <= 0.:
        return 0., 0.
    if x >= 1.:
        return 1., 0.
    y = 1.-x
    value = expit(1/y-1/x)
    # Evaluate the complementary weight independently near the right edge.
    other = expit(1/x-1/y)
    return value, value*other*(x**-2+y**-2)


def taper(r):
    width = OUTER_TAPER-INNER_TAPER
    q, dx = step((r-INNER_TAPER)/width)
    return q, dx/width


def run():
    module = q161.load_module('post_equator_q161', q161.QCODE)
    source = module.ActiveKerrBackground(module.Constants(), q161.POLICIES[0])
    scale = source.k.c_m_s/source.r_s_m*source.k.Mpc_km
    epsilon_s = 3*source.k.M_U_kg*source.k.c_m_s**2/(4*np.pi*source.r_s_m**3)
    h = 67.4/scale
    radiation = source.C_r
    vacuum = .30*PS_DENSITY_PER_ALPHA/epsilon_s
    dust = .36*h*h
    u = (dust+radiation+vacuum-h*h)**(-.5)
    density_ratio = dust+radiation+vacuum
    energy = 3*density_ratio/(8*np.pi)
    scalar_energy = 3*vacuum/(8*np.pi)
    radiation_energy = 3*radiation/(8*np.pi)
    history = History(u, dust*u**3, radiation*u**4, vacuum)
    assert history.connected(1/1101)
    chi_cmb = history.angle_adaptive(1100.)
    collar_start = np.pi-np.arcsin(OUTER_TAPER/u)
    assert 2*chi_cmb < collar_start < np.pi
    seed = density_ratio*OUTER_TAPER**3-8*np.pi*energy*quad(
        lambda r: r*r*taper(r)[0], INNER_TAPER, OUTER_TAPER, epsabs=1.e-15)[0]
    assert density_ratio*INNER_TAPER**3 < seed < density_ratio*OUTER_TAPER**3
    assert PULSE_START < .060 < .065 < seed < .108
    max_gradient_per_q = ((1+h*h*OUTER_TAPER**2)*SCALAR_AMPLITUDE**2
                          *1024/np.e**2/(2*(OUTER_TAPER-INNER_TAPER)**2))
    dust_margin = energy-1.5*scalar_energy-radiation_energy-max_gradient_per_q
    assert dust_margin > 0.

    def matter_taper(r):
        q, q_r = taper(r)
        mu = density_ratio*OUTER_TAPER**3-8*np.pi*energy*quad(
            lambda s: s*s*taper(s)[0], r, OUTER_TAPER, epsabs=1.e-15)[0]
        speed = h*r
        gamma = -np.sqrt(1+speed**2-mu/r)
        potential = scalar_energy*q*q*(7-10*q+4*q*q)
        gradient = gamma**2*(SCALAR_AMPLITUDE*q_r)**2/2
        photons = radiation_energy*q
        dust_density = energy*q-potential-gradient-photons
        return mu, speed, gamma, dust_density, photons, potential, gradient

    def seed_vacuum(r):
        switch, derivative = step((.12-r)/(.12-.108))
        speed = (1-switch)*h*r-2*switch
        speed_r = (1-switch)*h+derivative*(2+h*r)/(.12-.108)
        match, dmatch = step((.065-r)/(.065-.060))
        next_speed = -np.sqrt(seed/r)
        speed_r = ((1-match)*speed_r+match*(-next_speed/(2*r))
                   -dmatch*(next_speed-speed)/(.065-.060))
        speed = (1-match)*speed+match*next_speed
        return speed, speed_r, -np.sqrt(1+speed**2-seed/r)

    def pulse(r):
        fraction, derivative = step((PULSE_START-r)/(PULSE_START-PULSE_END))
        mu = seed+(1-seed)*fraction
        mu_r = -(1-seed)*derivative/(PULSE_START-PULSE_END)
        speed = -np.sqrt(mu/r)
        speed_r = (mu_r/r-mu/r**2)/(2*speed)
        gamma = -1.
        advance = 1/(gamma-speed)  # dv/dl, for the right advanced patch
        mu_v = mu_r*gamma/advance
        density = mu_v*advance**2/(8*np.pi*r*r)
        curvature_l = -advance*(gamma*speed_r+mu/(2*r*r))
        return mu, mu_r, speed, speed_r, gamma, advance, density, curvature_l

    # Normalize Hamiltonian and momentum defects to their local term scale.
    errors = []
    for r in np.linspace(INNER_TAPER, OUTER_TAPER, 257):
        mu, speed, gamma, rho_d, rho_r, potential, grad = matter_taper(r)
        rho = rho_d+rho_r+potential+grad
        radial_pressure = rho_r/3+grad-potential
        transverse_pressure = rho_r/3-grad-potential
        assert rho_d >= 0. and rho >= max(abs(radial_pressure), abs(transverse_pressure))
        gamma_r = (2*speed*h-8*np.pi*energy*taper(r)[0]*r+mu/r**2)/(2*gamma)
        errors.append(abs(4*np.pi*r*rho-(mu/(2*r*r)+h*speed-gamma*gamma_r)))
    for r in np.linspace(PULSE_START, INNER_TAPER, 257):
        speed, speed_r, gamma = seed_vacuum(r)
        assert gamma < 0.
        gamma_r = (2*speed*speed_r+seed/r**2)/(2*gamma)
        errors.append(abs(seed/(2*r*r)+speed_r*speed-gamma*gamma_r))
    for r in np.linspace(PULSE_END, PULSE_START, 257):
        mu, mu_r, speed, speed_r, gamma, advance, density, K_l = pulse(r)
        J = -density
        assert density >= 0. and speed < gamma
        terms = (mu/(2*r*r), -K_l*speed, -4*np.pi*r*density)
        errors.append(abs(sum(terms))/max(1., *map(abs, terms)))
        momentum = gamma*speed_r+K_l*gamma
        errors.append(abs(momentum-4*np.pi*r*J)/max(1.,abs(momentum),abs(4*np.pi*r*J)))
        mass_flow = 4*np.pi*r*r*(density*gamma+J*speed)
        errors.append(abs(mu_r*gamma/2-mass_flow)/max(1.,abs(mu_r*gamma/2)))
    assert max(errors) < 5.e-11

    v_span = quad(lambda r: pulse(r)[5], PULSE_END, PULSE_START,
                  epsabs=1.e-13, epsrel=1.e-13)[0]
    min_r = PULSE_END+quad(lambda l: 2*step(l/NECK_LENGTH)[0]-1,
                           0., NECK_LENGTH/2, epsabs=1.e-14)[0]
    assert min_r >= PULSE_END-NECK_LENGTH and min_r < PULSE_END
    # Independent endpoint relations for the Schwarzschild extension.
    for l in np.linspace(0., NECK_LENGTH, 65):
        r = PULSE_END+quad(lambda s: 2*step(s/NECK_LENGTH)[0]-1, 0.,l)[0]
        gamma = 2*step(l/NECK_LENGTH)[0]-1
        F = 1.-1/r
        speed = -np.sqrt(gamma*gamma-F)
        v_l = 1/(gamma-speed)
        assert abs(2*v_l*gamma-F*v_l**2-1.) < 1.e-14

    sound_z = 1090.
    thermal_beta = 679.3436
    sound_over_rs = quad(lambda a: 1/np.sqrt(3*(1+thermal_beta*a)*history.polynomial(a)),
                         0., 1/(1+sound_z), epsabs=1.e-13)[0]*u
    theta100 = 100*sound_over_rs/(u*np.sin(history.angle_adaptive(sound_z)))
    future_radius = 1.01
    future_angle = quad(lambda radius: 1/(radius**2*np.sqrt(history.h2(radius))),
                        u, future_radius, epsabs=1.e-13)[0]
    future_elapsed = quad(lambda radius: 1/(radius*np.sqrt(history.h2(radius))),
                          u, future_radius, epsabs=1.e-13)[0]
    assert np.pi/2+future_angle < collar_start
    return dict(u0=u, q0=(dust/2+radiation-vacuum)/h**2, h=h,
                chi_cmb=chi_cmb, chi_core=collar_start, optical_margin=collar_start-2*chi_cmb,
                equator_mass=density_ratio*u**3, taper_start_mass=density_ratio*OUTER_TAPER**3,
                seed_mass=seed, final_mass=pulse(PULSE_END)[0], neck_radius=min_r,
                pulse_r=[PULSE_START,PULSE_END], pulse_advanced_time_span=v_span,
                mass_at_U_zero=seed, dust_margin_per_q=dust_margin,
                max_constraint_residual=max(errors), theta100_standard_thermal=theta100,
                omega_k=-1/(h*u)**2, source_hubble=67.4,
                future_protected_equator_radius=future_radius, future_angle=future_angle,
                future_elapsed_Gyr=future_elapsed*source.r_s_m/source.k.c_m_s/(1.e9*31557600))


if __name__ == '__main__':
    print(json.dumps(run(), indent=2, allow_nan=False))
