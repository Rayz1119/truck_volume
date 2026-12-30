# -*- coding: utf-8 -*-
"""Tapered-box volume from a single PCD (the shape the user described).

Vertical axis = z.  The box is narrow-wide-narrow from bottom to top:
    width 2.10 m at the bottom/top, 2.30 m at mid-height (parabola).
    length  L from the visible top surface
    bottom z_b: lowest plane between the two side walls
    top    z_t: top of the side walls / rim
Capacity = L * integral(W(z), z_b..z_t)
Load     = sum over x slices of dx * integral(W(z), z_b..z_s(x))
where z_s(x) is the cargo surface in that x slice.

All geometry is derived from the PCD; the defaults can be overridden:
    --z-bottom 2.70 --z-top 3.60 --length 8.5 --w-min 2.1 --w-max 2.3
"""
import argparse
import os
import sys

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from realdata_probe import read_pcd  # noqa: E402

_trapz = getattr(numpy, 'trapezoid', None)
if _trapz is None:
    _trapz = numpy.trapz


def width_profile(z, z_b, z_t, w_min, w_max):
    h = max(1e-6, z_t - z_b)
    z_mid = (z_b + z_t) / 2.0
    return w_min + (w_max - w_min) * (1.0 - ((z - z_mid) / (h / 2.0)) ** 2)


def integral_w(z, z_b, z_t, w_min, w_max, n=200):
    if z <= z_b:
        return 0.0
    zz = numpy.linspace(z_b, min(z, z_t), n)
    return float(_trapz(width_profile(zz, z_b, z_t, w_min, w_max), zz))


def main(path, z_b=None, z_t=None, length=None, w_min=2.1, w_max=2.3,
         y_lim=1.3, fill_gaps=True):
    arr, _, _ = read_pcd(path)
    xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(float)
    xyz = xyz[numpy.isfinite(xyz).all(axis=1)]
    box = (numpy.abs(xyz[:, 1]) < y_lim) & (xyz[:, 2] > 2.2) & (xyz[:, 2] < 4.2)
    q = xyz[box]
    if len(q) < 100:
        print('not enough box points')
        return

    if z_b is None:
        z_b = float(numpy.percentile(q[:, 2], 2.0))
    if z_t is None:
        z_t = float(numpy.percentile(q[:, 2], 95.0))
    if length is None:
        length = float(numpy.percentile(q[:, 0], 99.0) -
                       numpy.percentile(q[:, 0], 1.0))
    x0 = float(numpy.percentile(q[:, 0], 1.0))
    x1 = x0 + length
    cap = length * integral_w(z_t, z_b, z_t, w_min, w_max)

    # cargo surface per x slice (95th percentile; handles rocks/noise)
    res = 0.10
    xs = numpy.arange(x0, x1, res)
    surf = numpy.full(len(xs), numpy.nan)
    for k, xa in enumerate(xs):
        m = (q[:, 0] >= xa) & (q[:, 0] < xa + res)
        if m.sum() < 3:
            continue
        zs = float(numpy.percentile(q[m, 2], 95.0))
        surf[k] = min(max(zs, z_b), z_t)
    good = numpy.isfinite(surf)
    observed = int(good.sum())
    if observed == 0:
        print('no cargo slices')
        return
    # Missing x slices are occlusion/coverage gaps, not empty box: fill with
    # the neighbouring cargo profile instead of counting them as zero.
    if fill_gaps:
        idx = numpy.arange(len(xs))
        surf = numpy.interp(idx, idx[good], surf[good])
    load = 0.0
    for k in range(len(xs)):
        if numpy.isfinite(surf[k]):
            load += res * integral_w(surf[k], z_b, z_t, w_min, w_max)

    print('file: %s' % os.path.basename(path))
    print('box: z_bottom=%.2f  z_top=%.2f  H=%.2f' % (z_b, z_t, z_t - z_b))
    print('     length=%.2f  width %.2f~%.2f (narrow-wide-narrow)' % (
        length, w_min, w_max))
    print('     x slices observed=%d/%d  cargo z p50/p95=%.2f/%.2f' % (
        observed, len(xs), float(numpy.nanpercentile(surf, 50)),
        float(numpy.nanpercentile(surf, 95))))
    print('empty volume (capacity) = %.2f m3' % cap)
    print('loaded volume           = %.2f m3' % load)
    print('remaining (empty space) = %.2f m3' % (cap - load))
    print('fill ratio              = %.1f%%' % (100.0 * load / cap))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('pcd')
    ap.add_argument('--z-bottom', type=float, default=None)
    ap.add_argument('--z-top', type=float, default=None)
    ap.add_argument('--length', type=float, default=None)
    ap.add_argument('--w-min', type=float, default=2.1)
    ap.add_argument('--w-max', type=float, default=2.3)
    ap.add_argument('--y-lim', type=float, default=1.3)
    ap.add_argument('--no-fill-gaps', action='store_true',
                    help='do not extrapolate missing x slices')
    args = ap.parse_args()
    main(args.pcd, args.z_bottom, args.z_top, args.length,
         args.w_min, args.w_max, args.y_lim, not args.no_fill_gaps)
