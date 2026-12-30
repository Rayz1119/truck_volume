import cv2
import numpy
import open3d
import os
import pypcd4
import math

def map_color_from_intensity(pcd, max_intensity=3000):

    try :
        arr_intensity = (pcd.point.intensity.numpy() * 255 / max_intensity)
    except:
        return False
    arr_invalid_mask = (arr_intensity > max_intensity).reshape((arr_intensity.size,))
    arr_gray = numpy.arange(256, dtype=numpy.uint8)
    arr_colormap = cv2.applyColorMap(arr_gray, cv2.COLORMAP_VIRIDIS)
    arr_colormap = cv2.cvtColor(arr_colormap, cv2.COLOR_BGR2RGB)
    arr_colormap = arr_colormap.reshape((arr_colormap.shape[0], 3))
    arr_intensity = arr_intensity.astype(numpy.uint8).reshape((arr_intensity.size,))
    arr_color = arr_colormap[arr_intensity].astype(numpy.float32)/255
    arr_color[arr_invalid_mask] = (0,0,0)
    pcd.point.colors = arr_color
    return True

def read_pcd(filename):
    if not os.path.exists(filename):
        return None
    try:
        pcd4 = pypcd4.PointCloud.from_path(filename)
    except:
        return None
    arr_idx = numpy.arange(pcd4.points, dtype=numpy.int32)
    arr_coord = numpy.column_stack((arr_idx / pcd4.metadata.width, 
            arr_idx % pcd4.metadata.width)).astype(numpy.int32)
    pcd = open3d.t.geometry.PointCloud()
    pcd.point.positions = pcd4.numpy(('x', 'y', 'z'))
    if 'intensity' in pcd4.fields:
        pcd.point.intensity = pcd4.numpy(('intensity', ))
    pcd.point.coord = arr_coord
    return pcd
def read_pcd_from_fp(fp):
    try:
        pcd4 = pypcd4.PointCloud.from_fileobj(fp)
    except:
        return None
    arr_idx = numpy.arange(pcd4.points, dtype=numpy.int32)
    arr_coord = numpy.column_stack((arr_idx / pcd4.metadata.width, 
            arr_idx % pcd4.metadata.width)).astype(numpy.int32)
    pcd = open3d.t.geometry.PointCloud()
    pcd.point.positions = pcd4.numpy(('x', 'y', 'z'))
    if 'intensity' in pcd4.fields:
        pcd.point.intensity = pcd4.numpy(('intensity', ))
    pcd.point.coord = arr_coord
    return pcd
def create_pcd_from_xyzi(xyzi, width=0):
    '''
        create PointCloud object from points data

        Args:
            xyzi(numpy.ndarray): point data
            width(int): width of point cloud data
            height(int): height of point cloud data
        Returns:
            open3d.t.geometry.PointCloud: pointcloud object
    '''
    pcd = open3d.t.geometry.PointCloud()
    if not width:
        width = len(xyzi)
    height = math.ceil(len(xyzi) / width)
    
    arr_idx = numpy.arange(len(xyzi))
    arr_coord = numpy.column_stack((arr_idx / width, 
            arr_idx % width)).astype(numpy.int32)
    pcd.point.positions = xyzi[:, :3].astype(numpy.float32)
    pcd.point.intensity = xyzi[:, 3].astype(numpy.float32)
    
    return pcd

def create_pcd_from_xyz(xyz):
    '''
        create PointCloud object from points data

        Args:
            xyz(numpy.ndarray): point data
        Returns:
            open3d.t.geometry.PointCloud: pointcloud object
    '''
    pcd = open3d.t.geometry.PointCloud()
    pcd.point.positions = xyz.astype(numpy.float32)
    
    return pcd

