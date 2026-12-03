"""Refit both fixed Immirzi values at the reviewed canonical width sqrt(2/3)."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import argparse
import json
from math import exp, log, sqrt
from pathlib import Path
from subprocess import TimeoutExpired
import tempfile
from time import monotonic
from types import SimpleNamespace

import numpy as np
from scipy.optimize import root

from kerr_cyclic_zero_mode_wave5_2026_12_02 import (
    CENTER, DS, GAMMA, GAMMA_ALT, ROOT, EqualStep, Release, RidgeBackground,
    birth_cycle, class_timeout, inventory, measure, profiled_trial, sky,
)
from kerr_cyclic_zero_mode_wave5_checks_2026_12_02 import algebraic_roots
from kerr_cyclic_zero_mode_wave4_verify_2026_12_02 import verify

WAVE5 = ROOT / "data/profile_seeds/kerr_cyclic_zero_mode_wave5_equal_step_joint_results_2026_12_02.json"
WAVE6 = ROOT / "data/profile_seeds/kerr_rival_gamma_wave6_reprofile_2026_12_02.json"
WIDTH = sqrt(2 / 3)


class WidthClosure(EqualStep):
    """The two Wave 5 closure conditions with a supplied canonical width."""

    def solve(self, source, wb, wc, guess=None):
        def evaluate(coordinate):
            light_squared = .00118 * exp(coordinate[0])
            hubble = 68. * exp(coordinate[1])
            cycle = birth_cycle(light_squared, self.splits, self.theta_i)
            model = RidgeBackground(source, hubble, wb, wc, WIDTH,
                                    self.theta_i, self.curvature, cycle)
            actual = cycle.roots(model.today)
            return model, np.array([model.e2(1., model.today, model.velocity)-1.,
                                    log(actual[0]/light_squared)])

        solution = root(lambda values: evaluate(values)[1], (0., 0.) if guess is None else guess,
                        tol=4e-10)
        model, closure = evaluate(solution.x)
        at_birth = model.cycle.roots(self.theta_i)
        gap = log(at_birth[1]/sqrt(at_birth[0]*at_birth[2]))
        actual_splits = model.mass_today[1:]**2-model.mass_today[0]**2
        assert max(abs(closure)) < 4e-8 and abs(gap) < 3e-10
        assert np.max(abs(actual_splits - self.splits[1:] * sky.SCALE**2)) < 2e-12
        return model, {
            "gamma": self.gamma, "width_MPl": WIDTH, "theta_i": self.theta_i,
            "theta0": model.today, "masses_meV": (1e3*model.mass_today).tolist(),
            "birth_masses_meV": (1e3*sky.SCALE*np.sqrt(at_birth)).tolist(),
            "b": model.cycle.b, "H0_derived": model.H0, "residual": closure.tolist(),
            "birth_log_residual": gap, "discriminant_margin": 1-2*model.cycle.b/model.cycle.dmax,
            "closure_jacobian": self.jacobian(evaluate, solution.x),
        }


def exact_model(exe, directory, like, coordinates, splits, gamma, free):
    wb, wc, amplitude, tilt, tau = coordinates[:5]
    curvature = coordinates[-1] if free else .0002
    model, diagnostics = WidthClosure(curvature, splits, gamma).solve(like.score.source, wb, wc)
    weights = np.array([wb, wc, model.H0, amplitude, tilt, tau, curvature])
    bound = SimpleNamespace(solve=lambda *args: model)
    residual, score, _, _ = sky.run_class(exe, directory, like, weights, "closed",
                                          key=bound, precise=True)
    score.update(diagnostics, inventory=coordinates.tolist(), splits=splits.tolist())
    return residual, score, model


def scalar_today(model):
    theta, velocity = model.today, model.velocity
    h = sqrt(model.e2(1., theta, velocity))
    dlna_theta = velocity/h
    dlna_velocity = -3*velocity-3*model.slope(1., theta)/(model.f**2*h)
    potential, slope = (value/model.critical for value in model.cycle.v(theta))
    kinetic = model.f**2*velocity**2/6
    dk = model.f**2*velocity*dlna_velocity/3
    dv = slope*dlna_theta
    wa = -2*(potential*dk-kinetic*dv)/(kinetic+potential)**2

    def w_at(n):
        field, rate = model.history(n)
        k = model.f**2*rate**2/6
        v = model.cycle.v(field)[0]/model.critical
        return (k-v)/(k+v)

    hstep = 2e-5
    wa_diff = -(3*w_at(0.)-4*w_at(-hstep)+w_at(-2*hstep))/(2*hstep)
    assert abs(wa-wa_diff)<2e-6
    return {"w_phi0": float((kinetic-potential)/(kinetic+potential)),
            "wa_phi0": float(wa), "wa_finite_difference": float(wa_diff)}


@dataclass
class Family:
    free: bool
    gamma: float
    ref: np.ndarray
    unit: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    spectra: np.ndarray
    base: object
    seeds: list
    columns: list


def run(args):
    releases = {tag: Release(args.release_dir/f"{tag}.xz") for tag in ("SKoff", "SKyes")}
    w5 = json.loads(WAVE5.read_text())
    w6 = json.loads(WAVE6.read_text())
    assert w5["release_sources"] == w6["release_sources"] == {name: r.sha256 for name,r in releases.items()}
    like = sky.Likelihood()
    sky.subprocess = class_timeout(args.timeout)
    start = monotonic()
    with tempfile.TemporaryDirectory(prefix="wave8-class-") as td, ThreadPoolExecutor(args.workers) as pool:
        def submit(free, gamma, coords, splits):
            return pool.submit(exact_model, args.executable, Path(td), like,
                               np.array(coords), np.array(splits), gamma, free)

        families = {}
        # Schedule the two fixed fits and two free fits on both gamma values
        # with responses in every common CLASS inventory and mass splitting.
        for label, free in (("fixed", False), ("free", True)):
            for name, gamma, old in (("nominal", GAMMA, w5), ("rival", GAMMA_ALT, w6)):
                slot = "retained" if name == "nominal" else "best"
                seed = old["rows"][f"{label}|SKyes"][slot]
                ref, unit, lo, hi = inventory(seed, free)
                s = np.array(seed["cosmo"]["splits"])
                base = submit(free, gamma, ref, s)
                families[name, label] = Family(free, gamma, ref, unit, lo, hi, s, base, [], [])

        for (name, label), family in families.items():
            free, gamma = family.free, family.gamma
            ref, unit, hi, s = family.ref, family.unit, family.hi, family.spectra
            count = len(ref)
            for index in range(count+2):
                coords, splits = ref.copy(), s.copy()
                h = .17 if index<count else .35
                if index<count:
                    if h>hi[index]:
                        h=-h
                    coords[index]+=h*unit[index]
                else:
                    k = index-count
                    if k==0 and name=="rival":
                        h=-h
                    splits[k]+=h*DS[k]
                family.columns.append((h, submit(free, gamma, coords, splits)))

        for (name, label), family in families.items():
            old, slot = (w5, "retained") if name=="nominal" else (w6, "best")
            alternate = old["rows"][f"{label}|SKoff"][slot]
            coords, _, _, _ = inventory(alternate, family.free)
            spectra = np.array(alternate["cosmo"]["splits"])
            family.seeds.append(("archived_noSK", coords, spectra,
                                 submit(family.free, family.gamma, coords, spectra)))
            if family.free:
                coords = family.ref.copy()
                coords[-1] = .00045
                family.seeds.append(("curvature_interior", coords, family.spectra,
                                     submit(True, family.gamma, coords, family.spectra)))
        control = families["nominal", "fixed"]
        alternate_at_same_inventory = submit(False,GAMMA_ALT,control.ref,control.spectra)
        print("Scheduled all cases, exact controls and response columns", flush=True)

        def fit(name, label, tag, family):
            ref, unit, s = family.ref, family.unit, family.spectra
            table = releases[tag]
            response_ref = family.base.result()
            current = response_ref
            initial = keep = measure(current, table)
            xk = np.r_[np.zeros(len(ref)),(s-CENTER)/DS]
            trials, steps = [], []
            for stage, coords, splits, future in family.seeds:
                raw = future.result()
                candidate = measure(raw,table)
                trials.append({"stage":stage,"result":candidate})
                if candidate["total"]<keep["total"]:
                    current, keep = raw, candidate
                    xk = np.r_[(coords-ref)/unit,(splits-CENTER)/DS]
            print("seed",name,label,tag,initial["total"],keep["total"],flush=True)
            probes = [(h, future.result()) for h,future in family.columns]
            jac = np.stack([(r[0]-response_ref[0])/h for h,r in probes], axis=-1)
            ax = np.array([[(r[2].today-response_ref[2].today)/h,
                            (r[2].cycle.b-response_ref[2].cycle.b)/(2*h)] for h,r in probes]).T
            stop = "finite iteration budget"
            for index in range(args.rounds):
                if monotonic()-start>args.seconds and index>0:
                    stop = "finite time budget"
                    break
                proposed, _ = profiled_trial(jac,ax,current,xk,family.lo,family.hi,len(ref),
                                             table,keep["cosmo"]["chi2"])
                offsets = proposed, xk+.4*(proposed-xk)
                attempted = [(p, submit(family.free,family.gamma,ref+unit*p[:len(ref)],CENTER+DS*p[-2:]))
                             for p in offsets]
                batch = []
                for p, future in attempted:
                    try:
                        result = future.result()
                    except TimeoutExpired:
                        continue
                    scored = measure(result,table)
                    trials.append({"stage":f"round_{index}","result":scored})
                    batch.append((scored,p,result))
                if not batch:
                    stop = "exact CLASS proposals reached subprocess timeout"
                    break
                best, p, result = min(batch,key=lambda z:z[0]["total"])
                gain = keep["total"]-best["total"]
                steps.append(gain)
                print("step",name,label,tag,index,best["total"],gain,flush=True)
                if gain<=0:
                    stop = "both exact local proposals declined"
                    break
                shift = p-xk
                norm2 = shift@shift
                if norm2>1e-16:
                    jac+=np.outer(result[0]-current[0]-jac@shift,shift)/norm2
                    exact_change = [result[2].today-current[2].today,(result[2].cycle.b-current[2].cycle.b)/2]
                    ax+=np.outer(exact_change-ax@shift,shift)/norm2
                current, keep, xk = result,best,p
                if gain<.001:
                    stop = "accepted score improvement below .001"
                    break
            result = {"initial": initial, "retained": keep, "steps": steps, "termination": stop,
                      "trials": trials, "seconds": monotonic()-start}
            dest = args.work/f"{name}-{label}-{tag}.json"
            dest.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
            keep["cosmo"].update(scalar_today(current[2]))
            keep["future"] = current[2].future()
            keep["cosmo"]["static_equal_step_roots"] = algebraic_roots(keep["cosmo"])
            keep["texture_verification"] = verify(keep)
            dest.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
            return result

        with ThreadPoolExecutor(8) as managers:
            pending = {f"{name}|{label}|{tag}": managers.submit(fit,name,label,tag,family)
                       for (name,label),family in families.items() for tag in releases}
            rows = {key:future.result() for key,future in pending.items()}
        control_output = {tag:measure(alternate_at_same_inventory.result(),release)
                          for tag,release in releases.items()}
    data = dict(rows=rows, fixed_inventory_rival=control_output,
                release_sources=w5["release_sources"], wall_seconds=monotonic()-start)
    (args.work/"wave8.json").write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable",required=True,type=Path)
    parser.add_argument("--release-dir",required=True,type=Path)
    parser.add_argument("--work",required=True,type=Path)
    parser.add_argument("--workers",type=int,default=31)
    parser.add_argument("--rounds",type=int,default=4)
    parser.add_argument("--seconds",type=int,default=1100)
    parser.add_argument("--timeout",type=int,default=420)
    args = parser.parse_args()
    args.work.mkdir(parents=True,exist_ok=True)
    run(args)
