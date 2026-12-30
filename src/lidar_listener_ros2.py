import datetime
import logging
import math
import threading
import time

import rclpy
import numpy

from rclpy.node import Node
from rclpy.qos import QoSProfile
from sensor_msgs.msg import PointCloud2, PointField
from sensor_msgs_py import point_cloud2

class PointCloudFrame():
    def __init__(self, seq, stamp, frame_id, fields, points, width, height, reverse=False) -> None:
        self.seq = seq
        self.timestamp = stamp
        self.frame_id = frame_id
        self.fields = fields
        self.points = points
        self.width = width
        self.height = height
        self._arr_coordinate = None
        self._flag_reverse = reverse
        self._correct_angle = 0
        self._arr_pc = None
        self._dtype = None
        

    def _parse_fields(self, fields):
        if self._dtype:
            return self._dtype
        dtype = {'names':[], 'formats':[]}
        for f in fields:
            if type(f) != PointField:
                return False
            dtype['names'].append(f.name)
            fmt = None
            if f.datatype == f.INT8:
                fmt = numpy.int8
            elif f.datatype == f.UINT8:
                fmt = numpy.uint8
            elif f.datatype == f.INT16:
                fmt = numpy.int16
            elif f.datatype == f.UINT16:
                fmt = numpy.uint16
            elif f.datatype == f.INT32:
                fmt = numpy.int32
            elif f.datatype == f.UINT32:
                fmt = numpy.uint32
            elif f.datatype == f.FLOAT32:
                fmt = numpy.float32
            elif f.datatype == f.FLOAT64:
                fmt = numpy.float64
            else:
                return False
            dtype['formats'].append(fmt)
        self._dtype = dtype
        return dtype
    def _parse_points(self, fields=None, points=None):
        if fields is None:
            fields = self.fields
        if points is None:
            points = self.points
        dtype = self._parse_fields(fields=fields)        
        if not dtype:
            return False
        self._arr_pc = numpy.array(points, dtype=dtype)
        return True
    def _cal_coornidate(self):
        if self._arr_pc is None:
            self._parse_points()
        self._arr_coordinate = numpy.copy(self._arr_pc)
        if self._flag_reverse:
            self._arr_coordinate['x'] = -self._arr_coordinate['x']
    def reverse(self):
        self._flag_reverse = True
    def get_data(self):
        if self._arr_coordinate is None:
            self._cal_coornidate()
        return self._arr_coordinate
    def get_xyz(self):
        data = self.get_data()
        return numpy.column_stack((data['x'], data['y'], data['z']))
    def has_intensity(self):
        dtype = self._parse_fields(fields=self.fields)
        return 'intensity' in dtype.names
    def get_zyzi(self):
        data = self.get_data()
        if 'intensity' not in data.dtype.names:
            return None
        return numpy.column_stack((data['x'], data['y'], data['z'], data['intensity']))
    def get_orignal_data(self):
        return self._arr_pc
        
class PointCloud2Listener(Node):
    def __init__(self, name='listener', logger=None, topic = '/point_cloud', on_frame=None, angle_range=(-180, 180)) -> None:
        super().__init__(name)
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self.topic = topic
        self._subscriber = None
        self._on_frame = on_frame
        self._pi = 3.141593
        self._angle_range = (self._radians(angle_range[0]), self._radians(angle_range[1]))
        self._flag_pulse = False
        self._count = 0
    def _radians(slef, degree):
        return round(degree * 3.141593 / 180, 6)
    def _degree(self, radians):
        return radians * 180 / 3.141593
    def _on_scan(self, msg):
        if self._flag_pulse:
            return None
        self._count += 1
        ts = msg.header.stamp.sec + msg.header.stamp.nanosec / 1000000000
        if datetime.datetime.fromtimestamp(ts).year < 2025:
            ts = time.time()
        if self._on_frame and callable(self._on_frame):
            points = [p for p in point_cloud2.read_points(msg)]
            seq = self._count
            self._on_frame(PointCloudFrame(seq, ts, msg.header.frame_id,
                    msg.fields, points, msg.width, msg.height))
    def pulse(self):
        self._flag_pulse = True
    def resume(self):
        self._flag_pulse = False
    def is_pulsed(self):
        return self._flag_pulse
    def start(self):
        if self._subscriber:
            return False
        # self._subscriber = rospy.Subscriber(self.topic, PointCloud2, self._on_scan, queue_size=10)
        self._subscriber = self.create_subscription(
            PointCloud2,
            self.topic,
            self._on_scan,
            QoSProfile(depth=10))  # 队列大小 → QoS profile
    def stop(self):
        if not self._subscriber:
            return True
        self.destroy_subscription(self._subscriber)
        self._subscriber = None
        return True
    def is_started(self):
        return self._subscriber is not None