# -*- coding: utf-8 -*-
"""Synthetic Flash-LiDAR scenes for volume regression tests.

The generator reproduces the failure modes seen in the field data:
* the thin side-wall rim is barely visible (or invisible),
* a raised front board stands above the rim and casts a shadow,
* a heaped load rises above the rim,
* ToF noise, dropouts and "flying pixels".
"""
import math

import numpy


L = 5.8          # box length (m)
W = 2.30         # box width (m)
WALL = 0.08      # wall thickness
FLOOR = 0.90     # floor height above the reference plane
BOX_H = 1.40     # side-wall height
RIM = FLOOR + BOX_H
SENSOR = numpy.array([L / 2.0, 0.0, 6.0])


def cargo_height(x, y, fill=0.5, heap=0.0):
    base = fill * BOX_H + numpy.zeros_like(numpy.asarray(x, dtype=numpy.float64))
    if heap:
        base = base + heap * numpy.exp(
            -((x - L / 2.0) ** 2 / (2 * 1.3 ** 2) + y ** 2 / (2 * 0.65 ** 2)))
    return numpy.clip(base, 0.0, BOX_H + heap + 0.25)


def _occluded_by_plate(pts, plate_h, lean):
    """Drop cargo points hidden behind the vertical/tilted front board."""
    if plate_h <= 0:
        return numpy.zeros(len(pts), dtype=bool)
    tan = math.tan(math.radians(lean))
    n = numpy.array([1.0, 0.0, -tan])
    p0 = numpy.array([0.02, 0.0, RIM])
    d = pts - SENSOR
    denom = d.dot(n)
    num = (p0 - SENSOR).dot(n)
    with numpy.errstate(divide='ignore', invalid='ignore'):
        u = num / denom
    u = numpy.where(numpy.isfinite(u), u, -1.0)
    hit = (u > 1e-4) & (u < 0.9999)
    q = SENSOR + u[:, None] * d
    hit &= (q[:, 2] >= RIM - 0.12) & (q[:, 2] <= RIM + plate_h + 0.02)
    hit &= numpy.abs(q[:, 1]) <= W / 2.0
    return hit


def make_scene(fill=0.5, heap=0.0, plate_h=0.0, plate_lean=0.0,
               rim_points=True, wall_z=None, noise=0.008, dropout=0.02,
               yaw=0.0, seed=0, res=0.035):
    rng = numpy.random.RandomState(seed)
    if wall_z is None:
        wall_z = RIM
    parts = []
    labels = []

    # cargo top surface
    xs = numpy.arange(0.12, L - 0.10, res)
    ys = numpy.arange(-W / 2 + WALL, W / 2 - WALL, res)
    xx, yy = numpy.meshgrid(xs, ys)
    zz = FLOOR + cargo_height(xx, yy, fill, heap)
    parts.append(numpy.column_stack((xx.ravel(), yy.ravel(), zz.ravel())))
    labels.append(numpy.zeros(xx.size, dtype=numpy.int8))

    # inner side-wall faces (dense up to wall_z; the rim may be out of FoV)
    xs_w = numpy.arange(0.05, L - 0.03, 0.05)
    zs_w = numpy.arange(FLOOR, wall_z + 0.001, 0.05)
    for sy in (-1, 1):
        xx, zz = numpy.meshgrid(xs_w, zs_w)
        yy = numpy.full(xx.size, sy * (W / 2 - WALL))
        parts.append(numpy.column_stack((xx.ravel(), yy, zz.ravel())))
        labels.append(numpy.ones(xx.size, dtype=numpy.int8))

    # thin wall-top rim
    if rim_points:
        xs_r = numpy.arange(0.03, L, 0.04)
        for sy in (-1, 1):
            yy = numpy.full(xs_r.size, sy * (W / 2))
            parts.append(numpy.column_stack((xs_r, yy, numpy.full(xs_r.size, RIM))))
            labels.append(numpy.ones(xs_r.size, dtype=numpy.int8))

    # front wall / tailgate faces
    yy_f, zz_f = numpy.meshgrid(numpy.arange(-W / 2 + WALL, W / 2 - WALL, 0.05),
                                numpy.arange(FLOOR, RIM, 0.05))
    for sx in (0.02, L - 0.02):
        parts.append(numpy.column_stack((numpy.full(yy_f.size, sx),
                                         yy_f.ravel(), zz_f.ravel())))
        labels.append(numpy.ones(yy_f.size, dtype=numpy.int8))

    # raised front board
    if plate_h > 0:
        yy_p, zz_p = numpy.meshgrid(numpy.arange(-W / 2, W / 2, 0.02),
                                    numpy.arange(RIM - 0.10, RIM + plate_h, 0.02))
        xx_p = 0.02 + math.tan(math.radians(plate_lean)) * (zz_p - RIM)
        parts.append(numpy.column_stack((xx_p.ravel(), yy_p.ravel(), zz_p.ravel())))
        labels.append(numpy.full(yy_p.size, 2, dtype=numpy.int8))

    pts = numpy.vstack(parts)
    lab = numpy.concatenate(labels)

    # geometric shadow of the board
    ok = ~_occluded_by_plate(pts, plate_h, plate_lean)
    pts, lab = pts[ok], lab[ok]

    # noise / dropouts / flying pixels
    if noise > 0:
        pts = pts + rng.normal(0.0, noise, pts.shape)
    if dropout > 0:
        keep = rng.rand(len(pts)) > dropout
        pts, lab = pts[keep], lab[keep]
    if plate_h > 0:
        edge = (lab == 2) & (rng.rand(len(pts)) < 0.08)
        pts[edge, 0] -= rng.uniform(0.15, 0.45, edge.sum())
        pts[edge, 2] += rng.uniform(0.05, 0.25, edge.sum())

    # yaw around the box centre
    if yaw:
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        R = numpy.array([[c, -s], [s, c]])
        xy = pts[:, :2] - numpy.array([L / 2, 0])
        pts[:, :2] = xy.dot(R.T) + numpy.array([L / 2, 0])

    # production pre-filter (height above the reference plane)
    h = pts[:, 2]
    keep = (h > 0.7) & (h < 3.0)
    pts, lab = pts[keep], lab[keep]

    truth = true_volumes(fill, heap)
    truth['plate_mask'] = lab == 2
    truth['plate_h'] = plate_h
    truth['points'] = pts
    return truth


def true_volumes(fill=0.5, heap=0.0):
    """Ground truth over the same interior footprint used by the engine."""
    mx = 0.10
    x_margin = 0.06
    x = numpy.arange(x_margin, L - x_margin, 0.01)
    y = numpy.arange(-W / 2 + mx, W / 2 - mx, 0.01)
    xx, yy = numpy.meshgrid(x, y)
    surf = FLOOR + cargo_height(xx, yy, fill, heap)
    area = (L - 2 * x_margin) * (W - 2 * mx)
    empty = float(numpy.mean(numpy.clip(RIM - surf, 0.0, None)) * area)
    load = float(numpy.mean(numpy.clip(surf - FLOOR, 0.0, None)) * area)
    capacity = float(area * BOX_H)
    return {'volume_empty': empty, 'volume_load': load, 'capacity': capacity,
            'fill': fill, 'heap': heap}
