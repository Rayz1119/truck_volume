# -*- coding: utf-8 -*-
"""Probe a real session: parse PCD, print stats and render a height map."""
import os
import struct
import sys

import numpy

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))


def read_pcd(path):
    with open(path, 'rb') as f:
        header = {}
        while True:
            line = f.readline()
            if not line:
                break
            text = line.decode('utf-8', 'ignore').strip()
            if not text:
                continue
            if text.startswith('DATA'):
                header['DATA'] = text.split()[1]
                break
            parts = text.split()
            header[parts[0]] = parts[1:]
        fields = header['FIELDS']
        sizes = [int(v) for v in header['SIZE']]
        types = header['TYPE']
        counts = [int(v) for v in header.get('COUNT', [1] * len(fields))]
        n = int(header['POINTS'][0])
        dtype_map = {('F', 4): 'f4', ('F', 8): 'f8', ('U', 1): 'u1', ('U', 2): 'u2',
                     ('U', 4): 'u4', ('I', 1): 'i1', ('I', 2): 'i2', ('I', 4): 'i4'}
        dt = []
        for name, size, typ, cnt in zip(fields, sizes, types, counts):
            base = numpy.dtype(dtype_map[(typ, size)])
            if cnt == 1:
                dt.append((name, base))
            else:
                dt.append((name, base, (cnt,)))
        arr = numpy.frombuffer(f.read(n * numpy.dtype(dt).itemsize), dtype=dt, count=n)
        width = int(header.get('WIDTH', [n])[0])
        height = int(header.get('HEIGHT', [1])[0])
        return arr, width, height


def render_topdown(xyz, path, res=0.03):
    from PIL import Image
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    x0, x1 = numpy.percentile(x, [0.2, 99.8])
    y0, y1 = numpy.percentile(y, [0.2, 99.8])
    nx = max(10, int((x1 - x0) / res) + 1)
    ny = max(10, int((y1 - y0) / res) + 1)
    grid = numpy.full((ny, nx), numpy.nan)
    ix = numpy.clip(((x - x0) / res).astype(int), 0, nx - 1)
    iy = numpy.clip(((y - y0) / res).astype(int), 0, ny - 1)
    numpy.maximum.at(grid, (iy, ix), z)
    lo, hi = numpy.nanpercentile(grid, [2, 98])
    img = numpy.zeros((ny, nx, 3), dtype=numpy.uint8)
    m = numpy.isfinite(grid)
    val = numpy.clip((grid - lo) / max(1e-6, hi - lo), 0, 1)
    img[m, 0] = (val[m] * 255).astype(numpy.uint8)
    img[m, 1] = ((1 - val[m]) * 200).astype(numpy.uint8)
    img[~m] = 30
    Image.fromarray(img[::-1]).save(path)


if __name__ == '__main__':
    p = sys.argv[1]
    arr, w, h = read_pcd(p)
    xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(numpy.float64)
    finite = numpy.isfinite(xyz).all(axis=1)
    print('points', len(xyz), 'finite', int(finite.sum()), 'w/h', w, h)
    for i, name in enumerate('xyz'):
        v = xyz[finite, i]
        print(name, 'min %.3f max %.3f mean %.3f p1 %.3f p99 %.3f' % (
            v.min(), v.max(), v.mean(), numpy.percentile(v, 1), numpy.percentile(v, 99)))
    if 'intensity' in arr.dtype.names:
        inten = arr['intensity'][finite]
        print('intensity min/max/mean', inten.min(), inten.max(), inten.mean())
    print('depth ref (mean z): %.3f' % xyz[finite, 2].mean())
    out = os.path.splitext(p)[0] + '_top.png'
    render_topdown(xyz[finite], out)
    print('saved', out)