def cluster(pcd, eps=0.1, min_points=10, min_points_component=1000):
    labels = pcd.cluster_dbscan(eps=eps, min_points=min_points)
    arr_labels = labels.numpy()
    if not numpy.count_nonzero(arr_labels >= 0):
        return []
    arr_label, arr_cnt = numpy.unique(arr_labels, return_counts=True)
    cluster_list = []
    for idx, label in enumerate(arr_label):
        if label < 0:
            continue
        if arr_cnt[idx] < min_points_component:
            continue
        cluster_list.append(pcd.select_by_mask(arr_labels == label))
    return cluster_list


def plane_from_xy(plane, ref_pcd):
    arr_plane = plane.numpy()
    arr_points = ref_pcd.point.positions.numpy()
    arr_z = -(arr_plane[0] * arr_points[:,0] + arr_plane[1] * arr_points[:,1] + arr_plane[3])/arr_plane[2]
    pcd = ref_pcd.clone()
    pcd.point.positions[:,2] = arr_z.astype(numpy.float32)
    return pcd

def align_from_z(pcd, return_rotation=False):
    box_ori = pcd.get_oriented_bounding_box()
    extent = box_ori.extent.numpy().tolist()
    pcd_tmp = pcd.clone()
    pcd_tmp.point.positions[:,2] = 1
    pcd_plane2 = pcd_tmp.clone()
    pcd_plane2.point.positions[:,2] = (1 + extent[1] / 2)
    pcd_tmp = pcd_tmp.append(pcd_plane2)

    box = pcd_tmp.get_oriented_bounding_box()
    box.rotation[:] = rotation_matrix_align(box.rotation.numpy())[:]
    rotation = box.rotation.T()
    pcd_result = pcd.clone()
    pcd_result.rotate(rotation, center=box.center)
    if return_rotation:
        return (pcd_result, rotation)
    return pcd_result

def align_from_y(pcd, return_rotation=False):
    box_ori = pcd.get_oriented_bounding_box()
    extent = box_ori.extent.numpy().tolist()
    pcd_tmp = pcd.clone()
    pcd_tmp.point.positions[:,1] = 1
    pcd_plane2 = pcd_tmp.clone()
    pcd_plane2.point.positions[:,1] = 1 + (extent[0] + extent[2])/2
    pcd_tmp = pcd_tmp.append(pcd_plane2)
    box = pcd_tmp.get_oriented_bounding_box()
    rotation = rotation_matrix_align(box.rotation.numpy()).T
    pcd_result = pcd.clone()
    pcd_result.rotate(rotation, center=box.center)
    if return_rotation:
        return (pcd_result, rotation)
    return pcd_result


def align_from_side_edges(pcd, margin=0.1):
    """基于侧壁边缘点精化水平偏航角。

    OBB 对齐受货物表面形状影响，存在残余偏航误差。
    货箱侧壁点天然平行于行驶方向（x 轴），对其做 x-y 平面 PCA，
    取第一主方向与 x 轴的夹角作为修正量，施加小量旋转消除残差。

    Args:
        pcd:    已经过粗对齐的货箱点云（x ≈ 行驶方向，y ≈ 宽度方向）
        margin: y 方向边缘带宽度（米，默认 0.1m）
    Returns:
        修正后的点云；若边缘点不足则原样返回
    """
    positions = pcd.point.positions.numpy()
    all_y = positions[:, 1]

    y_lo = numpy.percentile(all_y, 5)
    y_hi = numpy.percentile(all_y, 95)
    edge_mask = (all_y <= y_lo + margin) | (all_y >= y_hi - margin)
    if edge_mask.sum() < 10:
        return pcd

    xy = positions[edge_mask, :2]
    xy_centered = xy - xy.mean(axis=0)
    _, _, vt = numpy.linalg.svd(xy_centered, full_matrices=False)
    direction = vt[0]

    if direction[0] < 0:
        direction = -direction

    angle = numpy.arctan2(direction[1], direction[0])
    c, s = numpy.cos(-angle), numpy.sin(-angle)
    R = numpy.eye(3)
    R[0, 0], R[0, 1] = c, -s
    R[1, 0], R[1, 1] = s,  c

    pcd_result = pcd.clone()
    pcd_result.rotate(R, center=pcd.get_center())
    return pcd_result


