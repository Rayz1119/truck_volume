# truck_volume（渣土车方量识别系统）

基于激光雷达点云的渣土车货箱体积识别项目。当前版本在保留原 gRPC 服务入口的基础上，新增了统一体积核心、高料/低矮货物自适应算法、四分类视觉模型和部署工具。

## 作者与联系方式

- 作者：Ray Zhang
- GitHub：[@Rayz1119](https://github.com/Rayz1119)
- 邮箱：<2272289680@qq.com>

## 主要改进

- 统一体积核心 `src/volume_core.py`：在线 `analyser2.py` 和离线 `run_day.py` 调用同一套高料/低料体积逻辑。
- 高料：`batch_box_volume_v2` 几何模型（重力对齐、挡板裁剪、车沿取顶、固定箱体、逐切片积分）。
- 低料：当高料模型判为 empty 时，自动启用低矮货物 2D 高度网格。
- 视觉：`state4_v4_fp16.rknn` 四分类（空载/载货/挡板/无车），最终模型放在 `models/`。
- 车辆档案：按车牌复用进场空车尺寸，并做尺寸合法性和长度偏差校验。
- Ubuntu 24.04 / ROS2 Jazzy / Python 3.12 / RK3588 NPU 部署脚本与依赖清单。

## 目录

```text
src/        在线服务、analyser2、volume_core、几何引擎、摄像头/雷达接口
tools/      离线批处理、run_day、低矮货物算法、RKNN 转换/评估工具
tests/      体积引擎与集成测试
docs/       算法与部署说明
models/     最终 state4_v4_fp16.rknn 与标签
```

## 模型

最终板端模型：

```text
models/state4_v4_fp16.rknn
models/state4_v4_labels.txt
```

模型标签顺序：

```text
board
empty
loaded
no_vehicle
```

## 依赖

Ubuntu 24.04 / aarch64 / Python 3.12 的依赖见 `requirements-ubuntu2404.txt`；原生产环境为 Python 3.8.10 / conda / ROS Noetic，部署到旧环境时只需把纯 NumPy 的 `volume_core`、`batch_box_volume_v2.py`、`low_cargo_volume.py` 移入原 `src`，保持原 gRPC 接口和 `storage` 表结构不变。

## 注意

- 本仓库不包含原始点云数据、相机照片、客户数据、大体积离线安装包和 ONNX/校准图片。
- 相机厂商 SDK 二进制（`src/dhnetsdk/lib/*.so`、`src/tcpsdk/lib/unix/*.so`）由于体积和授权原因未提交，部署前请从原始完整包中放回对应目录。
- `result.volume` 保留原平台的带符号亏空语义；新增实载字段为 `volume_load`，容量为 `capacity`。
- 相机和邮件凭据不写入代码：`hwt_grap_image.py` 读取 `HWT_CAMERA_ADDRESS`、`HWT_CAMERA_USERNAME`、`HWT_CAMERA_PASSWORD`；`memmonitor.py` 读取 `LIDAR_MONITOR_EMAIL`、`LIDAR_MONITOR_EMAIL_PASSWORD`、`LIDAR_MONITOR_EMAIL_RECIPIENT`。
