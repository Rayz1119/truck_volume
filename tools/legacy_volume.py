# -*- coding: utf-8 -*-
"""Faithful numpy port of the legacy analyser2 volume math (no Open3D).

Only used for offline comparison / regression tests.  It mirrors:
  _find_wall_top_z -> _filter_wall_top_outliers -> _fit_wall_plane
  -> project_to_25d_grid (median) -> clip 0.2 / 0.1 band -> nearest fill
  -> clamp -1.2 m -> 5x neighbour smoothing -> sum.
"""
import math

import numpy


def _slice_wall_top(slice_z, dz_tol=0.03, min_cluster=3):
    if len(slice_z) < min_cluster:
        return float(slice_z.max()) if len(slice_z) > 0 else None
    z_sorted = numpy.sort(slice_z)[::-1]
    for i in range(len(z_sorted)):
        cluster_z = [z_sorted[i]]
        for j in range(i + 1, len(z_sorted)):
            if z_sorted[i] - z_sorted[j] < dz_tol:
                cluster_z.append(z_sorted[j])
            else:
                break
        if len(cluster_z) >= min_cluster:
            return float(max(cluster_z))
    return float(z_sorted[0])


def find_wall_top_z(xyz, known_width=0.0, slice_interval=0.05,
                    wall_margin=0.25, min_slices=10):
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    if known_width > 0:
        yc = (y.min() + y.max()) / 2
        y_left = yc - known_width / 2
        y_right = yc + known_width / 2
    else:
        y_left = numpy.percentile(y, 5)
        y_right = numpy.percentile(y, 95)
    x_min, x_max = x.min(), x.max()
    edges = numpy.arange(x_min, x_max + slice_interval, slice_interval)
    zl, zr = [], []
    for i in range(len(edges) - 1):
        lo, hi = edges[i], edges[i + 1]
        m = (x >= lo) & (x < hi)
        if not m.any():
            continue
        xc = (lo + hi) / 2
        sy, sz = y[m], z[m]
        ml = sy <= (y_left + wall_margin)
        if ml.sum() >= 2:
            t = _slice_wall_top(sz[ml])
            if t is not None:
                zl.append((xc, t))
        mr = sy >= (y_right - wall_margin)
        if mr.sum() >= 2:
            t = _slice_wall_top(sz[mr])
            if t is not None:
                zr.append((xc, t))
    if len(zl) + len(zr) < min_slices:
        return None
    return zl, zr


def filter_outliers(z_values, threshold=3.0):
    if len(z_values) < 5:
        return z_values, []
    z_arr = numpy.array([z for _, z in z_values])
    med = float(numpy.median(z_arr))
    mad = float(numpy.median(numpy.abs(z_arr - med)))
    if mad < 0.005:
        return z_values, []
    clean, out = [], []
    for item in z_values:
        score = 0.6745 * abs(item[1] - med) / mad
        (clean if score < threshold else out).append(item)
    return clean, out


def _theil_sen(x, z):
    n = len(x)
    if n < 3:
        return 0.0
    rng = numpy.random.RandomState(42)
    if n > 200:
        idx = rng.choice(n, 200, replace=False)
        x, z = x[idx], z[idx]
    slopes = []
    for i in range(len(x)):
        for j in range(i + 1, len(x)):
            dx = x[j] - x[i]
            if abs(dx) > 0.001:
                slopes.append((z[j] - z[i]) / dx)
    return float(numpy.median(slopes)) if slopes else 0.0


def fit_wall_plane(zl, zr, y_left, y_right):
    MIN = 5
    has_l, has_r = len(zl) >= MIN, len(zr) >= MIN
    if not has_l and not has_r:
        return None
    a = 0.0
    if has_l and has_r:
        xl = numpy.array([p[0] for p in zl]); zlv = numpy.array([p[1] for p in zl])
        xr = numpy.array([p[0] for p in zr]); zrv = numpy.array([p[1] for p in zr])
        a = (_theil_sen(xl, zlv) + _theil_sen(xr, zrv)) / 2.0
    elif has_l:
        xl = numpy.array([p[0] for p in zl]); zlv = numpy.array([p[1] for p in zl])
        a = _theil_sen(xl, zlv)
    else:
        xr = numpy.array([p[0] for p in zr]); zrv = numpy.array([p[1] for p in zr])
        a = _theil_sen(xr, zrv)
    bl = br = 0.0
    if has_l:
        xl = numpy.array([p[0] for p in zl]); zlv = numpy.array([p[1] for p in zl])
        bl = float(numpy.median(zlv - a * xl))
    if has_r:
        xr = numpy.array([p[0] for p in zr]); zrv = numpy.array([p[1] for p in zr])
        br = float(numpy.median(zrv - a * xr))
    dy = y_right - y_left
    if abs(dy) < 0.01 or not (has_l and has_r):
        c0 = (bl + br) / 2.0 if (has_l and has_r) else (bl if has_l else br)
        return numpy.array([a, 0.0, -1.0, c0])
    c1 = (br - bl) / dy
    c0 = bl - c1 * y_left
    return numpy.array([a, c1, -1.0, c0])


