#!/usr/bin/env python
"""Evaluate teach-and-repeat convergence from the ground-truth CSVs.

  evaluate.py teach.csv repeat.csv [baseline.csv] [plot.png]

Error = Euclidean distance from the robot (ground truth) to the taught
trajectory (closed polyline of the teach-run ground truth); heading error =
robot heading minus the taught heading at that nearest point. Repeat runs are
split into traversals where /distance is reset by the navigator.
"""
import sys
import math
import numpy as np


def load(fn):
    d = np.genfromtxt(fn, delimiter=",", names=True)
    return d


def taught_path(teach):
    # keep only samples where the robot moved (teach starts/ends at rest)
    xy = np.stack([teach["x"], teach["y"]], 1)
    th = teach["th"]
    keep = np.concatenate([[True], np.hypot(*np.diff(xy, axis=0).T) > 1e-4])
    return xy[keep], th[keep]


def errors(path_xy, path_th, run):
    xy = np.stack([run["x"], run["y"]], 1)
    a = path_xy[:-1]
    b = path_xy[1:]
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-12)
    out_e = np.zeros(len(xy))
    out_h = np.zeros(len(xy))
    for i, p in enumerate(xy):
        t = np.clip(((p - a) * ab).sum(1) / L2, 0, 1)
        proj = a + t[:, None] * ab
        d = np.hypot(*(p - proj).T)
        k = int(np.argmin(d))
        cross = ab[k, 0] * (p[1] - a[k, 1]) - ab[k, 1] * (p[0] - a[k, 0])
        out_e[i] = math.copysign(d[k], cross)      # + = left of taught path
        dh = run["th"][i] - path_th[k]
        out_h[i] = math.degrees(math.atan2(math.sin(dh), math.cos(dh)))
    return out_e, out_h


def split_loops(run):
    dist = run["dist"]
    starts = [0] + [i for i in range(1, len(dist)) if dist[i] < dist[i - 1] - 1.0]
    ends = starts[1:] + [len(dist)]
    return [(s, e) for s, e in zip(starts, ends) if e - s > 20]


def summarize(name, path_xy, path_th, run):
    e, h = errors(path_xy, path_th, run)
    moving = np.concatenate([[False], np.hypot(np.diff(run["x"]), np.diff(run["y"])) > 1e-4])
    rows = []
    print("[eval] %s: %d samples" % (name, len(e)))
    print("[eval]   loop | start |e| m | mean |e| m | max |e| m | end |e| m | mean |heading err| deg | travelled m")
    for n, (s, en) in enumerate(split_loops(run)):
        m = moving[s:en]
        if m.sum() < 10:
            continue
        ee = np.abs(e[s:en][m])
        hh = np.abs(h[s:en][m])
        dist = run["dist"][s:en].max()
        rows.append((n + 1, ee[0], ee.mean(), ee.max(), ee[-1], hh.mean(), dist))
        print("[eval]   %4d | %11.3f | %10.3f | %9.3f | %9.3f | %22.2f | %6.2f" % rows[-1])
    return rows, e


def main():
    teach = load(sys.argv[1])
    rep = load(sys.argv[2])
    base = load(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] != "-" else None
    plot = sys.argv[4] if len(sys.argv) > 4 else None
    pxy, pth = taught_path(teach)
    L = np.hypot(*np.diff(pxy, axis=0).T).sum()
    close = math.hypot(*(pxy[-1] - pxy[0]))
    print("[eval] taught path: %.2f m, %d samples, loop closure gap %.3f m" % (L, len(pxy), close))
    rr, re = summarize("REPEAT (BearNav, visual heading correction)", pxy, pth, rep)
    br = None
    if base is not None:
        br, be = summarize("BASELINE (path-profile replay, pixelTurnGain=0)", pxy, pth, base)
    if plot:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots(1, 2, figsize=(12, 5))
            ax[0].plot(pxy[:, 0], pxy[:, 1], "k-", lw=2, label="taught")
            ax[0].plot(rep["x"], rep["y"], "g-", lw=1, label="repeat")
            if base is not None:
                ax[0].plot(base["x"], base["y"], "r-", lw=1, label="baseline")
            ax[0].axis("equal"); ax[0].legend()
            ax[1].plot(rep["t"] - rep["t"][0], np.abs(re), "g-", label="repeat |e|")
            if base is not None:
                ax[1].plot(base["t"] - base["t"][0], np.abs(be), "r-", label="baseline |e|")
            ax[1].set_xlabel("t [s]"); ax[1].set_ylabel("distance to taught path [m]"); ax[1].legend()
            fig.savefig(plot, dpi=80)
            print("[eval] plot written to %s" % plot)
        except Exception as ex:
            print("[eval] no plot (%s)" % ex)
    # verdict
    ok = len(rr) >= 2
    if ok:
        first, last = rr[0], rr[-1]
        ok = last[2] < 0.5 * first[2] and last[2] < 0.25 and last[3] < 0.6
        print("[eval] REPEAT: mean |e| first loop %.3f m -> last loop %.3f m (start offset %.3f m)"
              % (first[2], last[2], first[1]))
    if br:
        print("[eval] BASELINE: mean |e| first loop %.3f m -> last loop %.3f m" % (br[0][2], br[-1][2]))
    print("[eval] CONVERGED: %s" % ("yes" if ok else "no"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
