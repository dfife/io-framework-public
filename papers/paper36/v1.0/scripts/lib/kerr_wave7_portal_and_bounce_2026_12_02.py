"""Audit the aligned singlet portal and source-free homogeneous bounce transfer."""
import argparse
import json
from math import pi
from pathlib import Path

import mpmath as mp
import numpy as np
from scipy.constants import c, parsec
from scipy.integrate import quad
from scipy.special import beta as beta_fn

from kerr_cyclic_zero_mode_wave4_verify_2026_12_02 import pmns, verify
from kerr_cyclic_zero_mode_wave4_2026_12_02 import ROOT, mass_splits, splits_from_lab

mp.mp.dps = 80
VEV = mp.mpf('246.22')
MW = mp.mpf('80.377')
MZ = mp.mpf('91.1876')
ALPHA = 1/mp.mpf('137.035999')
LEPTON = [mp.mpf(x) for x in ('.00051099895', '.1056583755', '1.77686')]
EL = mp.diag([mp.sqrt(2)*m/VEV for m in LEPTON])
LIMITS = [1.5e-13, 5.6e-8, 4.2e-8]
EDGES = [(0,1), (0,2), (1,2)]
PREF = [mp.mpf(x) for x in ('1', '.1782', '.1739')]


def maximum(matrix):
    return max(abs(entry) for entry in matrix)


def ggamma(x):
    if x == 0:
        return x
    return -x*(2*x*x + 5*x - 1)/(4*(1-x)**3) - 3*x**3*mp.log(x)/(2*(1-x)**4)


def frame(row):
    lab = row["terrestrial"]["lab"]
    theta = row["cosmo"]["theta0"]
    delta = np.deg2rad(row["terrestrial"]["delta"])
    u = pmns(lab[:3], delta)
    h = (u*mass_splits(*splits_from_lab(lab))) @ u.conj().T
    rephase = np.diag([1, h[0,1]/abs(h[0,1]), 1])
    h = rephase@h@rephase.conj().T
    pair = h[1,2]*h[2,0]
    p = pair.real
    q = (abs(h[0,2])**2-abs(h[1,2])**2)/2
    angles = (np.arctan2(q,p)+np.array([-1,1])*np.arccos(pair.imag/(np.tan(theta)*np.hypot(p,q))))/2

    def rotation(a):
        return np.array([[np.cos(a),-np.sin(a),0],[np.sin(a),np.cos(a),0],[0,0,1]])
    # Recover the representative used in the retained positive reconstruction.
    def orient(a):
        r = rotation(a)
        g = r @ h @ r.T
        return abs(g[0,1]*g[1,2]*g[2,0]*np.exp(-1j*theta)-row["cosmo"]["b"]/2), g
    angle = min(angles, key=lambda a: orient(a)[0])
    if orient(angle)[1][0,1].real < 0:
        angle = -angle
    entries = [mp.mpf(str(x))*mp.mpf('1e-12')
               for x in verify(row)["positive_texture_entries_meV"]]
    a,b,d,e,f,g = entries
    mass = mp.matrix([[a,e,0],[0,b,f],[g*mp.exp(1j*mp.mpf(str(theta))),0,d]])
    angle = mp.mpf(str(angle))
    charged = mp.matrix([[mp.cos(angle),-mp.sin(angle),0],
                         [mp.sin(angle),mp.cos(angle),0],[0,0,1]])
    values, u = mp.eighe(charged.H*mass*mass.H*charged)
    return values, u, angle


def pdg(u):
    x2 = abs(u[0,1])**2/(1-abs(u[0,2])**2)
    y2 = abs(u[0,2])**2
    z2 = abs(u[1,2])**2/(1-y2)
    base = mp.sqrt(x2*(1-x2)*z2*(1-z2)*y2)
    j = mp.im(u[0,0]*u[1,1]*mp.conj(u[0,1]*u[1,0]))
    co = (abs(u[1,0])**2-x2*(1-z2)-(1-x2)*z2*y2)/(2*base)
    si = j/(base*(1-y2))
    return mp.atan2(si, co)


def rates(amplitudes):
    return [float(factor*(3*ALPHA/(2*mp.pi))*abs(amplitudes[i,j])**2)
            for (i,j), factor in zip(EDGES, PREF)]


