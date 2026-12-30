import logging
import os
import queue
import threading
import traceback
import math
from datetime import datetime

import numpy
import scipy
import scipy.signal
import scipy.stats
from scipy import interpolate
from scipy.ndimage import distance_transform_edt as _edt
from scipy.spatial import cKDTree

import appevents
import pcd_process
import storage
import volume_engine
import volume_core
from apputils import StopWatch


def _frame_xyz_arrays(frames):
    """Extract raw x/y/z arrays from either online Frame objects or PCD dicts."""
    out = []
    for fr in frames:
        try:
            if isinstance(fr, dict):
                d = fr.get('data')
            else:
                d = fr.get_data()
            if d is None:
                return None
            if hasattr(d, 'point') and hasattr(d.point, 'positions'):
                xyz = d.point.positions.numpy()
            elif isinstance(d, dict):
                xyz = numpy.column_stack((d['x'], d['y'], d['z']))
            elif hasattr(d, 'dtype') and d.dtype.names and \
                    all(k in d.dtype.names for k in ('x', 'y', 'z')):
                xyz = numpy.column_stack((d['x'], d['y'], d['z']))
            else:
                return None
            xyz = numpy.asarray(xyz, dtype=float)
            xyz = xyz[numpy.isfinite(xyz).all(axis=1)]
            if len(xyz):
                out.append({'x': xyz[:, 0], 'y': xyz[:, 1], 'z': xyz[:, 2]})
        except Exception:
            return None
    return out if out else None


class AnalyseResult():
    def __init__(self) -> None:
        self.top_height = 0
        self.box_height = 0
        self.box_width = 0
        self.box_length = 0
        self.volume = 0
        self.data_list = None
        self.box_idx = 0
        # Extended diagnostics (do not break the old interface).
        self.volume_load = None
        self.volume_empty = 0.0
        self.empty_depth = 0.0
        self.observed_length = 0.0
        self.capacity = None
        self.quality = 0.0
        self.coverage = 0.0
        self.plate_detected = False
        self.plate_height = 0.0
        self.n_frames = 0
        self.n_used = 0
        self.yaw_deg = 0.0

    def clear(self):
        self.top_height = 0
        self.box_height = 0
        self.box_width = 0
        self.box_length = 0
        self.volume = 0
        self.data_list = None
        self.box_idx = 0
        self.volume_load = None
        self.volume_empty = 0.0
        self.empty_depth = 0.0
        self.observed_length = 0.0
        self.capacity = None
        self.quality = 0.0
        self.coverage = 0.0
        self.plate_detected = False
        self.plate_height = 0.0
        self.n_frames = 0
        self.n_used = 0
        self.yaw_deg = 0.0


class AnalyseFrame():
    def __init__(self, timestamp, data) -> None:
        self.timestamp = timestamp
        self.data = data


