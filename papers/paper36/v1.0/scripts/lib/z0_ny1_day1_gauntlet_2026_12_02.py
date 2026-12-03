"""Reproduce the specified aligned portal and dilute-reheating diagnostics."""

import argparse
import json
from pathlib import Path

import numpy as np
import sympy as sp
from scipy.integrate import quad
from scipy.special import beta, zeta

from cyclic_dirac_electroweak_threshold_2026_12_01 import finite_threshold

MPL = 2.435e18
VEV = 246.22
W_MASS = 80.377
HIGGS = 125.25
GF = 1.1663787e-5
GS = 106.75
FA = np.sqrt(2 / 3) * MPL
EV = 1e-9  # GeV
Y_FLOOR = 1e-6
Y_EFT_CHECK = 2e-7
ALPHA_EM = 1 / 137.035999177


def archive(path):
    record = json.loads(path.read_text())
    rows = record["cases"]
    result = []
    for row in rows:
        if row["gamma"] > 0.25:
            continue
        for item in row["flavor"]:
            u, y = 1e-3 * np.array(item["u_meV"]), 1e-3 * np.array(item["y_meV"])
            result.append(dict(u=u, y=y, theta=row["theta0"], initial=row["theta_i"],
                               alpha=np.deg2rad(item["alpha_deg"])))
    return result


def matrix(u, y, theta):
    value = np.diag(u).astype(complex)
    value[(0, 1, 2), (1, 2, 0)] = y * np.array([1, 1, np.exp(1j * theta)])
    return value


def spectral_inputs(item, theta):
    m = matrix(item["u"], item["y"], theta)
    dm = np.zeros_like(m)
    dm[2, 0] = 1j * m[2, 0]
    h = m @ m.conj().T
    dh = dm @ m.conj().T + m @ dm.conj().T
    np.fill_diagonal(dh, 0.)  # Exactly constant diagonal in the one-corner frame.
    eig, transform = np.linalg.eigh(h)
    eig = eig.clip(0)
    derivative = np.diag(transform.conj().T @ dh @ transform).real
    c, s = np.cos(item["alpha"]), np.sin(item["alpha"])
    rotate = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    d = rotate.T @ dh @ rotate
    np.testing.assert_allclose(d.diagonal(), 0, atol=1e-20)
    np.testing.assert_allclose(np.trace(h @ dh), 0, atol=1e-21)
    wave_spurion = np.diag(rotate.T @ (h @ dh + dh @ h) @ rotate).real
    determinant_factor = (np.prod(item["u"]))**2
    assert np.allclose(np.prod(eig), 2 * determinant_factor * (1 + np.cos(theta)), rtol=1e-12)
    safe_eig = np.maximum(eig, 1e-140)
    cw = -np.sum(eig**2 * (np.log(safe_eig) - 1.5)) / (16 * np.pi**2)
    cw_derivative = -np.sum(2 * eig * (np.log(safe_eig) - 1) * derivative) / (16*np.pi**2)
    return dict(h=h, dh=dh, eig=eig, wave_spurion=wave_spurion,
                determinant_factor=determinant_factor, cw=cw, cw_derivative=cw_derivative)


def symbolic_heavy():
    # The heavy eigenvalue expansion at fixed d is obtained from its exact quadratic.
    z, M, d, v, q2 = sp.symbols("z M d v q2", positive=True)
    A = M**2 + d**2
    a = M**2 / A
    b = a * (1-a) / A
    c = (1-2*a) * b / A
    eigen = A + a*z + b*z**2 + c*z**3
    eq = sp.Poly(eigen**2 - (A+z)*eigen + d**2*z, z)
    assert all(sp.simplify(eq.nth(i)) == 0 for i in range(4))
    loga = sp.log(A/q2)
    coeff = 2*A*(loga-1)*c + 2*loga*a*b + a**3/(3*A)
    assert sp.simplify(coeff.subs(d, 0) - 1/(3*M**2)) == 0
    # Evaluate the physical h derivative with d(h)=d(v)*h/v.
    return sp.lambdify((M, d, q2), (coeff, d * sp.diff(coeff, d)), "numpy")


