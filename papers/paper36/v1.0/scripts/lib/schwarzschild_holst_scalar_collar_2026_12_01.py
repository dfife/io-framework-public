"""Synchronous spherical Einstein–canonical-scalar–dust experiments.

Lengths and times are in present equatorial R0 units, phi is in reduced
Planck units and all energy variables include 8 pi G. The finite-difference
evolution covers a matter subdomain, with the outer causal edge monitored.
The separate exact vacuum initial-data check uses the prior Vaidya collar.
"""

import argparse
import json

import numpy as np
from numba import njit
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from schwarzschild_post_equator_vaidya_2026_12_01 import step
from schwarzschild_zero_cosine_collar_slice_2026_12_01 import run as collar_slice
from schwarzschild_zero_minimum_cosine_2026_12_01 import A_INIT, A_LAST_SCATTER, GYR, H0


F_HOLST = np.sqrt(1.5)
GAMMA_ENTROPY = .237532958
THETA_INITIAL = np.arcsinh(1/GAMMA_ENTROPY)
K = .002
DUST = .308
CORE_EDGE = np.pi - np.arcsin(.90)


@njit
def shape(x, model):
    if model == 1:
        return np.sin(x/2)**2, np.sin(x)/2
    tangent = np.tanh(x)
    return tangent*tangent, 2*tangent*(1-tangent*tangent)


def present(model):
    def launch(top):
        def rhs(loga, state):
            x, v, _ = state
            ia = np.exp(-loga)
            val, derivative = shape(x, model)
            h = np.sqrt(DUST*ia**3-K*ia**2 + top*val+F_HOLST**2*v*v/6)
            return v/h, -3*v-3*top*derivative/(F_HOLST**2*h), np.sqrt(K)*ia/h

        sol = solve_ivp(rhs, (np.log(A_INIT), 0.), (THETA_INITIAL, 0., 0.),
                        dense_output=True, method="DOP853", rtol=2e-12, atol=2e-14)
        assert sol.success
        return sol

    def constraint(top):
        x, v, _ = launch(top).y[:, -1]
        return DUST-K + top*shape(x, model)[0]+F_HOLST**2*v*v/6-1

    top = brentq(constraint, .65, 1.2, xtol=2e-14)
    history = launch(top)
    theta, velocity, chi = history.y[:, -1]
    return top, F_HOLST*theta, F_HOLST*velocity, chi-history.sol(np.log(A_LAST_SCATTER))[2], chi


def homogeneous(top, phi, phi_dot, kappa, dust, f, model, tmax):
    def rhs(_, state):
        a, h, p, v, _ = state
        return a*h, kappa/a**2-1.5*dust/a**3-v*v/2, v, -3*h*v-3*top*shape(p/f, model)[1]/f, np.sqrt(kappa)/a

    def turn(_, state):
        return state[1]

    turn.direction = -1
    turn.terminal = True
    sol = solve_ivp(rhs, (0., tmax), (1., 1., phi, phi_dot, 0.),
                    events=turn, method="DOP853", rtol=2e-12, atol=1e-14)
    assert sol.success
    return sol.t[-1], sol.y[:, -1]


@njit
def derivatives(q, dx, h0, f, top, model, rest):
    n = len(q)
    dq = np.empty_like(q)
    for i in range(n):
        a, b, r, u, g, phi, v = q[i]
        x = (i+.5)*dx
        left = max(i-1, 0)
        right = min(i+1, n-1)
        phi_x = (q[right, 5]-q[left, 5])/(2*dx)
        grad = phi_x/a
        value, slope = shape(phi/f, model)
        pot = 3*h0*h0*top*value
        m_r3 = (u*u - 2*g - x*x*g*g)/(2*r*r)
        dust = rest[i]/(a*r*r)
        pressure = (v*v+grad*grad)/2-pot
        flux_right = 0.
        flux_left = 0.
        if i < n-1:
            face_r = (x+dx/2)*(r+q[right, 2])/2
            flux_right = face_r*face_r*(q[right, 5]-phi)/(dx*(a+q[right, 0])/2)
        if i > 0:
            face_r = (x-dx/2)*(r+q[left, 2])/2
            flux_left = face_r*face_r*(phi-q[left, 5])/(dx*(a+q[left, 0])/2)
        volume = a*r*r*dx*(x*x+dx*dx/12)
        dq[i, 0] = b
        dq[i, 1] = a*(2*m_r3-(dust+v*v-grad*grad)/2)
        dq[i, 2] = u
        dq[i, 3] = -r*(m_r3+pressure/2)
        dq[i, 4] = -r*v*grad/(2*x)
        dq[i, 5] = v
        dq[i, 6] = (flux_right-flux_left)/volume-(b/a+2*u/r)*v-3*h0*h0*top*slope/f
    return dq


@njit
def advance(q, dt, dx, h0, f, top, model, rest):
    k1 = derivatives(q, dx, h0, f, top, model, rest)
    k2 = derivatives(q+dt/2*k1, dx, h0, f, top, model, rest)
    k3 = derivatives(q+dt/2*k2, dx, h0, f, top, model, rest)
    k4 = derivatives(q+dt*k3, dx, h0, f, top, model, rest)
    return q+dt/6*(k1+2*k2+2*k3+k4)