class Analyser():
    def __init__(self, logger=None, min_height=0.1, min_length=2.0,
            angle_range_h=(-45, 45), angle_range_v=(-45, 45),
            volume_config=None) -> None:
        self._min_height = min_height
        self._min_length = min_length
        self._angle_range_h = angle_range_h
        self._angle_range_v = angle_range_v
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._analyse_result = AnalyseResult()
        self._volume_cfg = self._normalize_volume_cfg(volume_config)

    @staticmethod
    def _normalize_volume_cfg(raw):
        """Turn config-file placeholders (0 / empty tuple) into None."""
        cfg = dict(raw or {})
        for key in ('floor_height', 'rim_height', 'box_height'):
            try:
                val = float(cfg.get(key))
            except (TypeError, ValueError):
                val = 0.0
            cfg[key] = val if val > 0 else None
        for key in ('roi_x', 'roi_y'):
            val = cfg.get(key)
            try:
                if val is None or len(val) != 2 or abs(float(val[1]) - float(val[0])) < 0.3:
                    cfg[key] = None
                else:
                    cfg[key] = (float(val[0]), float(val[1]))
            except (TypeError, ValueError):
                cfg[key] = None
        try:
            enabled = cfg.get('enabled', True)
            if isinstance(enabled, str):
                enabled = enabled.strip().lower() == 'true'
            cfg['enabled'] = bool(enabled)
        except Exception:
            cfg['enabled'] = True
        return volume_engine.cfg_merge(cfg)

    # ------------------------------------------------------------------
    # 2.5D grid projection (extended: fixed grid bounds + cell_stat)
    # ------------------------------------------------------------------
    def project_to_25d_grid(self, points, resolution=0.05,
            x_bounds=None, y_bounds=None, n_x=None, n_y=None,
            cell_stat='min'):
        """2.5D voxel projection: compute per-cell statistic (min/max/mean).

        Returns:
            (grid_z, x, y) when no fixed bounds
            (grid_z, x, y, xx, yy) when fixed bounds with n_x/n_y
        """
        if x_bounds is not None and n_x is not None:
            x = numpy.linspace(x_bounds[0], x_bounds[1], n_x, dtype=numpy.float64)
        else:
            x_min = points[:, 0].min()
            x_max = points[:, 0].max()
            x = numpy.arange(x_min, x_max, resolution, dtype=numpy.float64)

        if y_bounds is not None and n_y is not None:
            y = numpy.linspace(y_bounds[0], y_bounds[1], n_y, dtype=numpy.float64)
        else:
            y_min = points[:, 1].min()
            y_max = points[:, 1].max()
            y = numpy.arange(y_min, y_max, resolution, dtype=numpy.float64)

        xx, yy = numpy.meshgrid(x, y)
        grid_z = numpy.full((len(y), len(x)), numpy.nan, dtype=numpy.float64)

        idx_x = numpy.searchsorted(x, points[:, 0]) - 1
        idx_y = numpy.searchsorted(y, points[:, 1]) - 1
        valid = (idx_x >= 0) & (idx_x < len(x)) & (idx_y >= 0) & (idx_y < len(y))

        pts_valid = points[valid]
        ix = idx_x[valid]
        iy = idx_y[valid]

        if cell_stat == 'min':
            grid_z[:] = numpy.inf
            for i in range(len(pts_valid)):
                r, c = iy[i], ix[i]
                z_val = pts_valid[i, 2]
                if z_val < grid_z[r, c]:
                    grid_z[r, c] = z_val
            grid_z[grid_z == numpy.inf] = numpy.nan
        elif cell_stat == 'mean':
            accum = numpy.zeros((len(y), len(x)), dtype=numpy.float64)
            counts = numpy.zeros((len(y), len(x)), dtype=numpy.int32)
            for i in range(len(pts_valid)):
                r, c = iy[i], ix[i]
                accum[r, c] += pts_valid[i, 2]
                counts[r, c] += 1
            mask = counts > 0
            grid_z[mask] = accum[mask] / counts[mask]
        elif cell_stat == 'median':
            from collections import defaultdict
            cell_vals = defaultdict(list)
            for i in range(len(pts_valid)):
                cell_vals[(iy[i], ix[i])].append(pts_valid[i, 2])
            for (r, c), vals in cell_vals.items():
                grid_z[r, c] = numpy.median(vals)
        else:
            # Default: max (original behaviour)
            for i in range(len(pts_valid)):
                r, c = iy[i], ix[i]
                z_val = pts_valid[i, 2]
                if numpy.isnan(grid_z[r, c]) or z_val > grid_z[r, c]:
                    grid_z[r, c] = z_val

        # Fill NaN via linear interpolation
        mask_nan = numpy.isnan(grid_z)
        if numpy.any(mask_nan):
            valid_mask = ~mask_nan
            valid_points = numpy.column_stack((xx[valid_mask], yy[valid_mask]))
            grid_z = interpolate.griddata(valid_points,
                    grid_z[valid_mask], (xx, yy), method='linear')

        if x_bounds is not None and n_x is not None:
            return grid_z, x, y, xx, yy
        return grid_z, x, y

    # ------------------------------------------------------------------
    # Virtual plane via grid (extended: accepts precomputed xx, yy)
    # ------------------------------------------------------------------
    def _plane_via_grid(self, x, y, arr_plane, xx=None, yy=None):
        if xx is None or yy is None:
            xx, yy = numpy.meshgrid(x, y)
        virtual_z = -(arr_plane[0] * xx + arr_plane[1] * yy + arr_plane[3]) / arr_plane[2]
        return virtual_z

    # ------------------------------------------------------------------
    # z-peak edge detection (from visualize_pipeline)
    # ------------------------------------------------------------------
    def _find_edge(self, pcd):
        """z-peak edge detection (vectorized version from visualize_pipeline)."""
        all_positions = pcd.point.positions.numpy()
        all_coord = pcd.point.coord.numpy()
        all_x = all_positions[:, 0]
        all_z = all_positions[:, 2]
        intv = 0.05
        val = all_x.max()
        x_min_val = all_x.min()
        slice_masks = []
        while val > x_min_val:
            s_mask = (all_x >= val - intv) & (all_x < val)
            if s_mask.any():
                slice_masks.append(s_mask)
            val -= intv
        if len(slice_masks) < 100:
            return None
        left_parts, right_parts = [], []
        for s_mask in slice_masks[10:80]:
            arr_idx = numpy.where(s_mask)[0]
            arr_z = all_z[s_mask]
            arr_coord_piece = all_coord[s_mask]
            arr_col_uni = numpy.unique(arr_coord_piece[:, 0])
            arr_z_uni = numpy.zeros(len(arr_col_uni) + 2, dtype=numpy.float32)
            col_remap = numpy.searchsorted(arr_col_uni, arr_coord_piece[:, 0])
            arr_z_uni_inner = numpy.full(len(arr_col_uni), -numpy.inf, dtype=numpy.float32)
            numpy.maximum.at(arr_z_uni_inner, col_remap, arr_z)
            arr_z_uni[1:-1] = arr_z_uni_inner
            idxes = scipy.signal.find_peaks(arr_z_uni)[0]
            if len(idxes) < 2:
                continue
            mask_l = (arr_coord_piece[:, 0] == arr_col_uni[idxes[0] - 1]) & \
                     (arr_z == arr_z_uni[idxes[0]])
            mask_r = (arr_coord_piece[:, 0] == arr_col_uni[idxes[-1] - 1]) & \
                     (arr_z == arr_z_uni[idxes[-1]])
            if mask_l.any():
                left_parts.append(arr_idx[mask_l])
            if mask_r.any():
                right_parts.append(arr_idx[mask_r])
        left_idx = numpy.concatenate(left_parts) if left_parts else numpy.array([], dtype=int)
        right_idx = numpy.concatenate(right_parts) if right_parts else numpy.array([], dtype=int)
        if len(left_idx):
            _, mask = pcd.select_by_index(left_idx).remove_statistical_outliers(
                nb_neighbors=3, std_ratio=3)
            left_idx = left_idx[mask.numpy()]
        if len(right_idx):
            _, mask = pcd.select_by_index(right_idx).remove_statistical_outliers(
                nb_neighbors=3, std_ratio=3)
            right_idx = right_idx[mask.numpy()]
        return (left_idx, right_idx)

    # ------------------------------------------------------------------
    # Wall top z extraction (from visualize_pipeline)
    # ------------------------------------------------------------------
    def _find_wall_top_z(self, pcd, known_width=0.0, slice_interval=0.05,
            wall_margin=0.25, min_slices=10):
        all_positions = pcd.point.positions.numpy()
        all_x = all_positions[:, 0]
        all_y = all_positions[:, 1]
        all_z = all_positions[:, 2]

        if known_width > 0:
            y_center = (all_y.min() + all_y.max()) / 2
            y_left_wall = y_center - known_width / 2
            y_right_wall = y_center + known_width / 2
        else:
            y_left_wall = numpy.percentile(all_y, 5)
            y_right_wall = numpy.percentile(all_y, 95)

        x_min, x_max = all_x.min(), all_x.max()
        slice_edges = numpy.arange(x_min, x_max + slice_interval, slice_interval)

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

        z_top_left = []
        z_top_right = []

        for i in range(len(slice_edges) - 1):
            x_lo = slice_edges[i]
            x_hi = slice_edges[i + 1]
            s_mask = (all_x >= x_lo) & (all_x < x_hi)
            if not s_mask.any():
                continue
            x_center = (x_lo + x_hi) / 2
            slice_y = all_y[s_mask]
            slice_z = all_z[s_mask]

            left_mask = slice_y <= (y_left_wall + wall_margin)
            if left_mask.sum() >= 2:
                z_top = _slice_wall_top(slice_z[left_mask])
                if z_top is not None:
                    z_top_left.append((x_center, z_top))

            right_mask = slice_y >= (y_right_wall - wall_margin)
            if right_mask.sum() >= 2:
                z_top = _slice_wall_top(slice_z[right_mask])
                if z_top is not None:
                    z_top_right.append((x_center, z_top))

        total_valid = len(z_top_left) + len(z_top_right)
        if total_valid < min_slices:
            return None

        z_top_all = [z for _, z in z_top_left] + [z for _, z in z_top_right]
        return {
            'z_top_left': z_top_left,
            'z_top_right': z_top_right,
            'z_top_all': z_top_all,
            'n_slices': total_valid,
        }

    # ------------------------------------------------------------------
    # MAD outlier filter (from visualize_pipeline)
    # ------------------------------------------------------------------
    def _filter_wall_top_outliers(self, z_values, threshold=3.0):
        if len(z_values) < 5:
            return z_values, []
        z_arr = numpy.array([z for _, z in z_values])
        median_z = float(numpy.median(z_arr))
        mad = float(numpy.median(numpy.abs(z_arr - median_z)))
        if mad < 0.005:
            return z_values, []
        clean = []
        outliers = []
        for item in z_values:
            x_c, z_v = item
            score = 0.6745 * abs(z_v - median_z) / mad
            if score < threshold:
                clean.append(item)
            else:
                outliers.append(item)
        return clean, outliers

    # ------------------------------------------------------------------
    # Theil-Sen wall plane fitting (from visualize_pipeline)
    # ------------------------------------------------------------------
    def _fit_wall_plane(self, z_values_left, z_values_right, y_left, y_right):
        MIN_SIDE = 5

        def _theil_sen_slope(x_arr, z_arr):
            n = len(x_arr)
            if n < 3:
                return 0.0
            rng = numpy.random.RandomState(42)
            if n > 200:
                idx = rng.choice(n, 200, replace=False)
                x_s = x_arr[idx]
                z_s = z_arr[idx]
            else:
                x_s = x_arr
                z_s = z_arr
            slopes = []
            for i in range(len(x_s)):
                for j in range(i + 1, len(x_s)):
                    dx = x_s[j] - x_s[i]
                    if abs(dx) > 0.001:
                        slopes.append((z_s[j] - z_s[i]) / dx)
            return float(numpy.median(slopes)) if slopes else 0.0

        has_left = len(z_values_left) >= MIN_SIDE
        has_right = len(z_values_right) >= MIN_SIDE

        if has_left and has_right:
            xl = numpy.array([x for x, z in z_values_left])
            zl = numpy.array([z for x, z in z_values_left])
            xr = numpy.array([x for x, z in z_values_right])
            zr = numpy.array([z for x, z in z_values_right])
            a = (_theil_sen_slope(xl, zl) + _theil_sen_slope(xr, zr)) / 2.0
        elif has_left:
            xl = numpy.array([x for x, z in z_values_left])
            zl = numpy.array([z for x, z in z_values_left])
            a = _theil_sen_slope(xl, zl)
        elif has_right:
            xr = numpy.array([x for x, z in z_values_right])
            zr = numpy.array([z for x, z in z_values_right])
            a = _theil_sen_slope(xr, zr)
        else:
            return None, 0.0, 0.0, 0.0

        b_left = 0.0
        b_right = 0.0
        if has_left:
            xl = numpy.array([x for x, z in z_values_left])
            zl = numpy.array([z for x, z in z_values_left])
            b_left = float(numpy.median(zl - a * xl))
        if has_right:
            xr = numpy.array([x for x, z in z_values_right])
            zr = numpy.array([z for x, z in z_values_right])
            b_right = float(numpy.median(zr - a * xr))

        dy = y_right - y_left
        if abs(dy) < 0.01 or not (has_left and has_right):
            c0 = (b_left + b_right) / 2.0 if (has_left and has_right) else (
                b_left if has_left else b_right)
            plane = numpy.array([a, 0.0, -1.0, c0])
        else:
            c1 = (b_right - b_left) / dy
            c0 = b_left - c1 * y_left
            plane = numpy.array([a, c1, -1.0, c0])

        return plane, a, b_left, b_right

    # ------------------------------------------------------------------
    # RANSAC plane fitting (from visualize_pipeline)
    # ------------------------------------------------------------------
    def _fit_plane_ransac(self, points, distance_threshold, num_iterations=300, seed=42):
        rng = numpy.random.RandomState(seed)
        best_plane = None
        best_count = 0
        n = len(points)
        for i in range(num_iterations):
            idx = rng.choice(n, 3, replace=False)
            p1, p2, p3 = points[idx]
            normal = numpy.cross(p2 - p1, p3 - p1)
            norm_len = numpy.linalg.norm(normal)
            if norm_len < 1e-10:
                continue
            normal /= norm_len
            d = -numpy.dot(normal, p1)
            inliers = numpy.sum(numpy.abs(numpy.dot(points, normal) + d) < distance_threshold)
            if inliers > best_count:
                best_count = inliers
                best_plane = numpy.array([normal[0], normal[1], normal[2], d])
                if best_count / n > 0.95:
                    break
        return best_plane

    # ------------------------------------------------------------------
    # Virtual plane detection (wall-plane + RANSAC fallback)
    # ------------------------------------------------------------------
    def _find_virtual_plane(self, frame, known_width=0.0):
        boundaries = frame['boundaries']
        data = frame['cluster']

        # Strategy 1: wall top extraction → two parallel lines → plane
        wall_top = self._find_wall_top_z(data, known_width=known_width)
        if wall_top is not None:
            left_clean, left_outliers = self._filter_wall_top_outliers(
                wall_top['z_top_left'])
            right_clean, right_outliers = self._filter_wall_top_outliers(
                wall_top['z_top_right'])

            pts = data.point.positions.numpy()
            y = pts[:, 1]
            if known_width > 0:
                y_center = (y.min() + y.max()) / 2
                y_left = y_center - known_width / 2
                y_right = y_center + known_width / 2
            else:
                y_left = numpy.percentile(y, 5)
                y_right = numpy.percentile(y, 95)

            plane, a, b_left, b_right = self._fit_wall_plane(
                left_clean, right_clean, y_left, y_right)
            if plane is not None:
                return plane

        # Strategy 2: boundary RANSAC fallback
        arr_pts = boundaries.point.positions.numpy()
        return self._fit_plane_ransac(arr_pts,
                distance_threshold=numpy.std(arr_pts[:, 2]))

    # ------------------------------------------------------------------
    # DBSCAN clustering + flood-fill merge (from visualize_pipeline)
    # Uses Open3D cluster_dbscan + cKDTree neighbor merge
    # ------------------------------------------------------------------
    def _cluster_and_merge(self, pcd, eps=0.15, min_points=5,
            min_cluster_size=30, min_width=2.0, min_length=5,
            nearby_dist=0.5, min_nearby_points=30):
        """DBSCAN clustering + flood-fill merge of spatially adjacent clusters.

        Returns the merged cluster (PointCloud) or None.
        """
        labels = pcd.cluster_dbscan(eps=eps, min_points=min_points)
        arr_labels = labels.numpy()
        arr_uni, arr_cnt = numpy.unique(arr_labels, return_counts=True)

        # Collect all clusters with enough points (regardless of dimensions)
        candidates = []
        for j, label in enumerate(arr_uni):
            if label < 0 or arr_cnt[j] < min_cluster_size:
                continue
            tmp = pcd.select_by_mask(arr_labels == label)
            ext = tmp.get_oriented_bounding_box().extent.numpy()
            candidates.append((label, int(arr_cnt[j]), tmp, ext))

        # Filter by dimensions to find valid main cluster candidates
        valid_candidates = [(l, c, t, e) for l, c, t, e in candidates
                if e[1] >= min_width and e[0] >= min_length]

        if not valid_candidates:
            return None

        # Pick the largest valid cluster as main
        valid_candidates.sort(key=lambda x: x[1], reverse=True)
        main_label, main_count, main_cluster, main_ext = valid_candidates[0]

        # Flood-fill merge: merge spatially adjacent clusters (from ALL candidates,
        # including those that don't meet dimension requirements — they may be
        # fragments of the same truck split by DBSCAN occlusion)
        merged_cluster = main_cluster.clone()
        merged_count = main_count
        merged_points = main_cluster.point.positions.numpy()
        merged_labels = [main_label]
        remaining = [(l, c, cl, e) for l, c, cl, e in candidates if l != main_label]

        while remaining:
            tree = cKDTree(merged_points)
            found_idx = None
            for idx, (label, count, cluster, ext) in enumerate(remaining):
                other_pts = cluster.point.positions.numpy()
                dists, _ = tree.query(other_pts, k=1)
                n_near = int(numpy.sum(dists < nearby_dist))
                if n_near >= min_nearby_points:
                    found_idx = idx
                    break
            if found_idx is None:
                break
            label, count, n_near, min_dist = remaining[found_idx][0], remaining[found_idx][1], None, None
            cluster = remaining.pop(found_idx)[2]
            merged_cluster = merged_cluster.append(cluster)
            merged_count += count
            merged_labels.append(label)
            merged_points = numpy.vstack([merged_points, cluster.point.positions.numpy()])

        return merged_cluster

    # ------------------------------------------------------------------
    # Point cloud filter + align (align_from_z + zpeak refinement)
    # From visualize_pipeline: height filter [0.7, 3.0], DBSCAN + merge
    # ------------------------------------------------------------------
    def _pcd_filter_and_align(self, pcd, min_width=2.0, min_length=5):
        cluster = self._cluster_and_merge(pcd, min_width=min_width,
                min_length=min_length)
        if not cluster:
            return False
        cluster_aligned = pcd_process.align_from_z(pcd=cluster)

        # Residual yaw from the side-wall lines.  OBB alignment is disturbed
        # by the raised front board and by a heaped load; the walls are not.
        yaw_deg = 0.0
        if self._volume_cfg.get('refine_yaw', True):
            try:
                arr = cluster_aligned.point.positions.numpy()
                R, center, angle = volume_engine.estimate_yaw_correction(
                        arr, self._volume_cfg)
                if R is not None:
                    cluster_aligned.rotate(R, center=center)
                    yaw_deg = math.degrees(angle)
                    self._logger.debug('yaw refined: %.2f deg', yaw_deg)
            except Exception:
                self._logger.debug('yaw refinement skipped: %s',
                        traceback.format_exc())

        # z-peak edge refinement
        edges = self._find_edge(cluster_aligned)
        if edges:
            left_idx, right_idx = edges
            if len(left_idx) >= 5 or len(right_idx) >= 5:
                cluster_aligned = pcd_process.align_from_zpeak_lines(
                        cluster_aligned, left_idx, right_idx)
                # Re-detect edges after refinement
                edges = self._find_edge(cluster_aligned)

        return cluster_aligned, cluster, yaw_deg

    # ------------------------------------------------------------------
    # Data preprocessing (height conversion + filter + align + boundary)
    # From visualize_pipeline: height filter [0.7, 3.0], dynamic mode check
    # ------------------------------------------------------------------
    def _prepare(self, frames, min_width=2.0, min_length=5,
            ref_distance=None, static_mode=False):
        arr_data = []
        for idx, frame in enumerate(frames):
            pcd = frame['data']
            pcd = pcd.remove_non_finite_points()[0]
            pcd.point.positions[:, 2] = ref_distance - pcd.point.positions[:, 2]
            z_min, z_max = self._volume_cfg.get('height_range', (0.7, 3.0))
            pcd = pcd.select_by_mask((pcd.point.positions[:, 2] > z_min) &
                    (pcd.point.positions[:, 2] < z_max))
            res = self._pcd_filter_and_align(pcd, min_width=min_width,
                    min_length=min_length)
            if not res:
                continue
            pcd_aligned, pcd_cluster, yaw_deg = res
            x_min = pcd_aligned.point.positions[:, 0].min()
            x_max = pcd_aligned.point.positions[:, 0].max()
            length = x_max - x_min
            if x_min >= 0 or x_max <= 0:
                continue
            if not static_mode:
                if x_min < -length / 3:
                    continue
                if x_min > length / 3:
                    break
            pcd_aligned.estimate_normals()
            pcd_aligned.orient_normals_towards_camera_location()
            boundaries, mask = pcd_aligned.compute_boundary_points(radius=0.1)
            pcd_inliner = pcd_aligned.select_by_mask(mask, invert=True)
            arr_data.append({
                    'timestamp': frame['timestamp'],
                    'name': frame.get('name'),
                    'idx': idx,
                    'data': pcd_inliner,
                    'cluster': pcd_aligned,
                    'cluster_ori': pcd_cluster,
                    'yaw_deg': yaw_deg,
                    'boundaries': boundaries})
        return arr_data

    # ------------------------------------------------------------------
    # Volume calculation (from visualize_pipeline: fixed grid,
    # tail-push-front with mean top-10, height threshold 0.2/0.1,
    # neighbor smoothing, cell volume clamp)
    # ------------------------------------------------------------------
    def _volume(self, frame, box_length=0.0, box_width=0.0,
            max_cell_volume=0.012, cell_stat='median'):
        watch = StopWatch()
        watch.start()

        pcd_inliner = frame['data']
        ca = frame['cluster']
        boundaries = frame['boundaries']

        # Virtual plane fitting (wall-top + RANSAC fallback)
        frame_data = {
            'boundaries': boundaries,
            'cluster': ca,
            'data': pcd_inliner,
        }
        plane = self._find_virtual_plane(frame_data, known_width=box_width)
        plane_np = plane.numpy() if hasattr(plane, 'numpy') else plane

        pts_a = ca.point.positions.numpy()

        # Fixed grid: 58 cols × 23 rows (5.8m × 2.3m)
        resolution = 0.1
        n_cols = 58
        n_rows = 23

        pos = pcd_inliner.point.positions.numpy()

        # Tail-push-front: use mean of top-10 x positions for tail
        sorted_x = numpy.sort(pts_a[:, 0])[::-1]
        tail_x_pos = float(numpy.mean(sorted_x[:10]))
        front_x_pos = tail_x_pos - box_length if box_length > 0 else None
        if front_x_pos is not None:
            x_start = front_x_pos
        else:
            x_center = (pos[:, 0].min() + pos[:, 0].max()) / 2
            x_start = x_center - (n_cols / 2) * resolution

        y_center = (pos[:, 1].min() + pos[:, 1].max()) / 2
        if box_width > 0:
            y_start = y_center - box_width / 2
        else:
            y_start = y_center - (n_rows / 2) * resolution

        x_bounds = (x_start, x_start + n_cols * resolution)
        y_bounds = (y_start, y_start + n_rows * resolution)

        grid_z, x, y, xx_g, yy_g = self.project_to_25d_grid(
            pos, resolution=resolution, x_bounds=x_bounds, y_bounds=y_bounds,
            n_x=n_cols, n_y=n_rows, cell_stat=cell_stat)
        virtual_z = self._plane_via_grid(x, y, plane_np, xx=xx_g, yy=yy_g)
        height_diff = grid_z - virtual_z

        # Exclude cells > 20cm above virtual plane
        height_diff[height_diff > 0.2] = numpy.nan

        # Wall-top residual: |height_diff| < 0.1 → treat as no data
        height_diff[numpy.abs(height_diff) < 0.1] = numpy.nan

        # Remove outer ring
        height_diff[0, :] = numpy.nan
        height_diff[-1, :] = numpy.nan
        height_diff[:, 0] = numpy.nan
        height_diff[:, -1] = numpy.nan

        # Fill inner NaN via nearest-neighbor interpolation
        inner = height_diff[1:-1, 1:-1]
        inner_mask = numpy.isnan(inner)
        if numpy.any(inner_mask) and not numpy.all(inner_mask):
            _, idx = _edt(inner_mask, return_indices=True)
            inner[inner_mask] = inner[idx[0][inner_mask], idx[1][inner_mask]]
            height_diff[1:-1, 1:-1] = inner
        mask_valid = ~numpy.isnan(height_diff)

        # Cell volume clamp
        min_cell_volume = max_cell_volume if max_cell_volume > 0 else 0.012
        min_height = min_cell_volume / (resolution ** 2)
        numpy.clip(height_diff, -min_height, None, out=height_diff)

        # Neighbor smoothing: adjacent cell height diff ≤ 0.7m, 5 iterations
        max_neighbor_diff = 0.7
        for _iter in range(5):
            changed = False
            for di, dj in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                h = height_diff.copy()
                h_shifted = numpy.full_like(h, numpy.nan)
                si = slice(max(0, -di), h.shape[0] - max(0, di))
                ti = slice(max(0, di), h.shape[0] - max(0, -di))
                sj = slice(max(0, -dj), h.shape[1] - max(0, dj))
                tj = slice(max(0, dj), h.shape[1] - max(0, -dj))
                h_shifted[ti, tj] = h[si, sj]
                diff = h - h_shifted
                over = numpy.abs(diff) > max_neighbor_diff
                over_valid = over & (~numpy.isnan(h)) & (~numpy.isnan(h_shifted))
                if not over_valid.any():
                    continue
                too_high = over_valid & (diff > max_neighbor_diff)
                if too_high.any():
                    height_diff[too_high] = h_shifted[too_high] + max_neighbor_diff
                    changed = True
                too_low = over_valid & (diff < -max_neighbor_diff)
                if too_low.any():
                    height_diff[too_low] = h_shifted[too_low] - max_neighbor_diff
                    changed = True
            if not changed:
                break

        # Volume: sum of height_diff × cell area (keep original sign, no abs)
        volume = numpy.sum(height_diff[mask_valid]) * (resolution ** 2)

        # Dimensions from 2.5D grid (not OBB)
        valid_cols = numpy.any(mask_valid, axis=0)
        if valid_cols.any():
            x_valid = x[valid_cols]
            computed_length = float(x_valid[-1] - x_valid[0] + resolution)
        else:
            computed_length = 0.0

        valid_rows = numpy.any(mask_valid, axis=1)
        if valid_rows.any():
            y_valid = y[valid_rows]
            computed_width = float(y_valid[-1] - y_valid[0] + resolution)
        else:
            computed_width = 0.0

        avg_height = float(numpy.abs(numpy.nanmean(height_diff)))

        # Depth: virtual top - floor
        xc_g = (x[0] + x[-1]) / 2
        yc_g = (y[0] + y[-1]) / 2
        a, b, c, d = plane_np
        top_z = float(-(a * xc_g + b * yc_g + d) / c)
        # Fine-grained histogram + peak neighborhood mean for floor detection
        all_z = ca.point.positions[:, 2].numpy()
        hist, edges = numpy.histogram(all_z, bins=100)
        centers = (edges[:-1] + edges[1:]) / 2
        peak_idx = numpy.argmax(hist)
        lo = max(0, peak_idx - 2)
        hi = min(len(hist), peak_idx + 3)
        floor_z = float(numpy.average(centers[lo:hi], weights=hist[lo:hi]))
        depth = top_z - floor_z

        extent = numpy.array([computed_length, computed_width, avg_height])

        watch.stop()
        self._logger.info('name:%s, timecost:%f, l:%f, w:%f, h:%f, depth:%f, volume:%f' % (
                frame.get('name', ''), watch.time_cost,
                computed_length, computed_width, avg_height, depth, volume))

        return volume

    # ------------------------------------------------------------------
    # New geometry engine wrapper
    # ------------------------------------------------------------------
    def _analyse_engine(self, frame, box_length=0.0, box_width=0.0,
            box_height=0.0):
        cluster = frame['cluster']
        pts = cluster.point.positions.numpy().astype(numpy.float64)
        info = volume_engine.analyse_frame(
                pts, box_length=box_length, box_width=box_width,
                box_height=box_height, cfg=self._volume_cfg)
        frame['volume_info'] = info
        if info.get('ok') and self._volume_cfg.get('clean_ui', True):
            mask = info.get('plate_mask')
            if mask is not None and mask.any():
                try:
                    keep = ~mask
                    frame['cluster'] = cluster.select_by_mask(keep)
                    # ``data`` excludes boundary points, so its length can
                    # differ from ``cluster``; only apply when it matches.
                    if len(frame['data'].point.positions.numpy()) == len(pts):
                        frame['data'] = frame['data'].select_by_mask(keep)
                except Exception:
                    self._logger.debug('plate cleanup failed: %s',
                            traceback.format_exc())
        return info

    # ------------------------------------------------------------------
    # Main analysis entry point (interface unchanged)
    # ------------------------------------------------------------------
    def analyse(self, sess, min_width=2.0, ref_distance=None,
            angle_range_h=None, angle_range_v=None):
        collector = sess.get('collector')
        box_length = sess.get('box_length', 0)
        box_width = 0.0
        static_mode = sess.get('static_mode')
        if collector:
            frames = collector.get_frames()
        else:
            frames = sess.get('frames')
        if not frames:
            return False

        # Unified path: the same volume_core used by offline run_day.py.
        # If the raw-frame adapter cannot handle this input, fall back to the
        # original Open3D/volume_engine path below without changing the API.
        raw_arrays = _frame_xyz_arrays(frames)
        if raw_arrays:
            uni_cfg = {
                'box_height': float(sess.get('box_height') or
                                    self._volume_cfg.get('box_height') or 1.2),
                'box_length': float(sess.get('box_length') or
                                    self._volume_cfg.get('box_length') or 5.6),
                'w_min': float(self._volume_cfg.get('w_min') or 2.1),
                'w_max': float(self._volume_cfg.get('w_max') or 2.3),
                'board_rise': 0.15,
                'max_frames': int(self._volume_cfg.get('max_frames') or 3),
                'legacy': True,
            }
            # A truck archive width is a single width; map it to the same
            # +-0.1m narrow-wide-narrow profile used by the offline core.
            bw = float(sess.get('box_width') or 0.0)
            if bw > 0:
                uni_cfg['w_min'] = max(1.6, bw - 0.1)
                uni_cfg['w_max'] = min(3.0, bw + 0.1)
            try:
                u = volume_core.analyse_arrays(raw_arrays, uni_cfg)
            except Exception:
                self._logger.error('unified volume core failed: %s',
                                   traceback.format_exc())
                u = None
            if u:
                result = self._analyse_result
                result.clear()
                load = float(u.get('volume_load', u.get('loaded', 0.0)) or 0.0)
                cap = float(u.get('capacity') or 0.0)
                cov = float(u.get('coverage') or 0.0)
                result.volume_load = load
                result.capacity = cap
                result.volume_empty = max(0.0, cap - load)
                # Keep the old platform semantic: volume is the signed deficit.
                result.volume = -result.volume_empty
                result.quality = float(min(1.0, max(0.0, cov)))
                result.coverage = cov
                result.plate_detected = False
                result.plate_height = 0.0
                result.n_frames = len(frames)
                result.n_used = int(u.get('frames', 0) or 0)
                result.box_width = float(u.get('width') or 0.0)
                result.box_length = float(u.get('length') or uni_cfg['box_length'])
                result.box_height = float(uni_cfg['box_height'])
                result.empty_depth = float(result.volume_empty)
                result.observed_length = float(u.get('auto_length') or 0.0)
                result.data_list = None
                self._logger.info(
                    'unified volume: vol=%.3f load=%.3f cap=%.3f kind=%s '
                    'frames=%d/%d cov=%.2f',
                    result.volume, load, cap, u.get('kind', '?'),
                    result.n_used, result.n_frames, cov)
                return result

        if type(frames[0]) != dict:
            arr_frames = []
            for frame in frames:
                frame_data = frame.get_data()
                arr_data = frame_data[~numpy.isnan(frame_data['intensity'])]
                arr_xyz = numpy.column_stack((arr_data['x'], arr_data['y'], arr_data['z']))
                pcd = pcd_process.create_pcd_from_xyz(arr_xyz)
                arr_idx = numpy.arange(len(arr_xyz), dtype=numpy.int32)
                arr_coord = numpy.column_stack((arr_idx / frame.width,
                        arr_idx % frame.width)).astype(numpy.int32)
                pcd.point.coord = arr_coord
                arr_frames.append({
                        'timestamp': frame.timestamp,
                        'data': pcd})
            frames = arr_frames
        data_list = self._prepare(frames, min_width=min_width,
                ref_distance=ref_distance, static_mode=static_mode)
        if not data_list:
            self._logger.error('no data available')
            return False

        box_width = float(sess.get('box_width', 0) or 0)
        box_height = float(sess.get('box_height', 0) or 0)
        result = self._analyse_result
        result.clear()
        result.data_list = data_list

        infos = []
        engine_on = bool(self._volume_cfg.get('enabled', True))
        if engine_on:
            for data in data_list:
                try:
                    info = self._analyse_engine(data, box_length=box_length,
                            box_width=box_width, box_height=box_height)
                except Exception:
                    self._logger.error('volume engine failed: %s',
                            traceback.format_exc())
                    info = None
                if info and info.get('ok'):
                    infos.append(info)
        if infos:
            agg = volume_engine.aggregate(infos, self._volume_cfg)
            result.volume = agg['volume']
            result.volume_load = agg['volume_load']
            result.volume_empty = agg['volume_empty']
            result.capacity = agg['capacity']
            result.quality = agg['quality']
            result.coverage = agg['coverage']
            result.plate_detected = agg['plate_frames'] > 0
            result.plate_height = agg['plate_height']
            result.box_width = float(agg.get('box_width', 0.0) or 0.0)
            result.box_length = float(agg.get('box_length', 0.0) or 0.0)
            result.box_height = float(agg.get('box_height', 0.0) or 0.0)
            result.empty_depth = float(agg.get('empty_depth', 0.0) or 0.0)
            result.observed_length = float(agg.get('observed_length', 0.0) or 0.0)
            result.n_frames = len(data_list)
            result.n_used = agg['n_used']
            try:
                result.yaw_deg = float(numpy.mean(
                    [d.get('yaw_deg', 0.0) for d in data_list]))
            except Exception:
                result.yaw_deg = 0.0
            self._logger.info(
                'volume engine: vol=%.3f load=%s cap=%s used=%d/%d '
                'cov=%.2f q=%.2f plate=%s h=%.2f',
                result.volume, result.volume_load, result.capacity,
                result.n_used, result.n_frames, result.coverage,
                result.quality, result.plate_detected, result.plate_height)
        else:
            # Legacy path (kept for rollback and for unusual point clouds).
            volume_list = []
            for data in data_list:
                volume = self._volume(data, box_length=box_length,
                        box_width=box_width)
                volume_list.append(volume)
            arr_volume = numpy.array(volume_list, dtype=numpy.float64)
            arr_volume = arr_volume[numpy.isfinite(arr_volume)]
            if len(arr_volume) == 0:
                self._logger.error('no valid volume')
                return False
            if len(arr_volume) > 2 and numpy.std(arr_volume) > 1e-9:
                arr_zscore = scipy.stats.zscore(arr_volume)
                mask = (arr_zscore < 2) & (arr_zscore > -2)
            else:
                mask = numpy.ones(len(arr_volume), dtype=bool)
            if not mask.any():
                mask = numpy.ones(len(arr_volume), dtype=bool)
            result.volume = float(numpy.average(arr_volume[mask]))
            result.volume_empty = -result.volume
            result.n_frames = len(data_list)
            result.n_used = int(mask.sum())
        return result