def charges_ti_pt(dh, dl):
    # Approximate Damour–Donoghue charges, pure-element Ti/Pt comparator.
    dg = 2 * dh / 9
    de = ALPHA_EM/(2*np.pi) * 20 * dh
    # This suppresses accidental cancellation between photon matching thresholds.
    em_lepton = ALPHA_EM/(2*np.pi) * 4/3 * np.sum(np.abs(dl), axis=-1)
    dme = dh + dl[..., 0]
    qm_ti, qm_pt = -.01028, -.00695
    qe_ti, qe_pt = .00204, .00409
    dq_me = 5.5e-4*(22/47.9 - 78/195.1)
    dgstar = dg + .093*(dh-dg) + .00027*de
    earth = dgstar - .010*(dh-dg) + .002*de + .00025*(dme-dg)
    difference = (dh-dg)*(qm_ti-qm_pt) + de*(qe_ti-qe_pt) + (dme-dg)*dq_me
    eta = np.abs(earth * difference)
    eta_envelope = ((np.abs(earth) + .002*em_lepton) *
                    (np.abs(difference) + abs(qe_ti-qe_pt)*em_lepton))
    return dict(d_quark=dh, d_gluon=dg, d_alpha=de, d_alpha_lepton_envelope=em_lepton,
                d_electron=dme, eta=eta, eta_envelope=eta_envelope)


def thermal_portal(M, y, scale, largest_phase_mass, largest_phase_vertex, helicities):
    # Pair energy normalized to the radiation density of one neutrino species.
    d2 = (VEV*y/np.sqrt(2))**2
    s = scale * largest_phase_mass
    heavy = np.hypot(M, s)
    y_light = y * s / heavy
    y_heavy = y * M / heavy
    expanded = np.sqrt(np.pi**2*GS/90)
    rate_ratio = y_heavy**2 * MPL / (16*np.pi * expanded * heavy)
    # Use unit coefficient, and also quote the result times ten as a sensitivity.
    # This is a light-Yukawa diagnostic, not a full thermal collision integral.
    dilution = (10.75/GS)**(4/3)
    hi_T_light = dilution * helicities * y_light**2 * MPL /(expanded * 100)
    # Equilibrium-parent Maxwell–Boltzmann energy-injection integral.
    g_chiral = scale * largest_phase_vertex / FA
    gamma_decay = g_chiral**2 * heavy/(32*np.pi)
    decays_to_light = (dilution/(7*np.pi**2/120) * 4*helicities/(4*np.pi**2*expanded) *
                      15*np.pi/2 * gamma_decay * MPL/heavy**2)
    return dict(y_light_max=y_light, heavy_Gamma_over_H=rate_ratio,
                high_T_light_unit_rate_delta_neff=hi_T_light,
                equilibrium_heavy_scalar_decay_delta_neff=decays_to_light,
                direct_higgs_decay_delta_neff=7.5e-12*helicities*(
                    y_light * VEV/np.sqrt(2)/EV/.1)**2)


def point(item, M, y, coefficient, early=None):
    theta = item["theta"]
    now = spectral_inputs(item, theta)
    vacuum = spectral_inputs(item, 0)
    d = VEV*y/np.sqrt(2)
    factor = np.hypot(M, d)/d * EV
    m_hard2 = M*M + factor**2 * now["eig"]
    det_delta = 2*now["determinant_factor"] * (np.cos(theta)-1) * factor**6
    det_slope = -2*now["determinant_factor"] * np.sin(theta) * factor**6
    coeff, dc_dlogv = coefficient(M, d, M*M)
    heavy_cw = -3*coeff*det_delta/(16*np.pi**2*EV**4)
    h2_slope = -y**2*M*M/(8*np.pi**2)*det_slope/np.prod(m_hard2)
    dH_h2 = np.sqrt(3)*h2_slope/HIGGS**2
    # Broken-phase one-loop mixed tadpole with the heavy series and the exact leading light masses.
    heavy_mixed = -3*dc_dlogv*det_slope/(16*np.pi**2)
    light_mixed = 4*M*M/(M*M+d*d) * now["cw_derivative"]*EV**4
    dH = -np.sqrt(3)*(heavy_mixed+light_mixed)/(VEV**2*HIGGS**2)
    dlep = -np.sqrt(3)*.75*y**2/(16*np.pi**2)*now["wave_spurion"]*(factor/M)**4
    c_match = charges_ti_pt(dH, dlep)
    result = dict(
        heavy_vacuum_ev4=heavy_cw,
        heavy_over_light=heavy_cw/(now["cw"]-vacuum["cw"]),
        dH_H2_power=dH_h2,
        d_charged_Z_wave_e=dlep[0],
        d_charged_Z_wave_mu=dlep[1],
        d_charged_Z_wave_tau=dlep[2],
        higgs_mixing=abs(dH)*VEV/(np.sqrt(2)*MPL),
        heavy_active_probability=d*d/(M*M+d*d),
        **c_match,
    )
    if early is not None:
        phase_mass, phase_vertex = early
        result.update(thermal_portal(M, y, factor, phase_mass, phase_vertex, 3))
    return result