@njit
def regular_center(y):
    return (9*y[0]-y[1])/8


def evolve(q, rest, dx, h0, f, top, model, stop_time):
    time = 0.
    # Causal radius of the artificial outer edge in this synchronous chart.
    # This is a numerical coverage diagnostic, not a validated enclosure.
    edge = len(q)*dx
    total_steps = 0
    min_a = 1.
    max_r = 0.
    max_mass_curvature = 0.
    for _ in range(100000):
        n = len(q)
        grid = (np.arange(n)+.5)*dx
        covered = grid < edge-3*dx
        if np.any(covered):
            r, u, g = q[covered, 2:5].T
            max_r = max(max_r, float(np.max(grid[covered]*r)))
            curvature = (u*u-2*g-(grid[covered]*g)**2)/r**2
            max_mass_curvature = max(max_mass_curvature, float(np.max(abs(curvature))))
        safety = (total_steps, min_a, max_r, max_mass_curvature)
        if n < 16:
            return time, q, edge, safety, "outer domain exhausted"
        a = q[:, 0]
        if not np.isfinite(q).all() or min(a) <= .015 or min(q[:, 2]) <= 1.e-5:
            return time, q, edge, safety, "synchronous geometry guard"
        dt = min(.24*dx*min(a), .025/h0, stop_time-time)
        if dt <= 2e-13:
            return time, q, edge, safety, "time limit"
        old_speed = regular_center(q[:, 3])
        new = advance(q, dt, dx, h0, f, top, model, rest[:n])
        if regular_center(new[:, 3]) <= 0 < old_speed:
            fraction = brentq(lambda s: regular_center(advance(q, s*dt, dx, h0, f, top, model, rest[:n])[:, 3]), 0., 1.)
            new = advance(q, fraction*dt, dx, h0, f, top, model, rest[:n])
            edge -= fraction*dt/np.interp(edge, grid, (q[:, 0]+new[:, 0])/2)
            max_r = max(max_r, float(np.max((grid*new[:, 2])[grid < edge-3*dx])))
            safety = (total_steps+1, min_a, max_r, max_mass_curvature)
            return time+fraction*dt, new, edge, safety, "center turn"
        edge -= dt/np.interp(edge, grid, (q[:, 0]+new[:, 0])/2)
        # Remove the uncovered tail, retaining a few stencil buffer cells.
        keep = min(n, int(edge/dx)+5)
        min_a = min(min_a, float(np.min(new[:, 0])))
        q = new[:keep]
        time += dt
        total_steps += 1
    return time, q, edge, (total_steps, min_a, max_r, max_mass_curvature), "step limit"


def constraint_audit(q, dx, rest, h0, f, top, model, edge):
    x = (np.arange(len(q))+.5)*dx
    a, b, r, u, g, phi, v = q.T
    R, U, gamma = x*r, x*u, 1+x*x*g
    grad = np.gradient(phi, dx)/a
    radius_slope = (r+x*np.gradient(r, dx))/a
    speed_slope = (u+x*np.gradient(u, dx))/a
    radial_expansion = (b/a)*gamma
    scalar_flux = R*v*grad/2
    mass_over_x_cubed = r*(u*u-2*g-x*x*g*g)/2
    density = (v*v+grad*grad)/2 + 3*h0*h0*top*shape(phi/f, model)[0]+rest[:len(q)]/(a*r*r)
    # Apply the exact product rule to the center parity m=x^3*(m/x^3).
    mass_slope = x*x*(3*mass_over_x_cubed+x*np.gradient(mass_over_x_cubed, dx))/a
    mass_density = R*R/2*density*gamma
    mass_flux = R*R/2*v*grad*U
    # Compare constraints away from the artificial outer stencil on a
    # fixed angular margin rather than shrinking the margin with resolution.
    use = (x > 3*dx) & (x < edge-max(.02, 3*dx))
    if not np.any(use):
        return None
    terms = ((radius_slope, -gamma), (speed_slope, -radial_expansion, scalar_flux),
             (mass_slope, -mass_density, mass_flux))
    return [float(np.max((abs(sum(row))/(1+sum(map(abs, row))))[use])) for row in terms]


