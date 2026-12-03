"""Timelike and null Schwarzschild junctions and closed FLRW distance controls."""

import json

import numpy as np
import pandas as pd
from scipy.integrate import quad, solve_ivp

from schwarzschild_q161_geometric_deficit_2026_11_30 import (
    bao_diagnostic, checked_bao, nodes_for, pantheon, q161,
)


Z_STAR = 1100.
PS_DENSITY_PER_ALPHA = 1.8090009697032732e-9


class History:
    """Closed dust, radiation and constant effective vacuum in parent units."""

    def __init__(self, u0, dust, radiation, vacuum):
        self.u0 = u0
        self.x = 1/u0
        self.dust = dust
        self.radiation = radiation
        self.vacuum = vacuum

    def h2(self, u):
        return self.dust/u**3+self.radiation/u**4+self.vacuum-1/u**2

    def q_bracket(self, a):
        return self.h2(a*self.u0)

    def angle(self, z, order=64):
        nodes, widths, weights = nodes_for(np.asarray(z), order)
        return widths*((1/np.sqrt(self.q_bracket(1/(1+nodes))))@weights)/self.u0

    def polynomial(self, a):
        h2 = self.h2(self.u0)
        expansion = self.u0**2*h2
        radiation = self.radiation/self.u0**2
        vacuum = self.vacuum*self.u0**2
        return expansion*a+a*(1-a)+radiation*(1-a)+vacuum*(a**4-a)

    def connected(self, a_min):
        # On a compact interval a quartic can attain its minimum only at an
        # endpoint or a stationary point.
        derivative = [4*self.vacuum*self.u0**2, 0., -2., self.dust/self.u0]
        samples = [a_min, 1.]
        for root in np.roots(derivative):
            if abs(root.imag) < 1.e-11 and a_min < root.real < 1.:
                samples.append(float(root.real))
        return min(self.polynomial(a) for a in samples) > 0.

    def angle_adaptive(self, z):
        return quad(lambda a: 1/np.sqrt(self.polynomial(a)), 1/(1+z), 1.,
                    epsabs=3.e-12, epsrel=3.e-12)[0]


def junction(history, state, pressure=0.):
    """Solve the timelike Israel pressure equation for signed beta-plus."""
    u, chi, beta_plus = state
    h = np.sqrt(history.h2(u))
    speed_R = u*h
    accel_R = -history.dust/(2*u**2)-history.radiation/u**3+history.vacuum*u
    radius = u*np.sin(chi)
    A, B = speed_R*np.sin(chi), np.cos(chi)
    inner_F = (B-A)*(B+A)
    outer_F = 1.-1/radius
    S = np.sqrt(beta_plus**2-outer_F)
    beta_minus = np.sqrt(S*S+inner_F)
    eta = np.arctanh(A/B)+np.arcsinh(S/np.sqrt(inner_F))
    gamma = np.cosh(eta)
    v = np.tanh(eta)
    dchi = -gamma*v/u
    du = speed_R*gamma
    partial = gamma*(accel_R*np.sin(chi)*gamma
                     +(speed_R*np.cos(chi)+v*np.sin(chi))*dchi)
    eta_without_beta = (partial+1/(2*radius**2))/beta_minus
    dbeta = (8*np.pi*pressure-(beta_plus-beta_minus)/radius
             -eta_without_beta-gamma*v*h)/((beta_plus/beta_minus-1)/S)
    sigma = (beta_minus-beta_plus)/(4*np.pi*radius)
    kinetic_flux = 3*(history.dust/u**3+4/3*history.radiation/u**4)/(8*np.pi)
    flux = kinetic_flux*gamma**2*v
    # Weak-energy violation for the null junction. Use k(r)=-1.
    null_density = (inner_F-outer_F)/(8*np.pi*radius)
    null_pressure = -radius*kinetic_flux/(2*(B-A)**2)
    return np.array([du, dchi, dbeta]), dict(
        r=radius, radial_rate=-S, v=v, sigma=sigma, pressure=pressure,
        beta_minus=beta_minus, beta_plus=beta_plus, flux=flux,
        core_mass=radius*(1-inner_F)/2, null_density=null_density,
        null_pressure=null_pressure, A=A, B=B)