def benchmark(mass, y, values, u):
    mass = mp.mpf(mass)
    y = mp.mpf(y)
    d = VEV*y/mp.sqrt(2)
    # The chosen singular values make the exact 2x2 electroweak mass blocks
    # share the desired light masses, including finite v/M.
    sig2 = [x*(mass**2+d**2-x)/(d**2-x) for x in values]
    heavy = [mass**2+d**2+s-x for s,x in zip(sig2, values)]
    p = [(d**2-x)/(z-x) for x,z in zip(values,heavy)]
    threshold = [y*y/((1+s/mass**2))*(mp.mpf(5)/8-mp.mpf(3)/4*mp.log1p(s/mass**2))
                 for s in sig2]
    light_y2 = [y*y*s/(mass**2+s) for s in sig2]
    running = [mp.mpf(3)/2*mp.log(mass/MZ)*coupling for coupling in light_y2]
    # Drop diagonal pieces when reporting the induced off-diagonal entries.
    dy = u*mp.diag([a+b for a,b in zip(threshold,running)])*u.H*EL/(16*mp.pi**2)
    anti = mp.zeros(3)
    for i,j in EDGES:
        anti[i,j] = (EL[i,i]**2+EL[j,j]**2)/(EL[j,j]**2-EL[i,i]**2)*dy[i,j]/EL[j,j]
        anti[j,i] = -mp.conj(anti[i,j])
    shifted_u = (mp.eye(3)-anti)*u
    theta_change = pdg(shifted_u)-pdg(u)
    tree_light = u*mp.diag([mp.sqrt(1-k) for k in p])
    gims = [(1-k)*ggamma(x/MW**2)+k*ggamma(z/MW**2) for x,z,k in zip(values,heavy,p)]
    lfv = rates(u*mp.diag(gims)*u.H)
    return {
        "M_GeV": float(mass), "Y": float(y),
        "max_sigma_over_M": float(mp.sqrt(max(sig2))/mass),
        "max_tau_Yukawa_leakage_to_mZ": float(max(abs(dy[i,2]) for i in (0,1))),
        "max_tau_threshold_alone": float(max(abs((u*mp.diag(threshold)*u.H*EL)[i,2])
                                             for i in (0,1))/(16*mp.pi**2)),
        "max_tau_charged_rotation": float(max(abs(anti[i,2]) for i in (0,1))),
        "max_unitary_PMNS_leakage_only": float(maximum(shifted_u-u)),
        "phase_shift_leakage_degree": float(theta_change*180/mp.pi),
        "max_tree_CC_nonunitary_shift": float(maximum(tree_light-u)),
        "max_eta_diag": float(max((u*mp.diag(p)*u.H)[i,i].real for i in range(3))/2),
        "Br_mu_e_tau_e_tau_mu": lfv,
    }


def counterexample(mass, y1, y2, angle):
    # Sigma corrections here are negligible for this one-loop dipole witness.
    # In the e-mu block the two active-heavy singular vectors are at 45 degrees.
    d = [VEV*y/mp.sqrt(2) for y in (y1,y2)]
    p = [z**2/(mass**2+z**2) for z in d]
    a = mp.sin(angle)*mp.cos(angle)*(p[0]*ggamma((mass**2+d[0]**2)/MW**2)
                                     -p[1]*ggamma((mass**2+d[1]**2)/MW**2))
    return {"M_GeV": mass, "y": [y1,y2], "Br_mu_e": float(3*ALPHA/(2*mp.pi)*abs(a)**2),
            "charged_rotation_degree": float(angle*180/mp.pi),
            "eta_mumu": float((p[0]*mp.sin(angle)**2+p[1]*mp.cos(angle)**2)/2)}


def transfer(stiff, xmax):
    # x=a/a_B, z=1/x, F=x^-4[(1-q)+q/x²]. Integrable square-root near x=1.
    def integrand(u):
        if u == 0:
            return 2/np.sqrt(4+2*stiff)
        z = 1-u*u
        a = (1-stiff) + stiff*z*z
        return (2*u/np.sqrt(a*(1-z**4*a)))
    return quad(integrand,0,np.sqrt(1-1/xmax),epsabs=2e-10,epsrel=2e-10)[0]