def align_from_side_lines(pcd, margin=0.15):
    """通过分别拟合车厢左右两侧直线精化水平偏航角。

    对左侧壁和右侧壁分别做独立 SVD 直线拟合，以各自最大奇异值
    （直线线性程度）为权重加权平均两条直线方向，作为精确的行驶方向
    （x 轴），施加绕 z 轴的修正旋转。

    Args:
        pcd:    已经过 align_from_z 粗对齐的点云（x ≈ 行驶方向）
        margin: 侧壁边缘采样带宽（米，默认 0.15m）
    Returns:
        修正偏航角后的点云；若两侧点均不足则原样返回
    """
    positions = pcd.point.positions.numpy()
    all_y = positions[:, 1]

    y_lo = numpy.percentile(all_y, 5)
    y_hi = numpy.percentile(all_y, 95)

    side_masks = [
        all_y <= y_lo + margin,   # 左壁
        all_y >= y_hi - margin,   # 右壁
    ]

    directions = []
    weights = []
    for mask in side_masks:
        if mask.sum() < 10:
            continue
        xy = positions[mask, :2]
        xy -= xy.mean(axis=0)
        _, sv, vt = numpy.linalg.svd(xy, full_matrices=False)
        d = vt[0]
        if d[0] < 0:
            d = -d
        directions.append(d)
        weights.append(float(sv[0]))

    if not directions:
        return pcd

    w = numpy.array(weights)
    w /= w.sum()
    avg_dir = sum(wi * di for wi, di in zip(w, directions))
    avg_dir = avg_dir / numpy.linalg.norm(avg_dir)

    angle = numpy.arctan2(avg_dir[1], avg_dir[0])
    if abs(angle) < 1e-5:
        return pcd

    c, s = numpy.cos(-angle), numpy.sin(-angle)
    R = numpy.eye(3)
    R[0, 0], R[0, 1] = c, -s
    R[1, 0], R[1, 1] = s,  c

    pcd_result = pcd.clone()
    pcd_result.rotate(R, center=pcd.get_center())
    return pcd_result


def align_from_zpeak_lines(pcd, left_idx, right_idx):
    """Use z-peak edge points to refine residual yaw angle via SVD."""
    positions = pcd.point.positions.numpy()
    directions, weights = [], []
    for idx in (left_idx, right_idx):
        if len(idx) < 5:
            continue
        pts = positions[idx, :2]
        pts = pts - pts.mean(axis=0)
        _, sv, vt = numpy.linalg.svd(pts, full_matrices=False)
        d = vt[0]
        if d[0] < 0:
            d = -d
        directions.append(d)
        weights.append(float(sv[0]))
    if not directions:
        return pcd
    w = numpy.array(weights)
    w /= w.sum()
    avg_dir = sum(wi * di for wi, di in zip(w, directions))
    avg_dir /= numpy.linalg.norm(avg_dir)
    angle = numpy.arctan2(avg_dir[1], avg_dir[0])
    if abs(angle) < 1e-4 or abs(angle) > 0.3:
        return pcd
    c, s = numpy.cos(-angle), numpy.sin(-angle)
    R = numpy.eye(3)
    R[0, 0], R[0, 1] = c, -s
    R[1, 0], R[1, 1] = s, c
    result = pcd.clone()
    result.rotate(R, center=pcd.get_center())
    return result


def shadow_z(pcd, z=0):
    shadow = pcd.clone()
    shadow.point.positions[:,2] = z
    return shadow