def phase_scale_box(item):
    u, hop = item["u"], item["y"]
    # Frobenius bound over every phase, no assumed early time history.
    norm = np.linalg.norm(np.r_[u, hop])
    # Symmetric half-link derivative in uniform-link basis.
    derivative = norm / 6
    # Also covers an alternative fixed one-corner operator with global phase half-link removed.
    return norm, max(derivative, abs(hop[2]))


def verification(item, coefficient):
    import mpmath as mp

    with mp.workdps(105):
        r = spectral_inputs(item, item["theta"])
        # Independent high-precision exact eigenvalue check excludes a Taylor-subtraction artifact.
        M, y, theta = mp.mpf(10000), mp.mpf("1e-6"), mp.mpf(str(item["theta"]))
        d = mp.mpf(str(VEV))*y/mp.sqrt(2)
        scale = mp.sqrt(M*M+d*d)/d * mp.mpf("1e-9")
        u, hop = [mp.mpf(str(x))*scale for x in np.r_[item["u"],item["y"]]][:3], [
            mp.mpf(str(x))*scale for x in item["y"]]
        def exact(angle):
            mat = mp.matrix([[u[0], hop[0],0], [0,u[1],hop[1]], [hop[2]*mp.exp(1j*angle),0,u[2]]])
            ss = mp.eighe(mat*mat.H,eigvals_only=True)
            positive = [(M*M+d*d+x+mp.sqrt((M*M+d*d+x)**2-4*d*d*x))/2 for x in ss]
            return -mp.fsum(x*x*(mp.log(x/(M*M))-mp.mpf("1.5")) for x in positive)/(16*mp.pi**2)
        v = (exact(theta)-exact(0))*mp.mpf("1e36")
        approximation = point(item,10000,1e-6,coefficient)["heavy_vacuum_ev4"]
        assert abs(float(v)/approximation-1)<1e-11
        assert r["eig"][-1]>0
        return dict(exact_heavy_delta_ev4=float(v), series_relative_difference=float(v)/approximation-1)


def cooling_controls():
    m = .0501*EV
    E, T = .09, .03
    mu = 3*GF*.00051099895*m/(4*np.sqrt(2)*np.pi**2)
    g4 = 3/(8*MPL**2)
    n_b = 3e14 / 1.6749275e-24
    gev_inv_cm = 1.973269804e-14
    gamma = n_b * 10*GF**2*E**2/np.pi * gev_inv_cm**2 * 2.99792458e10
    nnu = 6*3*zeta(3)*T**3/(4*np.pi**2)/gev_inv_cm**3
    luminosity = 4*np.pi*(1e6)**3/3 * nnu * E * 1.602176634e-3 * gamma * (m/(2*E))**2
    br = HIGGS/(8*np.pi*.00407)*np.sum((np.array([.002,.0089,.0502])*EV/VEV)**2)
    return dict(mag_muB=mu, mass_flip_probability=(m/(2*E))**2,
                mass_rough_core_luminosity_erg_s=luminosity,
                magnetic_same_core_luminosity_comparator_erg_s=3e52*(mu/.5e-12)**2,
                ec_strength_over_GF=g4/GF,
                ec_same_core_luminosity_comparator_erg_s=3e52*(g4/(1e-4*GF))**2,
                higgs_invisible_branching_upper_reference=br)