# ------------------------------------------------------------------
# Compatible volume computation interface (from visualize_pipeline)
# Can be called standalone without Analyser instance
# ------------------------------------------------------------------
def compute_volume_compatible(frame, max_cell_volume=0.012, cell_stat='median'):
    """
    Compatible volume computation matching visualize_pipeline.py logic.

    Args:
        frame: dict with keys:
            'data': pcd_inliner,       # inner point cloud (PointCloud)
            'cluster': pcd_aligned,    # aligned cargo cluster (PointCloud)
            'boundaries': boundaries,  # boundary point cloud (PointCloud)
            'box_width': float,        # known box width (optional, meters)
            'box_length': float,       # known box length (optional, meters)
            'extent': ndarray,         # cached OBB dimensions (optional)
            'name': str,               # frame name (optional)
        max_cell_volume: max single cell volume (m^3), default 0.012
        cell_stat: cell statistic method, 'min'/'max'/'median', default 'median'

    Returns:
        float: volume (m^3)
    """
    analyser = Analyser(min_length=2.0)
    return analyser._volume(frame,
            box_length=frame.get('box_length', 0.0) or 0.0,
            box_width=frame.get('box_width', 0.0) or 0.0,
            max_cell_volume=max_cell_volume,
            cell_stat=cell_stat)