def verify_junction(history):
    test = {}
    for sign in (-1, 0, 1):
        initial = [history.u0, .2, sign*.1]
        solution = solve_ivp(lambda _, y: junction(history, y)[0], (0, .003),
                             initial, method='DOP853', rtol=1.e-12, atol=1.e-13,
                             dense_output=True)
        assert solution.success
        maximum = np.zeros(4)
        records = []
        for time in np.linspace(0., .003, 21):
            state = solution.sol(time)
            direction, info = junction(history, state)
            delta = 1.e-7
            before = junction(history, state-delta*direction)[1]
            after = junction(history, state+delta*direction)[1]
            sigma_rate = (after['sigma']-before['sigma'])/(2*delta)
            shell_mass = 4*np.pi*info['r']**2*info['sigma']
            assert 0. < info['v'] < 1. and info['sigma'] > 0. and info['r'] < 1.
            assert info['null_density'] > 0. and info['null_pressure'] < 0.
            assert info['B'] > info['A']
            maximum = np.maximum(maximum, np.abs([
                (after['r']-before['r'])/(2*delta)-info['radial_rate'],
                info['radial_rate']**2+1-1/info['r']-info['beta_plus']**2,
                info['core_mass']+shell_mass*(info['beta_minus']+info['beta_plus'])/2-.5,
                sigma_rate+2*info['radial_rate']*info['sigma']/info['r']-info['flux'],
            ]))
            records.append(info)
        assert max(maximum) < 2.e-7
        test[str(sign)] = dict(initial=records[0], final=records[-1], residuals=maximum.tolist())
    return test


