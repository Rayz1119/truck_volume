# -*- coding: utf-8 -*-
"""Render filtered real frames as top / side height maps for inspection."""
import os
import sys

import numpy

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
from realdata_probe import read_pcd

from PIL import Image


def render(xyz, path, res=0.06, vmin=None, vmax=None):
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    x0, x1 = numpy.percentile(x, [0.2, 99.8])
    y0, y1 = numpy.percentile(y, [0.2, 99.8])
    nx = max(10, int((x1 - x0) / res) + 1)
    ny = max(10, int((y1 - y0) / res) + 1)
    grid = numpy.full((ny, nx), -numpy.inf)
    ix = numpy.clip(((x - x0) / res).astype(int), 0, nx - 1)
    iy = numpy.clip(((y - y0) / res).astype(int), 0, ny - 1)
    numpy.maximum.at(grid, (iy, ix), z)
    grid[~numpy.isfinite(grid)] = numpy.nan
    if vmin is None or vmax is None:
        vmin, vmax = numpy.nanpercentile(grid, [2, 98])
    img = numpy.full((ny, nx, 3), 25, dtype=numpy.uint8)
    m = numpy.isfinite(grid)
    t = numpy.clip((grid - vmin) / max(1e-6, vmax - vmin), 0, 1)
    img[m, 0] = (40 + 215 * t[m]).astype(numpy.uint8)
    img[m, 1] = (200 * (1 - t[m]) + 40).astype(numpy.uint8)
    img[m, 2] = (240 * (t[m] * (1 - t[m]) * 4)).astype(numpy.uint8)
    Image.fromarray(img[::-1]).save(path)


def probe(path):
    arr, w, h = read_pcd(path)
    xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(numpy.float64)
    xyz = xyz[numpy.isfinite(xyz).all(axis=1)]
    ref = float(numpy.mean(xyz[:, 2]))
    hh = ref - xyz[:, 2]
    sel = (hh > 0.7) & (hh < 3.0)
    pts = xyz[sel]
    print(os.path.basename(path), 'ref %.2f' % ref, 'all', len(xyz), 'sel', len(pts))
    if len(pts) < 50:
        return
    print('  x %.2f..%.2f y %.2f..%.2f h %.2f..%.2f' % (
        pts[:, 0].min(), pts[:, 0].max(), pts[:, 1].min(), pts[:, 1].max(),
        (ref - pts[:, 2]).min(), (ref - pts[:, 2]).max()))
    base = os.path.splitext(path)[0]
    hpts = numpy.column_stack((pts[:, 0], pts[:, 1], ref - pts[:, 2]))
    render(hpts, base + '_top2.png', res=0.05, vmin=0.7, vmax=3.0)
    # side view x-h
    arr2 = numpy.column_stack((pts[:, 0], numpy.full(len(pts), 0.0), ref - pts[:, 2]))
    render(arr2, base + '_side.png', res=0.05, vmin=0.7, vmax=3.0)
    print('  saved', base + '_top2.png')


if __name__ == '__main__':
    for p in sys.argv[1:]:
        probe(p)