def experiment(n, extent, top, kappa, f, model, stop_h0, profile):
    h0 = 1/np.sqrt(kappa)
    dx = extent/n
    x = (np.arange(n)+.5)*dx
    rr = np.sin(x)
    g = -2*np.sin(x/2)**2/(x*x)
    phi, v, gradient = profile(x)
    v *= h0
    density = 3*(1+h0*h0)-(v*v+gradient*gradient)/2-3*h0*h0*top*shape(phi/f, model)[0]
    assert min(density) > 0.
    rest = density*(rr/x)**2
    q = np.column_stack((np.ones(n), np.full(n,h0), rr/x, h0*rr/x, g, phi, v))
    t, state, edge, safety, reason = evolve(q, rest, dx, h0, f, top, model, stop_h0/h0)
    ns, min_a, max_r, max_mass_curvature = safety
    rhs = derivatives(state, dx, h0, f, top, model, rest[:len(state)])
    return dict(n=n, extent=extent, time_H0=t*h0, status=reason, steps=ns, min_A=min_a,
                a_center=regular_center(state[:, 2]), U_over_chi_center=regular_center(state[:, 3]),
                acceleration_center=regular_center(rhs[:, 3]), phi_center=regular_center(state[:, 5]),
                covered_angle=edge, max_covered_areal_radius_R0=max_r,
                max_covered_2m_over_R_cubed=max_mass_curvature,
                constraint_defects=constraint_audit(state, dx, rest, h0, f, top, model, edge))


def realistic(model):
    initial = present(model)
    top, phi, v, chi, _ = initial
    slice_result = collar_slice(initial, lambda p: top*shape(p/F_HOLST, model)[0], radiation=0.)
    time, background = homogeneous(top, phi, v, K, DUST, F_HOLST, model, 100*H0*GYR)

    def profile(x):
        r = np.sin(x)
        toward_end = x > CORE_EDGE
        weight = np.where(toward_end, np.array([step((a-.35)/.45)[0] for a in r]), 1.)
        derivative = np.where(toward_end, np.array([step((a-.35)/.45)[1] for a in r]), 0.)
        momentum = np.where(toward_end, np.array([step((a-.80)/.10)[0] for a in r]), 1.)
        return phi*weight, v*momentum, phi*derivative*np.cos(x)/.45

    widths = ((2048, .35), (4096, .35), (8192, .35), (2048, .045), (4096, .045), (8192, .045))
    results = [experiment(n, np.pi-np.arcsin(radius), top, K, F_HOLST, model, time, profile)
               for n, radius in widths]
    return dict(model=model, top=top, theta_today=phi/F_HOLST, theta_dot_today=v/F_HOLST,
                axial_b_today_eV=.75*6.582119569e-16*H0*abs(v/F_HOLST)/np.cosh(phi/F_HOLST),
                slice=slice_result, background_at_100Gyr=background.tolist(),
                cauchy_margin=CORE_EDGE-chi-background[4], pde=results)


def moderate(amplitude, start=1.87, end=2.70):
    kappa, dust, f, theta = .4, .6, .4, 1.8
    phi = theta*f
    top = (1+kappa-dust)/shape(theta, 1)[0]
    t, background = homogeneous(top, phi, 0., kappa, dust, f, 1, 15.)

    def profile(x):
        values = np.array([step((z-start)/(end-start)) for z in x])
        return phi*(1-amplitude*values[:,0]), np.zeros(len(x)), -phi*amplitude*values[:,1]/(end-start)

    initial_slice = None
    if amplitude == 1.:
        h0 = 1/np.sqrt(kappa)

        def sources(r):
            p, _, grad = profile(np.array([np.pi-np.arcsin(r)]))
            scalar = grad[0]**2/2+3*h0*h0*top*shape(p[0]/f, 1)[0]
            return scalar, 0., 3*(1+h0*h0)-scalar, 0.

        # On the central bins bound S(1-S) from its range on the bin and the
        # rational factor by endpoint distances. The outer bins use the
        # analytic tails of the flat step. This proves positive initial dust.
        maximum = 0.
        bins = np.linspace(0, 1., 257)
        for lo, hi in zip(bins[:-1], bins[1:]):
            w = step(lo)[0]
            if lo >= .25 and hi <= .75:
                nearest = min(max(.5, w), step(hi)[0])
                derivative = nearest*(1-nearest)*(lo**-2+(1-hi)**-2)
            else:
                u = 1/(hi if hi <= .25 else 1-lo)
                derivative = np.exp(2-u)*(u*u+4)
            bound = .5*(phi*derivative/(end-start))**2 + 3*h0*h0*top*shape(theta*(1-w), 1)[0]
            maximum = max(maximum, bound)
        margin = 3*(1+h0*h0)-maximum
        assert margin > 0.
        initial_slice = collar_slice((top, phi, 0., None, None), lambda p: top*shape(p/f, 1)[0],
                                     radiation=0., kappa=kappa, parent_mu=20.,
                                     core_edge=np.sin(start), custom_sources=(sources, margin))

    grids = [(256, 2.99), (512, 2.99), (1024, 2.99), (2048, 2.99), (2048, 3.08)]
    if amplitude == 1.:
        grids.append((4096, 2.99))
    pde = [experiment(n, extent, top, kappa, f, 1, t+1, profile) for n, extent in grids]
    return dict(amplitude=amplitude, taper_start=start, taper_end=end, baseline_time_H0=t,
                baseline_turn=background.tolist(), initial_slice=initial_slice, pde=pde)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=("a", "b"), required=True)
    args = parser.parse_args()
    result = [realistic(1), realistic(2)] if args.run == "a" else [moderate(.04), moderate(1.)]
    print(json.dumps(result, indent=2, allow_nan=False))