def _nearest_fill(grid):
    out = grid.copy()
    bad = numpy.isnan(out)
    if not bad.any():
        return out
    good = ~bad
    gy, gx = numpy.nonzero(good)
    if len(gy) == 0:
        return out
    by, bx = numpy.nonzero(bad)
    for k in range(len(by)):
        d = (gy - by[k]) ** 2 + (gx - bx[k]) ** 2
        j = int(numpy.argmin(d))
        out[by[k], bx[k]] = out[gy[j], gx[j]]
    return out


def legacy_volume(xyz, box_length=0.0, resolution=0.1, n_cols=58, n_rows=23,
                  max_cell_volume=0.012, cell_stat='median'):
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    wt = find_wall_top_z(xyz)
    if wt is not None:
        zl, zr = wt
        zl, _ = filter_outliers(zl)
        zr, _ = filter_outliers(zr)
        y_left = numpy.percentile(y, 5)
        y_right = numpy.percentile(y, 95)
        plane = fit_wall_plane(zl, zr, y_left, y_right)
        if plane is None:
            plane = numpy.array([0.0, 0.0, -1.0, float(numpy.percentile(z, 95))])
    else:
        plane = numpy.array([0.0, 0.0, -1.0, float(numpy.percentile(z, 95))])

    sorted_x = numpy.sort(x)[::-1]
    tail_x = float(numpy.mean(sorted_x[:10]))
    front_x = tail_x - box_length if box_length > 0 else None
    if front_x is not None:
        x_start = front_x
    else:
        xc = (x.min() + x.max()) / 2
        x_start = xc - (n_cols / 2) * resolution
    yc = (y.min() + y.max()) / 2
    y_start = yc - (n_rows / 2) * resolution

    xs = x_start + numpy.arange(n_cols) * resolution
    ys = y_start + numpy.arange(n_rows) * resolution
    ix = numpy.searchsorted(xs, x) - 1
    iy = numpy.searchsorted(ys, y) - 1
    ok = (ix >= 0) & (ix < n_cols) & (iy >= 0) & (iy < n_rows)
    ix, iy, zz = ix[ok], iy[ok], z[ok]
    grid = numpy.full((n_rows, n_cols), numpy.nan)
    for r in range(n_rows):
        for c in range(n_cols):
            vals = zz[(iy == r) & (ix == c)]
            if len(vals) == 0:
                continue
            if cell_stat == 'median':
                grid[r, c] = numpy.median(vals)
            elif cell_stat == 'min':
                grid[r, c] = vals.min()
            else:
                grid[r, c] = vals.max()
    grid = _nearest_fill(grid)

    xx, yy = numpy.meshgrid(xs, ys)
    a, b, c, d = plane
    virtual = -(a * xx + b * yy + d) / c
    diff = grid - virtual
    diff[diff > 0.2] = numpy.nan
    diff[numpy.abs(diff) < 0.1] = numpy.nan
    diff[0, :] = numpy.nan
    diff[-1, :] = numpy.nan
    diff[:, 0] = numpy.nan
    diff[:, -1] = numpy.nan

    inner = diff[1:-1, 1:-1]
    diff[1:-1, 1:-1] = _nearest_fill(inner)
    valid = ~numpy.isnan(diff)

    min_h = max_cell_volume / (resolution ** 2)
    numpy.clip(diff, -min_h, None, out=diff)

    for _ in range(5):
        changed = False
        for di, dj in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            h = diff.copy()
            hs = numpy.full_like(h, numpy.nan)
            si = slice(max(0, -di), h.shape[0] - max(0, di))
            ti = slice(max(0, di), h.shape[0] - max(0, -di))
            sj = slice(max(0, -dj), h.shape[1] - max(0, dj))
            tj = slice(max(0, dj), h.shape[1] - max(0, -dj))
            hs[ti, tj] = h[si, sj]
            d = h - hs
            over = numpy.abs(d) > 0.7
            ov = over & (~numpy.isnan(h)) & (~numpy.isnan(hs))
            if not ov.any():
                continue
            hi = ov & (d > 0.7)
            lo = ov & (d < -0.7)
            if hi.any():
                diff[hi] = hs[hi] + 0.7
                changed = True
            if lo.any():
                diff[lo] = hs[lo] - 0.7
                changed = True
        if not changed:
            break

    volume = float(numpy.sum(diff[valid]) * (resolution ** 2))
    return {
        'volume': volume,
        'volume_empty': -volume,
        'plane': plane,
        'n_valid': int(valid.sum()),
        'mean_depth': float(numpy.nanmean(numpy.abs(diff))) if valid.any() else 0.0,
    }