def run():
    for path in (q161.QCODE, q161.DATA, q161.COV):
        assert pantheon.sha256(path) == q161.PINS[path]
    module = q161.load_module('sweeping_collar_q161', q161.QCODE)
    source = module.ActiveKerrBackground(module.Constants(), q161.POLICIES[0])
    u_q = 1/source.k.x
    d_q = source.C_r*u_q**4
    r0 = source.C_r  # Fixed present radiation density in cap-density units.
    f_partial = 2*source.k.gamma_BI/source.k.x
    scale = source.k.c_m_s/source.r_s_m*source.k.Mpc_km
    epsilon_s = 3*source.k.M_U_kg*source.k.c_m_s**2/(4*np.pi*source.r_s_m**3)
    bao = checked_bao()
    z_bao = np.array([node['z'] for node in bao[2]])
    table = pd.read_csv(q161.DATA, sep=r'\s+')
    mask = table.zHD.to_numpy() > .01
    points = np.flatnonzero(mask)
    assert len(table) == 1701 and len(points) == 1590
    covariance = pantheon.load_covariance(q161.COV)[np.ix_(points, points)]
    z, zhel, mag = table.loc[mask, ['zHD', 'zHEL', 'm_b_corr']].to_numpy().T

    def evaluate(history):
        u = history.u0
        h2 = history.h2(u)
        A0 = u*np.sqrt(h2)
        ceiling = np.arctan(1/A0)
        row = dict(u0=u, H0=np.sqrt(h2)*scale, dust_normalization=history.dust,
                   omega_m=history.dust/(u**3*h2), omega_k=-1/A0**2,
                   omega_r=history.radiation/(u**4*h2), omega_lambda=history.vacuum/h2,
                   alpha=history.vacuum*epsilon_s/PS_DENSITY_PER_ALPHA,
                   chi_kinematic=ceiling)
        if history.connected(1/(1+Z_STAR)):
            chi = history.angle_adaptive(Z_STAR)
            assert chi > ceiling
            row.update(chi_CMB=chi, CMB_to_kinematic=chi/ceiling,
                       CMB_mass_if_no_wrap=u*(1+A0**2)*np.sin(chi)**3 if chi < np.pi else None)
        else:
            row.update(chi_CMB=None)
        greatest_z = max(z.max(), z_bao.max())
        if not history.connected(1/(1+greatest_z)):
            return row | dict(score_status='no connected expanding history across sample')
        if history.angle_adaptive(greatest_z) >= np.pi:
            return row | dict(score_status='primary ray reaches antipode within sample')
        angles = history.angle(z)
        assert max(abs(angles-history.angle(z, 128))) < 2.e-10
        sn, _, _ = pantheon.fit_intercept(mag, 5*np.log10((1+zhel)*np.sin(angles)), covariance)
        return row | dict(SN=sn['chi2'], DESI=bao_diagnostic(history, bao)['contrast_score'])

    q = History(u_q, 1., d_q, source.C_lambda)
    rows = {'full_Q161': evaluate(q), 'partial_Q161': evaluate(
        History(u_q, f_partial, d_q, source.C_lambda))}
    assert abs(rows['full_Q161']['SN']-1411.699222055339) < 1.e-7
    for H0, target in [(67.4, 5.32e-10), (70., 5.74e-10)]:
        h2 = (H0/scale)**2
        for omega in (.30, .34, .36, .38):
            # Keep the post-electroweak vacuum density fixed and solve the
            # Friedmann closure for present radius and implied dust inventory.
            vacuum = target/epsilon_s
            curvature_term = (omega-1)*h2+r0+vacuum
            if curvature_term > 0.:
                u = curvature_term**(-.5)
                rows[f'fixed_EW_target_{H0}_{omega}'] = evaluate(
                    History(u, omega*h2*u**3, r0*u**4, vacuum))
            else:
                rows[f'fixed_EW_target_{H0}_{omega}'] = dict(
                    score_status='no positive closed radius at prescribed densities')
            # Keep the partial dust normalization fixed and solve for vacuum.
            u = (f_partial/(omega*h2))**(1/3)
            vacuum = (1-omega)*h2+1/u**2-r0
            rows[f'fixed_partial_dust_{H0}_{omega}'] = evaluate(
                History(u, f_partial, r0*u**4, vacuum))
        vacuum = .30*PS_DENSITY_PER_ALPHA/epsilon_s
        for omega in (.30, .34, .36, .38):
            curvature_term = (omega-1)*h2+r0+vacuum
            if curvature_term > 0.:
                u = curvature_term**(-.5)
                rows[f'fixed_alpha_point3_{H0}_{omega}'] = evaluate(
                    History(u, omega*h2*u**3, r0*u**4, vacuum))
            else:
                rows[f'fixed_alpha_point3_{H0}_{omega}'] = dict(
                    score_status='no positive closed radius at prescribed densities')
        # Fixed dust and exact alpha simultaneously. Retain all positive
        # roots of the present Friedmann equation without a distance fit.
        for dust_label, dust in [('partial', f_partial), ('full', 1.)]:
            roots = np.roots([h2-r0-vacuum, 0., 1., -dust])
            radii = sorted(float(root.real) for root in roots
                           if abs(root.imag) < 1.e-11 and root.real > 0.)
            for i, u in enumerate(radii):
                rows[f'exact_alpha_and_{dust_label}_dust_{H0}_{i}'] = evaluate(
                    History(u, dust, r0*u**4, vacuum))
    # The all-radius bound remains valid with either a fixed present radiation
    # density or the older fixed Q161 radiation coefficient d.
    a_min = .02
    h_min = 67.4/scale
    xi = max(r0/(a_min*h_min**2),
             d_q/(.15**2*a_min*(1+(h_min*.15)**2)))
    factor = 2*(1-np.sqrt(a_min))/np.sqrt(1+xi)
    assert factor > 1.
    q_angle_ratio = rows['full_Q161']['CMB_to_kinematic']
    assert q_angle_ratio > 1.
    radius_light_at_z1_lower_over_u0 = .5*np.sin(
        2*(1-np.sqrt(.5))*np.arctan(1/(.9*(70/scale)))/np.sqrt(1+xi))
    assert radius_light_at_z1_lower_over_u0 > 1/(1+Z_STAR)
    return dict(rows=rows, junction=verify_junction(q), uniform_factor=factor,
                standard_radiation=r0, frozen_legacy_coefficient=d_q,
                relative_radiation_ceiling=xi,
                radius_light_at_z1_lower_over_u0=radius_light_at_z1_lower_over_u0)


if __name__ == '__main__':
    print(json.dumps(run(), indent=2, allow_nan=False))
