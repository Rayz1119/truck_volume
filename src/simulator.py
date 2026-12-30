import argparse
import logging
import os
import pathlib
import sys
import time

import numpy
import pypcd4
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, QoSDurabilityPolicy, QoSReliabilityPolicy
from sensor_msgs.msg import PointCloud2, PointField
from sensor_msgs_py import point_cloud2


class PCDPublisher(Node):

    def __init__(self, topic, frame_id, data_list, hz):
        super().__init__('minimal_publisher')
        self.frame_id = frame_id
        self._topic = topic
        self._publisher = self.create_publisher(PointCloud2, topic, QoSProfile(
            depth = 10, 
            reliability=QoSReliabilityPolicy.BEST_EFFORT,
        ))
        timer_period = 1 / hz # seconds
        self.timer = self.create_timer(timer_period, self.timer_callback)
        self.i = 0
        self.data_list = data_list
        self.flag_finish = False
        self._logger = logging.getLogger(self.__class__.__name__)

    def build_pointcloud2(self, pcd:pypcd4.PointCloud):
        msg = PointCloud2()
        arr_data = pcd.numpy(['x', 'y', 'z', 'intensity']).astype(numpy.float32)
        ts = time.time()
        msg.header.stamp.sec = int(ts)
        msg.header.stamp.nanosec= int((ts - msg.header.stamp.sec) * 1000000000)
        msg.header.frame_id = self.frame_id
        msg.height = pcd.metadata.height
        msg.width = pcd.metadata.width
        msg.fields = [
            PointField(name='x', offset=0, datatype=PointField.FLOAT32, count=1),
            PointField(name='y', offset=4, datatype=PointField.FLOAT32, count=1),
            PointField(name='z', offset=8, datatype=PointField.FLOAT32, count=1),
            PointField(name='intensity', offset=12, datatype=PointField.FLOAT32, count=1),
        ]
        msg.is_dense = not numpy.isnan(arr_data).any()
        msg.is_bigendian = False
        msg.point_step = 16
        msg.row_step = msg.point_step * msg.width
        msg.data = arr_data.tobytes()
        return msg


    def timer_callback(self):
        if not self.data_list:
            self.flag_finish = True
            self.destroy_timer(self.timer)
            return 
        msg = self.build_pointcloud2(self.data_list.pop(0))
        if not msg:
            return

        self._logger.info('Publishing: "%s-%d"' % (self.frame_id, self.i))
        self._publisher.publish(msg)
        self.i += 1

def get_logger(format='%(asctime)s: %(funcName)s [%(levelname)s] %(message)s', level=logging.DEBUG):
    formatter = logging.Formatter(format)
    formatter.default_msec_format = '%s,%07.3f'
    handler = logging.StreamHandler()
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(formatter)
    logger = logging.getLogger('main')
    logger.addHandler(handler)
    logger.setLevel(level)
    return logger
def main(topic, frame_id, data_path, hz):
    logging.basicConfig(format='%(asctime)s: %(funcName)s [%(levelname)s] %(message)s', level=logging.DEBUG)
    logger = get_logger()
    data_list = []
    id_list = []
    for root, dirs, filenames in os.walk(data_path):
        for filename in filenames:
            name, ext = os.path.splitext(filename)
            if ext != '.pcd':
                continue
            id_list.append(int(name))
            data_list.append(pypcd4.PointCloud.from_path(os.path.join(root, filename)))
    arr_idx = numpy.argsort(id_list)
    data_sorted = []
    for i in arr_idx:
        data_sorted.append(data_list[i])
    rclpy.init()

    minimal_publisher = PCDPublisher(topic=topic, frame_id=frame_id,
            data_list=data_sorted, hz=hz)

    try:
        while rclpy.ok():
            rclpy.spin_once(minimal_publisher)
            time.sleep(0.01)
            if minimal_publisher.flag_finish:
                break
    except:
        logger.error('error', exc_info=sys.exc_info())
        pass

    # Destroy the node explicitly
    # (optional - otherwise it will be done automatically
    # when the garbage collector destroys the node object)
    minimal_publisher.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    parser = argparse.ArgumentParser('simulator')
    parser.add_argument('topic', type=str)
    parser.add_argument('frame_id', type=str)
    parser.add_argument('data_path', type=pathlib.Path)
    parser.add_argument('hz', type=int, default=1)
    args = parser.parse_args()
    main(args.topic, args.frame_id, args.data_path, args.hz)