def find_edge_points(pcd):
    if not pcd:
        return None
    try:
        arr_coord = pcd.point.coord.numpy()
    except:
        return None

    # 向量化实现：lexsort + unique 一次找出每行/列的边缘点
    order_row = numpy.lexsort((arr_coord[:, 1], arr_coord[:, 0]))
    sorted_row_key = arr_coord[order_row, 0]
    _, row_first = numpy.unique(sorted_row_key, return_index=True)
    _, row_last_rev = numpy.unique(sorted_row_key[::-1], return_index=True)
    row_last = len(order_row) - 1 - row_last_rev
    row_pts = order_row[numpy.concatenate([row_first, row_last])]

    order_col = numpy.lexsort((arr_coord[:, 0], arr_coord[:, 1]))
    sorted_col_key = arr_coord[order_col, 1]
    _, col_first = numpy.unique(sorted_col_key, return_index=True)
    _, col_last_rev = numpy.unique(sorted_col_key[::-1], return_index=True)
    col_last = len(order_col) - 1 - col_last_rev
    col_pts = order_col[numpy.concatenate([col_first, col_last])]

    points = numpy.concatenate([row_pts, col_pts])
    return points
    

def boundry(pcd, radius:float, max_nn:int = 30, angle_threshold:float = 90.0):
    boundaries, mask = pcd.compute_boundary_points(radius, max_nn, angle_threshold)
    outlier = pcd.select_by_mask(mask, invert=True)
    return boundaries, outlier

def convert_distance(pcd, ref_z=7, min_height=1):
    pcd.point.positions[:,2] = ref_z - pcd.point.positions[:,2]
    pcd = pcd.select_by_mask(pcd.point.positions[:,2] >= min_height)
    return pcd

def perform_analyse(pcd, ref_z=7, min_height=1):
    pcd, mask = pcd.remove_non_finite_points()
    pcd.point.positions[:2] = ref_z - pcd.point.positions[:2]
    pcd = pcd.select_by_mask(pcd.point.positions[:2] >= min_height)
    cluster_list = cluster(pcd=pcd, eps=0.1, min_points=10, min_points_component=1000)
    if not cluster_list:
        return None
    
