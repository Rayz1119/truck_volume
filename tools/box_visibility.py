# -*- coding: utf-8 -*-
"""Check whether a PCD actually contains the truck box walls/rim.

The volume needs three surfaces: floor, side-wall rim and cargo.  This tool
fits the dominant horizontal plane (road or box floor) and reports how many
points lie above it.  A truck box with visible walls has a few percent of
points above the floor; a cloud that only sees the floor/road has almost
none.  Run it before blaming the volume algorithm.
"""
import os
import sys
import tarfile

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from realdata_probe import read_pcd  # noqa: E402


def _read_pcd_fp(fp):
    header = {}
    while True:
        line = fp.readline()
        if not line:
            return None
        text = line.decode('utf-8', 'ignore').strip()
        if not text:
            continue
        if text.startswith('DATA'):
            break
        parts = text.split()
        header[parts[0]] = parts[1:]
    fields = header['FIELDS']
    sizes = [int(v) for v in header['SIZE']]
    types = header['TYPE']
    n = int(header['POINTS'][0])
    mp = {('F', 4): 'f4', ('F', 8): 'f8', ('U', 1): 'u1', ('U', 2): 'u2',
          ('U', 4): 'u4', ('I', 1): 'i1', ('I', 2): 'i2', ('I', 4): 'i4'}
    dt = [(name, numpy.dtype(mp[(t, s)]))
          for name, s, t in zip(fields, sizes, types)]
    raw = fp.read(n * numpy.dtype(dt).itemsize)
    return numpy.frombuffer(raw, dtype=dt, count=n)


def iter_clouds(path, max_frames=10):
    """Yield (name, arr) from a .pcd, a frames.tar or a session directory."""
    if os.path.isdir(path):
        tars = [n for n in os.listdir(path) if n.endswith('.tar')]
        if not tars:
            return
        path = os.path.join(path, tars[0])
    if not path.endswith('.tar'):
        arr, _, _ = read_pcd(path)
        yield os.path.basename(path), arr
        return
    with tarfile.open(path, 'r') as tf:
        members = [m for m in tf.getmembers() if m.name.endswith('.pcd')]
        idxs = numpy.linspace(0, len(members) - 1,
                              min(max_frames, len(members)))
        for i in sorted(set(int(round(v)) for v in idxs)):
            fp = tf.extractfile(members[i])
            arr = _read_pcd_fp(fp)
            if arr is not None:
                yield members[i].name, arr



def fit_plane(xyz, iters=800, th=0.04, seed=0):
    rng = numpy.random.RandomState(seed)
    pts = xyz[numpy.isfinite(xyz).all(axis=1)]
    if len(pts) > 30000:
        pts = pts[rng.choice(len(pts), 30000, replace=False)]
    best, bestc = None, -1
    for _ in range(iters):
        p1, p2, p3 = pts[rng.choice(len(pts), 3, replace=False)]
        n = numpy.cross(p2 - p1, p3 - p1)
        ln = numpy.linalg.norm(n)
        if ln < 1e-9:
            continue
        n /= ln
        d = -n.dot(p1)
        if abs(n[2]) < 0.9:
            continue
        c = int(numpy.sum(numpy.abs(pts.dot(n) + d) < th))
        if c > bestc:
            bestc, best = c, (n, d)
    n, d = best
    m = numpy.abs(pts.dot(n) + d) < th
    c = pts[m].mean(axis=0)
    _, _, vt = numpy.linalg.svd(pts[m] - c, full_matrices=False)
    n = vt[-1] / numpy.linalg.norm(vt[-1])
    d = -n.dot(c)
    if n[2] < 0:
        n, d = -n, -d
    return n, d, bestc, len(pts)


def main(path):
    for name, arr in iter_clouds(path):
        xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(float)
        n, d, inl, npts = fit_plane(xyz)
        hh = -(xyz.dot(n) + d) / numpy.linalg.norm(n)
        p = numpy.nanpercentile(hh, [50, 90, 99, 99.9])
        frac = lambda t: float(numpy.mean(hh > t))
        print('%s' % name)
        print('  points %d, plane inliers %d (%.1f%%)' % (
            npts, inl, 100.0 * inl / max(1, npts)))
        print('  height p50/90/99/99.9 = %.2f / %.2f / %.2f / %.2f m' % tuple(p))
        print('  elevated surface above 0.5 m: %.2f%% (%d pts)' % (
            100.0 * frac(0.5), int(numpy.sum(hh > 0.5))))
        e = xyz[hh > 0.5]
        if len(e) >= 20:
            xs = numpy.percentile(e[:, 0], [1, 99])
            ys = numpy.percentile(e[:, 1], [1, 99])
            print('  elevated extent: %.2f m (x) x %.2f m (y)' % (
                xs[1] - xs[0], ys[1] - ys[0]))
            print('  (a full truck box needs x >= 5.0 m and y >= 2.0 m)')
        print('  note: on an EMPTY truck this must be the side-wall/rim.')
        print('        if it is ~0%, the cloud only has the floor/road.')


if __name__ == '__main__':
    for p in sys.argv[1:]:
        print('\n===', p)
        main(p)
