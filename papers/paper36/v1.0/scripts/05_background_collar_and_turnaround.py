"""Recompute fixed-input backgrounds and bounded Schwarzschild collar witnesses."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from math import sqrt
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts/lib"))

def wider_case(case):
    import holst_birth_equal_step_2026_12_02 as wider

    name,gamma,kappa=case
    record=wider.extended(name,gamma,kappa)
    inputs=wider.INPUTS[name]
    _,model,trajectory,_,_=wider.summarize(name,wider.D21,inputs[0],gamma,kappa,1201,7.e-12)
    def eos(log_a):
        theta, velocity, _=trajectory.sol(log_a)
        potential=model.value_force(theta)[0]
        kinetic=wider.KG*velocity**2
        return (kinetic-potential)/(kinetic+potential)
    step=1.e-4
    record["wa_phi0_one_sided"] = -(3*eos(0.)-4*eos(-step)+eos(-2*step))/(2*step)
    return record

def calculate(part,full,workers):
    # The NY1 reference module changes the original width before Numba
    # specializes its global constants. Run the widths in separate processes.
    import holst_birth_equal_step_2026_12_02 as wider

    cases=[(name,gamma,kappa) for gamma in wider.GAMMAS for name in wider.INPUTS
           for kappa in (.002,.0002)] if full else [("supplied",wider.GAMMAS[0], .0002)]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        if part=="h1":
            return list(pool.map(wider_case,cases))
        import holst_nyh_leak_free_audit_2026_12_02 as narrower

        if part=="ny1":
            return list(pool.map(narrower.one_row,[(*case,0.,0.) for case in cases]))
        jobs=[(kappa,n,dt,uniform,False) for kappa in (.01,.02,.05)
              for n,dt in ((256,.40),(384,.30)) for uniform in (False,True)]
        return list(pool.map(narrower.radial_row,jobs))

def area_checks():
    # Conditional area-only bounds on the matched gravitational mass.
    g=6.67430e-11
    c=299792458.
    source=ROOT/"data/profile_seeds/kerr_wave8_nieh_yan_joint_class_reprofile_2026_12_02.json"
    archive=json.loads(source.read_text())
    result={}
    for label,case in archive["comparisons"].items():
        for row in case["scores"]:
            if "radius_Gly" not in row:
                continue
            radius=row["radius_Gly"]*c*31557600*1.e9
            result[label+" "+row["model"]]={
                "radius_Gly":row["radius_Gly"],
                "area_floor_kg":{str(spin):c*c*radius/(g*sqrt(2*(1+sqrt(1-spin*spin))))
                                 for spin in (0.,.1,.5,1.)}}
    return result

def encode(data):
    print(json.dumps(data,indent=2,default=lambda x:x.tolist() if isinstance(x,np.ndarray) else float(x)))

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--full",action="store_true",help="repeat all archived central input rows")
    cli.add_argument("--radial",action="store_true",help="repeat the late-launch two-resolution controls")
    cli.add_argument("--workers",type=int,default=4)
    cli.add_argument("--part",choices=("h1","ny1","radial"),help="recompute only this part")
    args=cli.parse_args()
    if args.part:
        encode(calculate(args.part,args.full,args.workers))
        return
    parts=("h1","ny1","radial") if args.radial else ("h1","ny1")
    result={}
    for part in parts:
        command=[sys.executable,__file__,"--part",part,"--workers",str(args.workers)]
        if args.full:
            command.append("--full")
        result[part]=json.loads(subprocess.run(command,check=True,capture_output=True,text=True).stdout)
    result["conditional_area_floors"]=area_checks()
    encode(result)

if __name__=="__main__":
    main()