def rotation_matrix(axis, degree):
    angle = numpy.deg2rad(degree)
    """返回绕任意轴旋转的旋转矩阵"""
    c = numpy.cos(angle)
    s = numpy.sin(angle)
    t = 1 - c
    x, y, z = axis
    return numpy.array([[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
                     [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
                     [t * x * z - s * y, t * y * z + s * x, t * z * z + c]])

def rotation_2_axis_angle(r):
    angle = numpy.arccos((r[0][0] + r[1][1] + r[2][2] - 1)/2)
    s = numpy.sin(angle)
    x = (r[2][1] - r[1][2])/(2 * s)
    y = (r[0][2] - r[2][0])/(2 * s)
    z = (r[1][0] - r[0][1])/(2 * s)
    return ((x, y, z), angle)

def fix_points_z(pcd_from, pcd_to, index_list, step=0.01):
    
    arr_from = pcd_from.point.positions.numpy()[index_list]
    arr_to = pcd_to.point.positions.numpy()[index_list]

    arr_distance = arr_to[:,2] - arr_from[:,2]
    flag_inc = True
    if (arr_distance >= 0).all():
        flag_inc = True
    elif(arr_distance <= 0).all():
        flag_inc = False
        arr_distance = -arr_distance
    else:
        return None
    arr_tmp = numpy.copy(arr_from)
    mask = None
    points = numpy.empty((0, 3))
    while True:
        arr_tmp[:, 2] += (step if flag_inc else -step)
        arr_distance -= step
        mask = arr_distance >= 0
        if not mask.any():
            break
        points = numpy.concatenate((points, arr_tmp[mask]))
        if not mask.all():
            arr_tmp = arr_tmp[mask]
            arr_distance = arr_distance[mask]
    return points


def rotation_matrix_to_axis_angle(R):
    """
    将 3x3 旋转矩阵解算为轴-角表示。
    
    参数:
        R: 3x3 旋转矩阵 (numpy array)
    
    返回:
        k: 旋转轴 (单位向量)
        theta: 旋转角 (弧度)
    """
    # 确保输入是 3x3 矩阵
    assert R.shape == (3, 3), "输入必须是 3x3 矩阵"
    
    # 计算迹
    trace_R = numpy.trace(R)
    
    # 计算旋转角
    cos_theta = (trace_R - 1.0) / 2.0
    cos_theta = numpy.clip(cos_theta, -1.0, 1.0)
    theta = numpy.arccos(cos_theta)
    
    # 处理特殊情况
    if numpy.isclose(theta, 0.0):
        # 无旋转
        return numpy.array([1.0, 0.0, 0.0]), 0.0  # 轴方向任意
    
    elif numpy.isclose(theta, numpy.pi):
        # 180度旋转
        # 使用 R + I 的列向量
        R_plus_I = R + numpy.eye(3)
        # 找到范数最大的列
        col_norms = numpy.linalg.norm(R_plus_I, axis=0)
        max_col_idx = numpy.argmax(col_norms)
        k = R_plus_I[:, max_col_idx]
        k = k / numpy.linalg.norm(k)  # 归一化
        # 注意：k 和 -k 都是有效的（180度旋转）
        return k, theta
        
    else:
        # 一般情况
        sin_theta = numpy.sin(theta)
        kx = (R[2, 1] - R[1, 2]) / (2 * sin_theta)
        ky = (R[0, 2] - R[2, 0]) / (2 * sin_theta)
        kz = (R[1, 0] - R[0, 1]) / (2 * sin_theta)
        k = numpy.array([kx, ky, kz])
        # 归一化（理论上已是单位向量，但数值误差可能需要）
        k = k / numpy.linalg.norm(k)
        return k, theta


def find_planes(pcd, num_iterations = 10, min_points=100, distance_threshold=0.01):
    all_planes = []
    remaining_pcd = pcd

    for i in range(num_iterations):
        plane_model, inliers = remaining_pcd.segment_plane(
            distance_threshold=distance_threshold,
            ransac_n=3,
            num_iterations=1000
        )
        if len(inliers) < min_points:  # 如果内点太少，停止
            continue
            
        inlier_cloud = remaining_pcd.select_by_index(inliers)
        all_planes.append((inlier_cloud, plane_model))
        # 更新剩余点云
        remaining_pcd = remaining_pcd.select_by_index(inliers, invert=True)
        
    return all_planes

def distance_to_plane(points, q, n, signed=True):
    n = n / numpy.linalg.norm(n)
    # 计算每个点到平面的有符号距离
    vectors = points - q  # P - Q
    signed_distances = numpy.dot(vectors, n)  # 点积

    if signed:
        return signed_distances
    # 无符号距离（绝对值）
    distances = numpy.abs(signed_distances)
    return distances

def find_plane_via_normals(pcd, target_normals, max_angle_degree=5):
    target_normals = numpy.array(target_normals, dtype=numpy.float32)
    target_normals /= numpy.linalg.norm(target_normals)
    cos = numpy.cos(numpy.deg2rad(max_angle_degree))
    try:
        arr_normals = pcd.point.normals.numpy()
    except:
        arr_normals = None
        pass
    if arr_normals is None:
        pcd.estimate_normals()
        pcd.orient_normals_towards_camera_location()
        arr_normals = pcd.point.normals.numpy()
    arr_cos = numpy.dot(arr_normals, target_normals)
    mask = numpy.abs(arr_cos) > cos
    return pcd.select_by_mask(mask), mask

def random_color():
    rnd = numpy.random.default_rng()
    return rnd.random(3, numpy.float32)

def vector_theta_degree(v1, v2):
    vec_1 = numpy.asarray(v1)
    vec_2 = numpy.asarray(v2)
    normal_vec_1 = vec_1 / numpy.linalg.norm(vec_1)
    normal_vec_2 = vec_2 / numpy.linalg.norm(vec_2)
    cos_theta = numpy.dot(normal_vec_1, normal_vec_2)
    return numpy.rad2deg(numpy.arccos(numpy.clip(cos_theta, -1, 1)))

def distance_to_obb(points, obb, signed=True):
    points = numpy.array(points)
    center = obb.center.numpy()      # (3,) 中心点
    extent = obb.extent.numpy()      # (3,) 包围盒在三个轴上的全长
    half_extent = extent / 2.0           # 半长
    # 三个主轴方向（单位向量，R 的列）
    axis_x = obb.rotation[:, 0].numpy()  # x 轴方向
    axis_y = obb.rotation[:, 1].numpy()  # y 轴方向
    axis_z = obb.rotation[:, 2].numpy()  # z 轴方向
    faces = [
        ( axis_x, center + axis_x * half_extent[0]),  # +x 面, n, q
        (-axis_x, center - axis_x * half_extent[0]),  # -x 面
        ( axis_y, center + axis_y * half_extent[1]),  # +y 面
        (-axis_y, center - axis_y * half_extent[1]),  # -y 面
        ( axis_z, center + axis_z * half_extent[2]),  # +z 面
        (-axis_z, center - axis_z * half_extent[2]),  # -z 面
    ]
    distance = [distance_to_plane(points=points, q=q, n=n, signed=signed) for n, q in faces]
    return numpy.asarray(distance)

def rotation_matrix_align(r):
    u1, u2, u3 = r[:, 0], r[:, 1], r[:, 2]
    # 定义期望方向（例如：第一主轴希望接近 +x 方向）
    desired_dir_u1 = numpy.array([1, 0, 0])
    desired_dir_u2 = numpy.array([0, 1, 0])  # 可选
    desired_dir_u3 = numpy.array([0, 0, 1])  # 可选
    # 调整符号
    if numpy.dot(u1, desired_dir_u1) < 0:
        u1 = -u1
    if numpy.dot(u2, desired_dir_u2) < 0:
        u2 = -u2
    if numpy.dot(u3, desired_dir_u3) < 0:
        u3 = -u3

    # 构造旋转矩阵（从局部到世界）
    R = numpy.column_stack([u1, u2, u3])

    # 强制右手系（确保 det(R) == +1）
    if numpy.linalg.det(R) < 0:
        R[:, 2] *= -1  # 翻转 z 轴（最小方差方向）
    return R


# 基于法向量变化估计曲率
def compute_curvature(pcd, radius=0.01):
    if type(pcd) == open3d.t.geometry.PointCloud:
        pcd = pcd.to_legacy()
    points = numpy.asarray(pcd.points)
    normals = numpy.asarray(pcd.normals)
    tree = open3d.geometry.KDTreeFlann(pcd)
    
    curvatures = []
    for i in range(len(points)):
        [k, idx, _] = tree.search_radius_vector_3d(points[i], radius=radius)
        if k < 2:
            curvatures.append(0)
            continue
        cov = numpy.cov(normals[idx[:k]].T)
        eigenvals = numpy.linalg.eigvalsh(cov)
        curvature = eigenvals[0] / eigenvals.sum()  # 最小特征值占比
        curvatures.append(curvature)
    return numpy.array(curvatures)

def slice(pcd, axis=0, intv=0.1):
    pieces = []
    points = pcd.point.positions.numpy()
    val_min = points[:, axis].min()
    val_max = points[:, axis].max()
    val = val_min if intv > 0 else val_max
    while val < val_max if intv > 0 else val > val_min:
        if intv > 0:
            mask = (points[:, axis] >= val) & (points[:, axis] < val + intv)
        else:
            mask = (points[:, axis] >= val + intv) & (points[:, axis] < val)
        if mask.any():
            piece = pcd.select_by_mask(mask)
            pieces.append((piece, mask))
        val += intv
    return pieces


        