def electroweak_radial_control(item, M, y, step):
    """Fixed Landau-gauge W/Z subgraphs under physical radial rescaling."""
    eps = VEV*y/(np.sqrt(2)*M)
    texture = np.r_[item["u"], item["y"]]

    def result(radial, theta):
        eps_now = eps*radial
        # The reused kernel takes a matched light-scale texture, but its hard
        # sterile matrix must remain fixed when differentiating the background.
        strength = np.hypot(1, eps)/np.hypot(1, eps_now)
        value = finite_threshold((texture*strength).tolist(), item["alpha"],
                                 theta, decimal_places=84, singlet_mass=str(M/radial),
                                 mixing=str(eps_now), scale=str(M/radial))
        return radial**4*(value["W"]+value["Z"])

    theta = item["theta"]
    derivative = (result(1+step,theta+step) - result(1+step,theta-step)
                  - result(1-step,theta+step) + result(1-step,theta-step))/(4*step**2)
    return -np.sqrt(3)*derivative*EV**4/(VEV**2*HIGGS**2)


def ec_controls():
    dilution = (10.75/GS)**(4/3)
    J2 = quad(lambda x: x**4*np.exp(-x)/(1+np.exp(-x)),0,75,epsabs=1e-12)[0]/(2*np.pi**2)
    assert np.isclose(J2,45*zeta(5)/(4*np.pi**2),rtol=1e-13)
    coefficient = 45 * 2/(9*np.pi) * (3/8)**2 * J2
    A = np.sqrt(np.pi**2*GS/90)
    ratio = coefficient/A
    target = 3*dilution
    freezein = target*ratio/3
    bounce_T = (30/(np.pi**2*GS)*.40920343670796056*(8*np.pi)**2)**.25
    return dict(gstar=GS, equilibrium_delta_neff=target,
                energy_rate_over_H_coefficient=ratio, formal_Tstar_GeV=MPL*ratio**(-1/3),
                reheating_temperature_for_point01_formal_GeV=MPL*(.01/freezein)**(1/3),
                delta_neff_at_reheat_GeV={str(t):freezein*(t/MPL)**3 for t in (1e14,1e16,1e17,1e18)},
                instantaneous_thermal_bounce_T_over_MPl=bounce_T,
                formal_RD_bounce_delta_neff=freezein*bounce_T**3,
                formal_flat_LQC_bounce_dilute_delta_neff=target*ratio*bounce_T**3*beta(.75,.5)/4)


def ranges(records):
    return {k:[float(np.min([item[k] for item in records])),float(np.max([item[k] for item in records]))]
            for k in records[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wave8_bank", type=Path)
    parser.add_argument("--two-loop", action="store_true")
    args = parser.parse_args()
    data = archive(args.wave8_bank)
    coefficient = symbolic_heavy()
    samples = [(M,y) for M in np.geomspace(200,1e4,17) for y in np.geomspace(1e-6,1,25)]
    points = [point(r,M,y,coefficient,phase_scale_box(r)) for M,y in samples for r in data]
    edges = {}
    for M in (200.,1000.,10000.):
        heavy = np.array([point(r,M,1e-6,coefficient)["heavy_over_light"] for r in data])
        edges[str(M)] = dict(
            one_loop_fraction_y_floor_approx={str(frac): (
                1e-6 * (np.array([heavy.min(),heavy.max()])/frac)**(1/6)).tolist()
                for frac in (1.,.01,.001)},
            soft_y={
                str(y):ranges([point(r,M,y,coefficient,phase_scale_box(r)) for r in data])
                for y in (Y_FLOOR, Y_EFT_CHECK, 1e-9)},
        )
    output = dict(textures=len(data), points=len(points), ranges=ranges(points), portal_edges=edges,
                  independent=verification(data[0],coefficient), stellar= cooling_controls(),
                  ec=ec_controls())
    if args.two_loop:
        first_row = data[:8]
        loop = {}
        for M in (200.,1000.,10000.):
            for y in (1e-6, 1e-4, 1e-3, .01, .05, .1, 1.):
                records = [finite_threshold(
                    (r["u"].tolist()+r["y"].tolist()), r["alpha"], r["theta"],
                    decimal_places=84,singlet_mass=str(M),mixing=str(VEV*y/np.sqrt(2)/M),
                    scale=str(M)) for r in first_row]
                loop[f"{M:g},{y:g}"] = ranges(records)
        output["matched_finite_2loop_ev4_first_eight_textures"] = loop
        radial = {}
        for M, y in ((200.,1e-6), (10000.,1e-6), (1000.,.05), (10000.,.1)):
            values = [electroweak_radial_control(first_row[0],M,y,t) for t in (.005,.0025)]
            radial[f"{M:g},{y:g}"] = values
        output["WZ_only_radial_dH_control"] = radial
    print(json.dumps(output,indent=2))


if __name__ == "__main__":
    main()
