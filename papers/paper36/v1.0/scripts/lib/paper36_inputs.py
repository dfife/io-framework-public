"""Bundle paths and independently obtained upstream observational inputs."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import os, math
import numpy as np
from scipy.constants import c, G, Stefan_Boltzmann
from scipy.linalg import cho_factor, cho_solve

ROOT = Path(__file__).resolve().parents[2]
EXTERNAL = Path(os.environ.get("PAPER36_EXTERNAL", ROOT/"external")).resolve()
PANTHEON = EXTERNAL/"Pantheon+SH0ES.dat"
COVARIANCE = EXTERNAL/"Pantheon+SH0ES_STAT+SYS.cov"
MEAN = EXTERNAL/"desi_gaussian_bao_ALL_GCcomb_mean.txt"
BAO_COV = EXTERNAL/"desi_gaussian_bao_ALL_GCcomb_cov.txt"
LITE = EXTERNAL/"planck-lite-py"
BOSS = EXTERNAL/"BOSS_DR12"
PINS = {
    PANTHEON: "1cb0fc379ef066afdc2ffd1857681cc478024570d8a3eba284fb645775198cf8",
    COVARIANCE: "abf806d966485e64afdb359c87bffc0ecc00d05eff0a31ced66f247385df0fdc",
    MEAN: "9ac154ab583ce759c0f7eef3c978c7c70a6ead2d18774caceadf1a350a640585",
    BAO_COV: "252a143274c8a07c78694c119617d36594f6d7965d00319ca611c6ffb886e509",
}
q161 = SimpleNamespace(DATA=PANTHEON, COV=COVARIANCE)

def radiation_inputs():
    # Algebraic FIRAS normalization inherited from the original comparator.
    # Its reference length cancels in C_r/H^2, and is not the P3 mass.
    k = SimpleNamespace(Mpc_km=3.0856775814913673e19, Mpc_m=3.0856775814913673e22)
    length = 2*6.67430e-11*4.50e53/299792458.0**2
    rad = math.pi**2*1.380649e-23**4/(15*1.054571817e-34**3*c**3)
    coeff = 8*math.pi*G/3*(rad*2.7255**4/c**2)*length**2/c**2
    return SimpleNamespace(k=k, r_s_m=length, C_r=coeff*(1+0.22710731766*3.046))

def verify(path):
    if sha256(path.read_bytes()).hexdigest() != PINS[path]:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")


def load_covariance(path: Path) -> np.ndarray:
    with path.open("r", encoding="utf-8") as handle:
        size = int(handle.readline().strip())
        values = np.fromiter(
            (float(line) for line in handle),
            dtype=float,
            count=size * size,
        )
    if values.size != size * size:
        raise ValueError(f"covariance has {values.size} values; expected {size * size}")
    return values.reshape(size, size)

def parse_mean(path: Path) -> list[dict[str, Any]]:
    """Parse DESI's three-column redshift/value/quantity mean file."""

    rows: list[dict[str, Any]] = []
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != 3:
            raise ValueError(
                f"{path}:{line_number}: expected 3 fields, found {len(fields)}"
            )
        rows.append(
            {
                "index": len(rows),
                "z": float(fields[0]),
                "value": float(fields[1]),
                "quantity": fields[2],
            }
        )
    if not rows:
        raise ValueError(f"{path}: no data rows")
    return rows

def anisotropic_nodes(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return redshifts with a uniquely typed D_M/r_d and D_H/r_d pair."""

    by_redshift: dict[float, dict[str, dict[str, Any]]] = {}
    for row in rows:
        by_redshift.setdefault(row["z"], {})
        quantity = row["quantity"]
        if quantity in by_redshift[row["z"]]:
            raise ValueError(
                f"duplicate quantity {quantity!r} at z={row['z']}"
            )
        by_redshift[row["z"]][quantity] = row

    nodes: list[dict[str, Any]] = []
    for redshift in sorted(by_redshift):
        typed = by_redshift[redshift]
        if not {"DM_over_rs", "DH_over_rs"}.issubset(typed):
            continue
        transverse = typed["DM_over_rs"]
        radial = typed["DH_over_rs"]
        nodes.append(
            {
                "z": redshift,
                "x": transverse["value"],
                "y": radial["value"],
                "x_index": transverse["index"],
                "y_index": radial["index"],
            }
        )
    if len(nodes) < 2:
        raise ValueError("fewer than two anisotropic BAO nodes")
    return nodes
def checked_bao():
    for path in (MEAN, BAO_COV):
        verify(path)
    rows = parse_mean(MEAN)
    covariance = np.loadtxt(BAO_COV)
    nodes = anisotropic_nodes(rows)
    if len(rows) != 13 or covariance.shape != (13, 13) or len(nodes) != 6:
        raise ValueError("Unexpected DESI release dimensions")
    return np.array([row["value"] for row in rows]), covariance, nodes

class Scores:
    def __init__(self):
        self.source = radiation_inputs()
        data, covariance, nodes = checked_bao()
        self.z = np.array([node["z"] for node in nodes])
        indices = [i for node in nodes for i in (node["x_index"], node["y_index"])]
        self.y = data[indices]
        self.covariance = covariance[np.ix_(indices,indices)]
        self.factor = cho_factor(self.covariance)
        self.iy = cho_solve(self.factor, self.y)

pantheon = SimpleNamespace(load_covariance=load_covariance)
