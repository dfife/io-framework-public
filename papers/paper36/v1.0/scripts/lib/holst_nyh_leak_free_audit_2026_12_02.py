"""Reproduce the 2/3-Holst normalization background and radial comparisons."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from math import asin, asinh, cos, exp, log, pi, sqrt
from types import SimpleNamespace

import numpy as np
from scipy.integrate import solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq

import holst_birth_equal_step_2026_12_02 as birth
import holst_cyclic_causal_collar_2026_12_02 as radial
import holst_ridge_friedmann_collar_2026_12_02 as background


F_EFF = sqrt(2 / 3)
KG = F_EFF**2 / 6
# These modules are private to this fresh process. In particular the radial
# Numba kernels specialize their global scalar normalization on first use.
birth.KG = background.KG = KG
radial.F_HOLST = background.F_HOLST = F_EFF
CURVATURES = (.0002, .002)


class EqualStep(birth.EqualStep):
    def evolve(self, kappa_frac, tol):
        def rhs(n, state):
            a = exp(n)
            theta, velocity, _ = state
            hubble = sqrt(self.friedmann(a,theta,velocity))
            force = self.value_force(theta)[1]+self.relic(a,theta)[2]
            return velocity/hubble,-3*velocity-force/(2*KG*hubble),sqrt(self.kappa)/(a*hubble)

        scale = 1.
        for _ in range(24):
            self.kappa = kappa_frac*scale
            track = solve_ivp(rhs,(log(1.e-4),0.),(self.theta_i,0.,0.),
                              method="DOP853",rtol=tol,atol=tol/100,max_step=.15,dense_output=True)
            assert track.success
            theta, velocity, _ = track.y[:,-1]
            result = self.friedmann(1.,theta,velocity)
            # The composition includes adaptive integrations through the spline.
            # Guard the physical closure separately rather than force convergence below that noise.
            if abs(result-scale) < max(2.e-11, 20*tol)*max(1.,abs(result)):
                return track,result
            scale = result
        raise RuntimeError("Friedmann curvature normalization did not settle")


birth.EqualStep = EqualStep


def solve(case, high_accuracy=False):
    name, gamma, kappa, solar_offset, atmospheric_offset = case
    atmospheric, angles, _ = birth.INPUTS[name]
    d21 = birth.D21 + solar_offset
    d31 = atmospheric + atmospheric_offset
    grid, tol = (1201, 7.e-12) if high_accuracy else (601, 4.e-11)
    data, model, trajectory, h2, cap = birth.root_solution(d21, d31, asinh(1 / gamma),
                                                            kappa, grid, tol)
    theta, velocity, _ = trajectory.y[:, -1]
    value, gradient = model.value_force(theta)
    relic_force = model.relic(1., theta)[2]
    h = sqrt(h2)
    kinetic = KG * velocity**2
    kinetic_n = 2 * KG * velocity * (-3 * velocity - (gradient + relic_force) / (2 * KG * h))
    potential_n = gradient * velocity / h
    data.update(
        set=name, gamma=gamma, kappa=kappa, offsets=[solar_offset, atmospheric_offset],
        d21=d21, d31=d31, scalar_w_a=-2 * (value * kinetic_n - kinetic * potential_n)
                                     / (kinetic + value)**2,
        work_relative_residual=birth.work_balance(model, trajectory),
    )
    w = lambda n: eos(model, trajectory.sol(n))
    data["w_a_backward_error"] = abs(data["scalar_w_a"]
                                    + (3*w(0.)-4*w(-.0001)+w(-.0002))/.0002)
    return data, model, trajectory, h2, cap, np.array(angles)


def eos(model, state):
    kinetic = KG * state[1]**2
    value = model.value_force(state[0])[0]
    return (kinetic - value) / (kinetic + value)


def one_row(case):
    central = case[-2:] == (0., 0.)
    data, model, trajectory, h2, cap, angles = solve(case, central)
    data["flavor"] = birth.flavor(model, angles, 2801 if central else 1601)
    data["flavor_count"] = len(data["flavor"])
    if central:
        theta, velocity, _ = trajectory.y[:, -1]
        kappa = model.kappa = data["kappa"]
        original = birth.collar.DUST_TAPER, birth.collar.MATTER_EDGE
        scale = min(1., sqrt(kappa / .002))
        try:
            birth.collar.DUST_TAPER, birth.collar.MATTER_EDGE = np.array(original) * scale
            geometry = radial.attach(model, theta, velocity/sqrt(h2), .90,
                                     70000., (.35,.80), sqrt(h2))
        finally:
            birth.collar.DUST_TAPER, birth.collar.MATTER_EDGE = original
        geometry["parent_mass_kg"] /= sqrt(h2)
        geometry["chi_cmb"] = data["chi_lss"]
        geometry["dust_margin_with_relic_and_photon_E8"] = (
            geometry["dust_margin_in_8pi_units"]-3*(data["Omega_nu"]+data["Omega_photon"])/kappa)
        assert geometry["dust_margin_with_relic_and_photon_E8"] > 0
        data["collar"] = geometry
    # The out-of-bracket scan is a numerical completeness control. It spans
    # the periodic real-spectrum domain and does not prove global uniqueness.
    ti = data["theta_i"]
    xs = np.linspace(0., cap*(1-1.e-8), 61 if central else 25)
    residual = []
    for x in xs:
        trial = birth.EqualStep(x, data["d21"], data["d31"], ti, 241)
        track, _ = trial.evolve(data["kappa"], 1.e-9)
        residual.append((1+cos(ti))*birth.ratio(x,data["d21"],data["d31"])
                        - 1 - cos(track.y[0,-1]))
    data["root_scan"] = dict(nodes=len(xs), brackets=[
        [float(left),float(right)] for left,right,r,s in
        zip(xs[:-1],xs[1:],residual[:-1],residual[1:]) if r*s < 0
    ])
    return data


def radial_row(job):
    kappa, cells, phase_dt, uniform, present = job
    data, model, trajectory, h2, _, _ = solve(("supplied",birth.GAMMAS[0],kappa,0.,0.), True)
    model.critical *= h2
    model.photon /= h2
    model.dust /= h2
    model.vacuum.c /= h2
    model.v2 /= h2
    model.v4 /= h2
    model.kappa = kappa
    today = trajectory.y[:, -1].copy()
    today[1] /= sqrt(h2)
    radial.solve_today = lambda *_: (model, SimpleNamespace(y=today[:,None]))
    radial.homogeneous = reference_dust_homogeneous
    if present:
        result = radial.run(kappa,cells,3.119,.995,limit=1_000_000,width=(.17,.94),
                            method="fixed",use_dop=True,phase_dt=phase_dt)
    else:
        result = late_radial(model,today,cells,phase_dt,uniform)
    result["H0"] = data["H0"]
    result["theta_today"] = data["theta0"]
    result["m1_meV"] = data["m1_meV"]
    result["present_run"] = present
    return result


def reference_dust_homogeneous(model, theta, velocity):
    """Wave 4 dust comparator with the changed scalar force coefficient."""
    dust = 1+model.kappa-model.value_force(theta)[0]-KG*velocity**2

    def rhs(_, state):
        a, expansion, field, speed, _ = state
        value, force = model.value_force(field)
        return (expansion,-a/2*(dust/a**3+4*KG*speed**2-2*value),
                speed,-3*expansion/a*speed-force/(2*KG),sqrt(model.kappa)/a)

    def turn(_, state):
        return state[1]

    turn.terminal = True
    turn.direction = -1
    track = solve_ivp(rhs,(0.,20000.),(1.,1.,theta,velocity,0.),method="DOP853",
                      max_step=.30,rtol=4.e-12,atol=6.e-14,events=turn,dense_output=True)
    assert track.status == 1
    a, _, _, _, chi = track.y[:,-1]
    return (float(track.t[-1]),float(a),float(chi)),track


def late_radial(model, today, cells, phase_dt, uniform):
    kappa = model.kappa
    ref, track = reference_dust_homogeneous(model,*today[:2])
    a0 = .26*ref[1]
    t0 = brentq(lambda t: track.sol(t)[0]-a0,0.,ref[0])
    _, expansion, theta, velocity, chi = track.sol(t0)
    h0 = a0/sqrt(kappa)
    h = expansion/a0
    expansion0 = h0*h
    core_radius,width = .995,(.17,.94)
    parent = 1.03*max(ref[1]/a0,1+expansion0**2)
    model.kappa = 1/expansion0**2
    geometry = (None if uniform else
                radial.attach(model,theta,velocity/h,core_radius,parent,width,h))
    if geometry is not None:
        geometry["parent_mass_kg"] /= h
    model.kappa = kappa
    x = np.linspace(0.,pi,16385)
    collar_args = (theta,velocity*h0,0. if uniform else core_radius,width)
    phi, speed, grad = radial.sources(x,*collar_args)
    coefficients = model.vacuum.c.copy()
    potential = np.array([radial.potential(f,coefficients,model.v2,model.v4,h0)[0] for f in phi])
    dust = 3*(1+expansion0**2)-(speed**2+grad**2)/2-potential
    assert min(dust)>0.
    spline = CubicSpline(np.arange(len(x),dtype=float),dust*np.sinc(x/pi)**2)
    rest = np.vstack([spline.c.T,spline.c.T[-1]]).copy()
    local_ref = (ref[0]-t0,ref[1],ref[2]-chi)
    result = radial.fixed_control(cells,3.119,h0,collar_args,coefficients,model,rest,
                                  local_ref,1_000_000,0.,expansion0,phase_dt,True)
    return dict(kappa=kappa,n=cells,extent=3.119,core=pi-asin(core_radius),
                profile_width=width,parent_mu=parent,initial_slice=geometry,reference=ref,
                init_a=a0,init_time_H0=t0,init_theta=theta,init_theta_vel=velocity,
                init_expansion=expansion0,init_remaining_theta_horizon=local_ref[2],
                local_ref=local_ref,phase_dt_H0=phase_dt,uniform=uniform,
                max_coordinate_a_historical=result["a_center"]*a0,
                fraction_a_difference=result["a_center"]*a0/ref[1]-1,
                fraction_time_difference=result["t_H0"]/local_ref[0]-1,**result)


def quantum_comparison():
    case = ("supplied",birth.GAMMAS[0],.0002,0.,0.)
    data, model, _, scale, _, angles = solve(case,True)
    planck = 2.435e27
    width = F_EFF*planck
    q = 1/6
    vev = 246.e9
    rows = []
    for texture in birth.flavor(model,angles,2801):
        u, y = (np.array(texture[name])*1.e-3 for name in ("u_meV","y_meV"))
        r = np.r_[1.,np.cumprod((y/u)[:2])]
        ell = u/r
        null_log = np.dot(ell**2,r**2-np.roll(r,-1)**2)/(144*pi**2*width**2
                              *np.linalg.norm(1/ell)*np.linalg.norm(1/r))
        difference = y*y-u*u
        ew_log = q*2*difference/(32*pi**2*vev**2*width)
        theta_contact_log = 3*q*sum(difference)/(32*pi**2*planck**2*width)
        rows.append(dict(delta_deg=texture["delta_deg"],ridge_mass_eV_per_log=null_log,
                         light_left_current_max_GeV_inverse_per_log=1.e9*max(abs(ew_log)),
                         contact_current_GeV_inverse_per_log=1.e9*theta_contact_log))
    h0_eV = data["H0"]*1000/birth.MPC*6.582119569e-16
    theta_dot = abs(data["theta_dot_over_H0"])*h0_eV
    cs_reference = 1/(768*pi**2*width)
    return dict(f_eff_GeV=width/1.e9, abs_theta_dot_eV=theta_dot,
                cosmic_boost_spin_eV=1.23e-3*theta_dot,
                min_oscillation_mass_eV=sqrt(model.v2/(KG*scale))*h0_eV,
                cs_reference_GeV_inverse=cs_reference*1.e9,
                cs_reference_wave_parameter_100Hz=4.135667697e-13*cs_reference
                                                   *width*theta_dot/planck**2,
                flavors=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("central","sensitivity","radial","present","quantum"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--present-cells", type=int, nargs="+", default=(512,1024,1536))
    parser.add_argument("--present-curvatures", type=float, nargs="+", default=(.02,))
    args = parser.parse_args()
    if args.task == "quantum":
        print(json.dumps(quantum_comparison(),default=lambda value:value.tolist()))
        return
    if args.task in ("central","sensitivity"):
        cases = [
            (name,gamma,kappa,d21,d31) for name,(_,_,extent) in birth.INPUTS.items()
            for gamma in birth.GAMMAS for kappa in CURVATURES
            for d21 in (0.,-.20e-5,.21e-5) for d31 in (0.,*extent)
            if (d21 == d31 == 0.) == (args.task == "central")
        ]
        worker = one_row
    else:
        cases = ([(kappa,cells,.32,False,True)
                  for kappa in args.present_curvatures for cells in args.present_cells]
                 if args.task == "present" else [
            (kappa, cells, phase_dt, uniform, False)
            for kappa in (.01,.02,.05) for cells,phase_dt in ((256,.40),(384,.30))
            for uniform in (False,True)
        ])
        worker = radial_row
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(worker,cases):
            print(json.dumps(row, default=lambda value:value.tolist()), flush=True)


if __name__ == "__main__":
    main()