class AnalyseThread(threading.Thread):
    def __init__(self, q_in=None, q_out=None, logger=None, data_path='') -> None:
        super().__init__()
        self._queue = q_in if q_in else queue.Queue()
        self._q_out = q_out
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._storage = storage.MainStorage(data_path=data_path)
        self._config_obj = storage.Config(os.path.join(data_path, 'config'))
        self._ref_distance = self._config_obj.get('init', 'ref_distance')
        self._th = self._config_obj.get('detect', 'threshold')
        self._angle_range_h = self._config_obj.get('detect', 'angle_range_h')
        self._angle_range_v = self._config_obj.get('detect', 'angle_range_v')
        volume_cfg = {}
        for key in volume_engine.DEFAULT_CFG:
            val = self._config_obj.get('volume', key)
            if val is not None:
                volume_cfg[key] = val
        self._analyser = Analyser(logger=logger, min_height=self._th,
                angle_range_h=self._angle_range_h,
                angle_range_v=self._angle_range_v,
                volume_config=volume_cfg)

    def feed(self, session):
        self._queue.put(session)

    def _sess_handle(self, sess):
        watch = StopWatch()
        self._logger.info('[%s]analyse start, ref:%f' % (sess['name'], sess['box_length']))
        direction = sess.get('direction')
        plate = sess.get('plate')
        used_len = 0.0
        # Outbound (loaded) truck: reuse the box dimensions measured when the
        # same plate entered empty.  This is the empty-pass calibration.
        if direction != 'in' and plate:
            try:
                truck = self._storage.truck_get(plate)
                if truck and truck.width > 0 and truck.length > 0:
                    sess['box_width'] = float(truck.width)
                    sess['box_length'] = float(truck.length)
                    used_len = float(truck.length)
                    if truck.height > 0:
                        sess['box_height'] = float(truck.height)
                    self._logger.info(
                        'truck archive hit: plate=%s w=%.2f h=%.2f l=%.2f' % (
                            plate, truck.width, truck.height, truck.length))
                else:
                    self._logger.info('truck archive miss: plate=%s' % plate)
            except Exception:
                self._logger.debug('truck archive read failed: %s',
                        traceback.format_exc())
        appevents.publish_event(appevents.APP_EV_ANALYSE_START, data={'name': sess['name']})
        watch.start()
        try:
            result = self._analyser.analyse(sess,
                    angle_range_h=self._angle_range_h,
                    angle_range_v=self._angle_range_v,
                    ref_distance=self._ref_distance)
        except:
            self._logger.error('analyse error:{}'.format(traceback.format_exc()))
            self._storage.session_finish(name=sess['name'], width=0, height=0,
                    length=0, volume=math.inf)
            sess['volume'] = math.inf
            appevents.publish_event(appevents.APP_EV_ANALYSE_FINISH, data={'name': sess['name']})
            return False
        watch.stop()
        self._logger.info('[%s]analyse finish' % sess['name'])
        appevents.publish_event(appevents.APP_EV_ANALYSE_FINISH, data={'name': sess['name']})
        if not result:
            self._logger.error('[%s]analyse failed' % sess['name'])
            self._storage.session_finish(name=sess['name'], width=0, height=0,
                    length=0, volume=math.inf)
            sess['volume'] = math.inf
            return False
        obs_len = float(getattr(result, 'observed_length', 0) or 0.0)
        if used_len and obs_len > 0 and abs(used_len - obs_len) / obs_len > 0.15:
            result.quality = min(float(result.quality or 0.0), 0.5)
            self._logger.warning(
                'archive length mismatch: plate=%s archive=%.2f observed=%.2f' % (
                    plate, used_len, obs_len))
        self._logger.info('sess:%s, plate:%s, dir:%s, timecost:%f, width:%f, height:%f, length:%f, volume:%f' % (
                sess['name'], sess['plate'], sess['direction'], watch.time_cost, result.box_width,
                result.box_height, result.box_length, result.volume))
        self._logger.info('sess:%s volume detail: load=%s capacity=%s empty=%.3f '
                'quality=%.2f coverage=%.2f plate=%s(%.2f) frames=%d/%d yaw=%.1f' % (
                sess['name'], result.volume_load, result.capacity,
                result.volume_empty, result.quality, result.coverage,
                result.plate_detected, result.plate_height, result.n_used,
                result.n_frames, result.yaw_deg))
        self._storage.session_finish(sess['name'], width=result.box_width,
                height=result.box_height, length=result.box_length,
                volume=result.volume)
        if direction == 'in' and plate:
            w = float(result.box_width or 0.0)
            h = float(result.box_height or 0.0) or float(result.empty_depth or 0.0)
            l = float(result.box_length or 0.0)
            # Box height is only trusted in a plausible range; otherwise keep
            # 0 and let the outbound trip use the configured height.
            h_meas = h if 0.6 <= h <= 1.6 else 0.0
            if 1.2 <= w <= 3.2 and 2.0 <= l <= 12.0:
                self._storage.update_truck(plate=plate, width=w,
                        height=h_meas, length=l)
                self._logger.info(
                    'truck archive saved: plate=%s w=%.2f h=%.2f(meas %.2f) l=%.2f' % (
                        plate, w, h_meas, h, l))
            else:
                self._logger.warning(
                    'truck archive skipped (invalid dims): plate=%s w=%.2f h=%.2f l=%.2f' % (
                        plate, w, h, l))
        sess['volume'] = result.volume
        sess['width'] = result.box_width
        sess['length'] = result.box_length
        sess['height'] = result.box_height
        sess['data_list'] = result.data_list
        sess['box_idx'] = result.box_idx
        result.clear()
        return True

    def stop(self):
        self._queue.put(None)
        self.join()

    def run(self) -> None:
        self._logger.info('start ...')
        while True:
            try:
                sess = self._queue.get(block=True, timeout=0.1)
            except:
                continue
            if not sess:
                break
            try:
                self._sess_handle(sess)
            except Exception as e:
                self._logger.error('sess_handle error:{}'.format(traceback.format_exc()))
                continue
            if self._q_out and not self._q_out.full():
                self._q_out.put(sess)
        self._logger.info('exit ...')