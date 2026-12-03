"""Evaluate one retained CLASS and NuFIT point using independently installed datasets."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts/lib"))
from paper36_inputs import EXTERNAL
import kerr_day1_pr4_lensing_2026_12_02 as pr4
import kerr_wave8_nieh_yan_profile_2026_12_02 as wave8

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--executable",required=True,type=Path)
    cli.add_argument("--work",required=True,type=Path)
    cli.add_argument("--release-dir",type=Path,default=EXTERNAL/"NuFIT53")
    cli.add_argument("--key",default="nominal|fixed|SKoff")
    cli.add_argument("--pr4",action="store_true")
    args=cli.parse_args()
    archive=json.loads((ROOT/"data/profile_seeds/kerr_wave8_nieh_yan_joint_class_reprofile_2026_12_02.json").read_text())
    kind,curvature,release=args.key.split("|")
    row=archive["rows"][args.key]["retained"]
    sources=pr4.Release(args.release_dir/f"{release}.xz")
    if sources.sha256 != archive["release_sources"][release]:
        raise ValueError("NuFIT release digest differs from the archived input")
    exe=args.executable.resolve()
    work=args.work.resolve()
    work.mkdir(parents=True,exist_ok=True)
    coords,*_ = pr4.inventory(row,curvature=="free")
    split=np.array(row["cosmo"]["splits"])
    like=pr4.sky.Likelihood()
    if args.pr4:
        if kind!="nominal":
            cli.error("the PR4 replay uses the nominal gamma")
        raw=pr4.chi_class(exe,work,like,pr4.Planck(),coords,"NY1",
                          curvature=="free",pr4.REFERENCE_N,split)
    else:
        gamma=.237532958 if kind=="nominal" else .274067
        raw=wave8.exact_model(exe, work, like, coords, split, gamma, curvature=="free")
    score=pr4.measure(raw,sources)
    compare={name:score["cosmo"]["parts"][name]-value for name,value in row["cosmo"]["parts"].items()}
    print(json.dumps({"key":args.key,"PR4":args.pr4,"score":score,"base_component_deltas":compare},indent=2))

if __name__=="__main__":
    main()