def thermal_rows():
    m_planck_gev = 1.22089e19
    h_planck = 1.854858e43
    rho_c = .41*m_planck_gev**4
    hc = np.sqrt(8*pi*.41/3)*h_planck
    rows = []
    for ratio in (1, .1, .01, 1.e-10):
        # At the same total bounce density, ratio is the share going into
        # adiabatic thermal radiation at the bounce.
        temp = (30*ratio*rho_c/(pi*pi*106.75))**.25
        a_b = (2.7255*8.617333262e-14/temp)*(3.909/106.75)**(1/3)
        rows.append(dict(f_r=ratio,T_b_GeV=temp,a_b=a_b,a_b_over_a_eq=a_b*3400,
                         velocity_1e_minus4_per_Hpl_jitter=h_planck*(a_b/1.e-4)**3,
                         velocity_1e_minus4_over_H0=h_planck*(a_b/1.e-4)**3/(68e3/(1e6*parsec)),
                         I_to_a1e_minus4=transfer(1-ratio,1.e-4/a_b)))
    exact = beta_fn(.25,.5)/4
    assert abs(transfer(0,1.e25)-exact)<3e-11
    assert abs(transfer(1,10)-np.arccosh(1000)/3)<3e-10
    # Source-free scalar in a stiff background until x_reheat, then radiation
    # with the same density at transition, ignoring the remaining spectator stress.
    delayed = []
    for x in (2., 10., 100., 1e6):
        # Radiation: x_reheat^-6 (x_reheat/x)^4, and LQC factor.
        radiation = quad(lambda z: 1/np.sqrt(1-z**4/x**6),0,1,epsabs=1e-13)[0]
        delayed.append(dict(reheat_a_over_aB=x,I_stiff=np.arccosh(x**3)/3,
                            I_radiation=radiation,I_total=np.arccosh(x**3)/3+radiation))
    G_1MeV = 10.75
    rho_bbn = pi*pi/30*G_1MeV*1e-12
    mreduced = m_planck_gev/np.sqrt(8*pi)
    q = (h_planck/hc)**2/4
    return dict(Hc_per_sec=hc,H_pl_per_sec=h_planck,I_radiation=exact,
                energy_fraction_per_Hpl_squared=q,
                backreacted_unit_Hpl_theta_drift=transfer(q,1.e25)*h_planck/hc,
                radiation_theta_drift_per_Hpl=exact*h_planck/hc,
                radiation_plus_stiff=rows, stiff_then_radiation=delayed,
                BBN_R_over_Mpl_squared_unit_trace_fraction=rho_bbn/mreduced**4)


def perturbation_topologies():
    # Marginal vertex valences for the electroweak gauge-Yukawa theory.
    # The overall two-fermion/scalar vertex has I_F=V_FF-1, etc. Contract
    # lengths through L=I-V+1, then count powers of loop momenta.
    return [{"loops": loops, "mass_insertions": k,
             "Yukawa_vertex_degree": -k,
             "fermion_2pt_degree": 1-k,
             "fermion_kinetic_coefficient_degree": -k}
            for loops in (1,2) for k in range(3)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    wave5 = json.loads((ROOT/"data/profile_seeds/kerr_cyclic_zero_mode_wave5_equal_step_joint_results_2026_12_02.json").read_text())
    rows = {}
    for tag in ("SKoff", "SKyes"):
        row = wave5["rows"][f"fixed|{tag}"]["retained"]
        values,u,angle = frame(row)
        phase = float(pdg(u)*180/mp.pi)%360
        assert abs(phase-row["terrestrial"]["delta"]) < 2e-4, (tag,phase)
        scan = [benchmark(m,y,values,u) for m in (200,500,1000,3000,10000)
                for y in ('1e-6','1e-4','.001','.01','.03','.1','.3','1')]
        rows[tag] = {"verified_phase_degree": phase, "scan": scan,
                     "nonuniversal_counterexample": counterexample(1000,.1,.01,angle)}
    out = {
        "portal": rows, "LFV_limits_mu_e_tau_e_tau_mu": LIMITS,
        "thermal_transfer": thermal_rows(),
        "superficial_UV_degrees": perturbation_topologies(),
    }
    args.output.write_text(json.dumps(out,indent=2,allow_nan=False)+"\n")
