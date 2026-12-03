"""One-ended Einstein Cauchy data for the zero-minimum cosine at today.

Lengths are in units of the present equatorial curvature radius R0. The
mass variable mu is 2G*m/(c^2*R0). E8 and J8 denote 8*pi times the normal
energy and outward momentum densities in G=c=R0=1 units.
"""

import json

import numpy as np
from scipy.integrate import quad

from schwarzschild_post_equator_vaidya_2026_12_01 import step
from schwarzschild_zero_minimum_cosine_2026_12_01 import (
    DUST, K, M_UNIT, OMEGA_RADIATION, present,
)


CORE_EDGE = .90
MOMENTUM_EDGE = .80
FIELD_EDGE = .35
DUST_TAPER = .020
MATTER_EDGE = .016
MU_PARENT = 70000.


def run(core=None, potential=None, radiation=OMEGA_RADIATION, parent_mu=MU_PARENT,
        kappa=K, core_edge=CORE_EDGE, custom_sources=None):
    top, x0, dx0, chi_cmb, _ = present() if core is None else core
    if potential is None:
        potential = lambda x: top*np.sin(x/2)**2
    h = 1 / np.sqrt(kappa)
    norm = 1 + h*h
    e8_core = 3 * norm

    def q(r, low, high):
        w, dw = step((r - low)/(high - low))
        return w, dw/(high - low)

    def inner_sources(r):
        phi_weight, derivative = q(r, FIELD_EDGE, MOMENTUM_EDGE)
        momentum_weight, _ = q(r, MOMENTUM_EDGE, CORE_EDGE)
        x = x0 * phi_weight
        x_r = x0 * derivative
        pi = h * dx0 * momentum_weight
        gamma = -np.sqrt(1 - r*r)
        radiation8 = 3*h*h*radiation*momentum_weight
        potential8 = 3*h*h*potential(x)
        scalar8 = (pi*pi + (gamma*x_r)**2)/2 + potential8
        dust8 = e8_core - scalar8 - radiation8
        return scalar8, radiation8, dust8, -pi*gamma*x_r

    # For t in [1/4,3/4], S(1-S)<=1/4 and t^-2+(1-t)^-2<=160/9.
    # On the tails, S' <= exp(2-u)*(u^2+4), u >= 4, which is smaller.
    def first_region_upper(lo, hi, count):
        # Bound the gradient only where the independently tapered momentum
        # is zero. Monotonicity bounds the nonnegative potential on each bin.
        maximum = 0.
        grid = np.linspace(lo, hi, count+1)
        for left, right in zip(grid[:-1], grid[1:]):
            if left >= .25 and right <= .75:
                derivative_bound = (left**-2+(1-right)**-2)/4
            else:
                edge = right if right <= .25 else 1-left
                u = 1/edge
                derivative_bound = np.exp(2-u)*(u*u+4)
            gradient = .5*(x0*derivative_bound/(MOMENTUM_EDGE - FIELD_EDGE))**2
            maximum = max(maximum, gradient+3*h*h*potential(x0*step(right)[0]))
        return maximum

    if custom_sources is None:
        dust_lower8 = e8_core-max(3*h*h*potential(x0)+(h*dx0)**2/2+3*h*h*radiation,
                                   first_region_upper(0., 1., 128))
    else:
        inner_sources, dust_lower8 = custom_sources
    assert dust_lower8 > 0

    def dust_taper(r):
        weight, _ = q(r, MATTER_EDGE, DUST_TAPER)
        mu = norm*DUST_TAPER**3 - e8_core*quad(
            lambda s: s*s*q(s, MATTER_EDGE, DUST_TAPER)[0], r, DUST_TAPER,
            epsabs=1.e-16, epsrel=5.e-14)[0]
        return mu, e8_core * weight

    mu_seed = dust_taper(MATTER_EDGE)[0]
    assert norm * MATTER_EDGE**3 < mu_seed < norm * DUST_TAPER**3
    assert 2 * mu_seed < MATTER_EDGE
    pulse_start, pulse_end = .70 * mu_seed, .50 * mu_seed

    def vacuum_bridge(r):
        w, w_r = q(r, 1.5*mu_seed, 2*mu_seed)
        u, u_r = w*h*r - 2*(1-w), w*h + w_r*(h*r+2)
        w, w_r = q(r, .85*mu_seed, .90*mu_seed)
        infall = -np.sqrt(mu_seed/r)
        return (w*u+(1-w)*infall,
                w*u_r - (1-w)*infall/(2*r) + w_r*(u-infall))

    def pulse(r):
        w, w_r = q(r, pulse_end, pulse_start)
        # Evaluate the complementary step directly to retain the seed mass
        # and its derivative at the high-radius end of a large contrast pulse.
        reverse, derivative = step((pulse_start-r)/(pulse_start-pulse_end))
        mu = mu_seed*w + parent_mu*reverse
        mu_r = mu_seed*w_r - parent_mu*derivative/(pulse_start-pulse_end)
        u = -np.sqrt(mu/r)
        u_r = (mu_r/r-mu/r**2)/(2*u)
        v_l = 1/(-1-u)
        e8 = -mu_r*v_l/r**2
        k_l = -v_l*(-u_r + mu/(2*r**2))
        return mu, mu_r, u, u_r, v_l, e8, k_l

    defects = []

    def residual(*terms):
        defects.append(abs(sum(terms)) / max(1., *map(abs, terms)))

    def constraints(r, mu, mu_r, u, u_r, gamma, gamma_l, k_l, e8, j8):
        residual(r*e8/2, -mu/(2*r*r), k_l*u, gamma_l)
        residual(r*j8/2, -gamma*u_r, -k_l*gamma)
        residual(mu_r*gamma, -r*r*gamma*e8, -r*r*u*j8)
        residual(mu/r, -1., -u*u, gamma*gamma)

    for r in np.linspace(DUST_TAPER, core_edge, 1601):
        scalar8, radiation8, dust8, j8 = inner_sources(r)
        assert dust8 >= dust_lower8 and j8 == 0
        e8 = scalar8 + radiation8 + dust8
        gamma = -np.sqrt(1-r*r)
        constraints(r, norm*r**3, 3*norm*r*r, h*r, h, gamma, -r, -h, e8, j8)

    for r in np.linspace(MATTER_EDGE, DUST_TAPER, 257):
        mu, e8 = dust_taper(r)
        mu_r = r*r*e8
        gamma = -np.sqrt(1+(h*r)**2-mu/r)
        gamma_l = (2*h*h*r-mu_r/r+mu/r**2)/2
        constraints(r, mu, mu_r, h*r, h, gamma, gamma_l, -h, e8, 0.)

    for r in np.linspace(pulse_start, MATTER_EDGE, 1025):
        u, u_r = vacuum_bridge(r)
        gamma = -np.sqrt(1+u*u-mu_seed/r)
        assert gamma + u < 0.
        constraints(r, mu_seed, 0., u, u_r, gamma,
                    u*u_r + mu_seed/(2*r*r), -u_r, 0., 0.)

    for r in np.linspace(pulse_end, pulse_start, 2049):
        mu, mu_r, u, u_r, v_l, e8, k_l = pulse(r)
        assert v_l > 0. and e8 >= 0. and u < -1.
        constraints(r, mu, mu_r, u, u_r, -1., 0., k_l, e8, -e8)
        residual(-1., -2*v_l, -(1-mu/r)*v_l*v_l)

    def outer_gamma(l, length):
        return 2*step(l/length)[0] - 1

    # Exact Schwarzschild from the pulse endpoint to spatial infinity.
    # A local minimum joins the decreasing areal radius to the increasing
    # exterior sheet before its future horizon. Continue with Gamma=1.
    length = .20 * pulse_end
    minimum = pulse_end+quad(lambda l: outer_gamma(l, length), 0, length/2)[0]
    for l in np.linspace(0., length, 129):
        r = pulse_end+quad(lambda s: outer_gamma(s, length), 0, l, epsabs=1.e-15)[0]
        gamma = outer_gamma(l, length)
        f = 1 - parent_mu/r
        u = -np.sqrt(gamma*gamma-f)
        v_l = 1/(gamma-u)
        residual(-1., 2*v_l*gamma, -f*v_l*v_l)
        residual(parent_mu/r, -1., -u*u, gamma*gamma)
    # Outside r=2r_s, blend the spacelike EF graph to the static slice.
    for r in np.linspace(2*parent_mu, 3*parent_mu, 257):
        f = 1-parent_mu/r
        w = step(r/parent_mu-2)[0]
        v_r = (1-w)/(1+np.sqrt(parent_mu/r)) + w/f
        assert 0. < v_r < 2/f

    assert abs(pulse(pulse_end)[0] / parent_mu - 1) < 1.e-15
    assert max(defects) < 1.e-12
    return dict(chi_core=np.pi-np.arcsin(core_edge), chi_cmb=chi_cmb,
                dust_margin_in_8pi_units=dust_lower8, mu_seed_over_parent=mu_seed/parent_mu,
                parent_mass_kg=M_UNIT*np.sqrt(K/kappa)*parent_mu,
                mu_exterior_over_parent=pulse(pulse_end)[0]/parent_mu,
                vacuum_edge_r_over_rs=pulse_end/parent_mu, minimum_r_over_rs=minimum/parent_mu,
                vacuum_edge_U_plusminus_Gamma=[pulse(pulse_end)[2]-1, pulse(pulse_end)[2]+1],
                peak_initial_core_and_sourced_collar_r_over_rs=1/parent_mu,
                max_scaled_constraint_residual=max(defects))


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
