# Ubuntu 24.04（NanoPC-T6 Plus / RK3588）部署说明

适用目标：Ubuntu 24.04 aarch64、Python 3.12、16GB 内存 + 64GB eMMC。

## 1. 为什么需要这些适配

| 项 | 说明 |
|---|---|
| ROS2 | 原启动脚本用 ROS Noetic + conda，Ubuntu 24.04 没有 Noetic；代码实际用的是 ROS2（`rclpy`、`sensor_msgs_py`），改用 **ROS2 Jazzy** |
| open3d | 0.18/0.19 没有 Linux ARM + Python 3.12 的 wheel；**0.20.0 有 cp312 aarch64 wheel**，直接 pip 安装 |
| numpy | 固定 **1.26.4**：兼容 open3d 0.20，也为后续 RKNN（要求 numpy<2）留好条件 |
| protobuf | 现有 `*_pb2.py` 由 protoc **5.26.1** 生成，固定 `protobuf==5.26.1` |
| grpc | 生成的 `*_pb2_grpc.py` 要求 `grpcio>=1.64` |
| websockets | `websocket_async.py` 使用 `websockets.asyncio.server`，需要 `websockets>=13` |
| opencv | 使用 `opencv-python-headless==4.10.0.84`，满足 RKNN 后续 `<4.12` 的限制 |
| 厂商库 | `src/dhnetsdk/lib`、`src/tcpsdk/lib/unix` 下的 `.so` 均为 **aarch64**，不用替换；大华 SDK 运行时会查找 `libssl.so` / `libcrypto.so`，所以部署脚本安装了 `libssl-dev` |

## 2. 部署步骤

```bash
# 1) 代码放到 /opt/lidar_app
sudo mkdir -p /opt/lidar_app
sudo unzip lidar_app_ubuntu2404_deploy.zip -d /opt/lidar_app
sudo chmod +x /opt/lidar_app/*.sh

# 2) （重要）把旧设备上的 data/config 拷过来
#    ref_distance、detect、camera、volume、volume_service、volume 标定都在里面
sudo cp -r /old/device/data/config /opt/lidar_app/data/

# 3) 安装依赖（需要联网）
cd /opt/lidar_app
sudo bash deploy_ubuntu2404.sh
```

`deploy_ubuntu2404.sh` 会：

1. apt 安装 ROS2 Jazzy：`ros-jazzy-ros-base`、`ros-jazzy-sensor-msgs-py`；
2. 创建 `venv`（`--system-site-packages`，让 venv 能看到系统的 `rclpy`）；
3. pip 安装 `requirements-ubuntu2404.txt`；
4. 做 import 检查（numpy / scipy / cv2 / open3d / pypcd4 / grpc / rclpy / protobuf）。

## 3. 启动

```bash
# 前台测试
cd /opt/lidar_app
bash start.sh

# 或 systemd
sudo cp /opt/lidar_app/lidar_app_ubuntu2404.service /etc/systemd/system/lidar_app.service
sudo systemctl daemon-reload
sudo systemctl enable --now lidar_app
journalctl -u lidar_app -f
```

supervisor 方式使用 `lidar_app_ubuntu2404.conf`。

`start.sh` 的含义（实际逻辑在 `start_ubuntu2404.sh`）：

```bash
source /opt/ros/jazzy/setup.bash
source /opt/lidar_app/venv/bin/activate
export LD_LIBRARY_PATH=/opt/lidar_app/src/dhnetsdk/lib:/opt/lidar_app/src/tcpsdk/lib/unix:$LD_LIBRARY_PATH
python3 /opt/lidar_app/src/main.py
```

`main.py` 使用 `../data`（即 `/opt/lidar_app/data`）作为数据目录。

## 4. 生产还需要确认的外部依赖

这些不在代码包里，需要另外安装或配置：

1. **激光雷达 ROS2 驱动**
   - 本服务订阅话题：`/xtsdk_ros/xtsdk_node/points`；
   - 需要把厂商的 `xtsdk_ros` 节点装到这块板子上，并用 **ROS2 Jazzy** 编译/运行；
   - 如果厂商只提供旧版 ROS2 的预编译包，需要拿源码在 Jazzy 下重新编译。
2. **相机**
   - 海康 RTSP 用 `rtsp_cam.py`（OpenCV）；大华用 `dhnetsdk`；
   - 配置文件 `[camera]` 从旧设备拷过来。
3. **平台**
   - 平台调用本机 gRPC 端口 `10000`（`Start / Status / VolumeEvent`）；
   - 本机向平台回报的地址在 `[volume_service] address/port`，把 `address` 改成平台 IP。
4. **标定配置**
   - `data/config` 里的 `init.ref_distance`、`detect` 参数、`volume.*` 是现场参数，必须沿用旧设备的；
   - 没有旧配置时，程序会用默认值（`ref_distance=0`），方量不可用。

## 5. 离线工具（不需要 ROS / 相机 / 雷达）

离线工具只需要 numpy、pandas、Pillow、python-docx，已包含在 venv 里：

```bash
cd /opt/lidar_app
source /opt/ros/jazzy/setup.bash
source venv/bin/activate
python3 tools/run_day.py --root /path/to/20260624 \
  --csv /root/out.csv --docx /root/out.docx --max-frames 3 --legacy
```

## 6. NPU（后续视觉模型）

当前只用到 CPU，没有装 RKNN 运行时。以后要上视觉模型时：

- 在 PC 用 `rknn-toolkit2` 转 `.rknn`（`target_platform='rk3588'`）；
- 板子安装 RKNN Runtime / `rknn-toolkit-lite2`（Python 3.7~3.12，numpy<2，opencv<4.12，与本环境固定版本一致）；
- 用 `sudo cat /sys/kernel/debug/rknpu/load` 观察 NPU 占用。
