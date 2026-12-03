"""Recompute the aligned portal and the scoped experimental/radiation diagnostics."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT/"scripts/lib"

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--two-loop", action="store_true", help="include the slower finite electroweak samples")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="paper36-portal-") as temp:
        aligned = Path(temp)/"aligned.json"
        subprocess.run([sys.executable,str(LIB/"kerr_wave7_portal_and_bounce_2026_12_02.py"),"--output",str(aligned)],
                       check=True)
        command = [sys.executable,str(LIB/"z0_ny1_day1_gauntlet_2026_12_02.py"),
                   str(ROOT/"data/models/schwarzschild_ny1.json")]
        if args.two_loop:
            command.append("--two-loop")
        day1 = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
        result = dict(aligned=json.loads(aligned.read_text()), day1=day1,
                      benchmark_y_max={str(m):min(.9,.0961*m) for m in (2,4,6,8,10)})
    print(json.dumps(result,indent=2))

if __name__ == "__main__":
    main()
