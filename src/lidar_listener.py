import datetime
import logging
import math
import threading
import time

import rospy
import numpy
import open3d
from sensor_msgs.msg import LaserScan, PointCloud2, PointField
from sensor_msgs import point_cloud2


class LidarFrame():
    def __init__(self, seq, stamp, frame_id, angle_min, angle_max, angle_inc, 
                 scan_time, time_inc, range_min, range_max, ranges):
        self.seq = seq
        self.timestamp = stamp
        self.frame_id = frame_id
        self.angle_range = (angle_min, angle_max)
        self.angle_inc = angle_inc
        self.distance_range = (range_min, range_max)
        self.data = ranges
        self.scan_time = scan_time
        self.time_inc = time_inc
        self.arr_angle = numpy.arange(start=self.angle_range[0], 
                stop=self.angle_range[1], step=self.angle_inc)
        self._dtype = numpy.dtype({'names':['angle', 'distance', 'x', 'y'], 'formats':[float, float, float, float]})
        self._arr_coordinate = None
    def _cal_coordinate(self):
        if self._arr_coordinate is None:
            self._arr_coordinate = numpy.zeros(len(self.arr_angle), dtype=self._dtype)
        self._arr_coordinate['angle'] = self.arr_angle
        self._arr_coordinate['distance'] = self.data
        self._arr_coordinate['x'] = self._arr_coordinate['distance'] * numpy.sin(self.arr_angle)
        self._arr_coordinate['y'] = self._arr_coordinate['distance'] * numpy.cos(self.arr_angle)
        return True
    
    def cal_distance(self, angle_range=(-90, 90)):
        if self._arr_coordinate is None:
            self._cal_coordinate()
        angle_min = max(self.angle_range[0], math.radians(angle_range[0]))
        angle_max = min(self.angle_range[1], math.radians(angle_range[1]))
        if angle_max <= angle_min:
            return None
        return self._arr_coordinate[(self._arr_coordinate['angle'] >= angle_min) & 
                (self._arr_coordinate['angle'] < angle_max)]
    def correct_angle(self, target_angle):
        if self._arr_coordinate is None:
            self._cal_coordinate()
        rad = math.radians(target_angle)
        self._arr_coordinate['angle'] -= rad
        self._arr_coordinate['x'] = self._arr_coordinate['distance'] * numpy.sin(self._arr_coordinate['angle'])
        self._arr_coordinate['y'] = self._arr_coordinate['distance'] * numpy.cos(self._arr_coordinate['angle'])
        return True

class LineLidarFrame():
    def __init__(self, seq, stamp, frame_id, fields, points, reverse=False) -> None:
        self.seq = seq
        self.timestamp = stamp
        self.frame_id = frame_id
        self.fields = fields
        self.points = points
        self._arr_coordinate = None
        self._flag_reverse = reverse
        self._correct_angle = 0
        self._arr_pc = None
        

    def _parse_fields(self, fields):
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
            elif f.datatype in [f.FLOAT32, f.FLOAT64]:
                fmt = numpy.double
            else:
                return False
            dtype['formats'].append(fmt)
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
        #handle reverse flag
        arr_x = -self._arr_pc['x'] if self._flag_reverse else self._arr_pc['x']
        arr_y = self._arr_pc['y']
        arr_angle = numpy.arctan(arr_x/arr_y)
        arr_distance = numpy.sqrt(arr_x * arr_x + arr_y * arr_y)
        dtype = numpy.dtype({'names':['angle', 'distance', 'x', 'y'], 'formats':[float, float, float, float]})

        #correct angle
        if self._correct_angle:
            arr_angle -= self._correct_angle
            arr_x = arr_distance * numpy.sin(arr_angle)
            arr_y = arr_distance * numpy.cos(arr_angle)

        arr = numpy.empty(len(arr_angle), dtype = dtype)
        arr['angle'] = arr_angle
        arr['distance'] = arr_distance
        arr['x'] = arr_x
        arr['y'] = arr_y
        self._arr_coordinate = numpy.sort(arr, order='angle')
    def cal_distance(self, angle_range=(-90, 90)):
        if self._arr_coordinate is None:
            self._cal_coornidate()
        arr_angle = self._arr_coordinate['angle']
        angle_min = max(arr_angle[0], math.radians(angle_range[0]))
        angle_max = min(arr_angle[-1], math.radians(angle_range[1]))
        if angle_max <= angle_min:
            return None
        return self._arr_coordinate[(arr_angle >= angle_min) & (arr_angle < angle_max)]
    def correct_angle(self, target_angle):
        rad = math.radians(target_angle)
        if rad != self._correct_angle:
            self._correct_angle = rad
            self._arr_coordinate = None
        return True
    def reverse(self):
        self._flag_reverse = True
    def get_orignal_data(self):
        if self._arr_pc is None:
            self._parse_points()
        return self._arr_pc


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
            elif f.datatype in [f.FLOAT32, f.FLOAT64]:
                fmt = numpy.double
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
        return numpy.column_stack(data['x'], data['y'], data['z'])
    def has_intensity(self):
        dtype = self._parse_fields(fields=self.fields)
        return 'intensity' in dtype.names
    def get_zyzi(self):
        data = self.get_data()
        if 'intensity' not in data.dtype.names:
            return None
        return numpy.column_stack(data['x'], data['y'], data['z'], data['intensity'])
    def get_orignal_data(self):
        return self._arr_pc
    

        

class LidarListener():
    def __init__(self, logger=None, topic = '/scan', on_frame=None, angle_range=(-180, 180)) -> None:
        
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._logger.setLevel(logging.DEBUG)
        self.topic = topic
        self._subscriber = None
        self._on_frame = on_frame
        self._pi = 3.141593
        self._angle_range = (self._radians(angle_range[0]), self._radians(angle_range[1]))
        self._flag_pulse = False
    def _radians(slef, degree):
        return round(degree * 3.141593 / 180, 6)
    def _degree(self, radians):
        return radians * 180 / 3.141593
    def _on_scan(self, msg):
        if self._flag_pulse:
            return None
        ts = msg.header.stamp.secs + msg.header.stamp.nsecs / 1000000000
        # self._logger.debug('recv scan msg, seq:%d, stamp:%s, frame_id:%s, angle_min:%f, angle_max:%f, angle_inc:%f, time_inc:%f, scan_time:%f, range_min:%f, range_max:%f, node_count:%d'%(
        #     msg.header.seq,
        #     datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S.%f'),
        #     msg.header.frame_id,
        #     msg.angle_min, msg.angle_max, msg.angle_increment,
        #     msg.time_increment, msg.scan_time,
        #     msg.range_min, msg.range_max,
        #     len(msg.ranges)
        # ))
        if self._on_frame and callable(self._on_frame):
            angle_min = max(msg.angle_min, self._angle_range[0])
            angle_max = min(msg.angle_max, self._angle_range[1])
            if angle_max <= angle_min:
                return
            idx_start = int((angle_min - msg.angle_min) / msg.angle_increment)
            idx_end = int((angle_max - msg.angle_min) / msg.angle_increment) + 1

            angle_min = msg.angle_min + idx_start * msg.angle_increment
            angle_max = msg.angle_min + (idx_end) * msg.angle_increment
            data = numpy.array(msg.ranges)
            data[numpy.isinf(data)] = numpy.nan
            # self._logger.debug('angle range: %f - %f', angle_min, angle_max)
            # self._logger.debug('idx range: %f - %f', idx_start, idx_end)
            self._on_frame(LidarFrame(msg.header.seq, ts, msg.header.frame_id,
                    angle_min, angle_max, msg.angle_increment, msg.scan_time,
                    msg.time_increment, msg.range_min, msg.range_max, data[idx_start:idx_end]))
    def pulse(self):
        self._flag_pulse = True
    def resume(self):
        self._flag_pulse = False    
    def is_pulsed(self):
        return self._flag_pulse
    def start(self):
        if self._subscriber:
            return False
        self._subscriber = rospy.Subscriber(self.topic, LaserScan,self._on_scan, queue_size=10)
    def stop(self):
        if not self._subscriber:
            return True
        self._subscriber.unregister()
        self._subscriber = None
        return True
    def is_started(self):
        return self._subscriber is not None
    
class PointCloud2Listener():
    def __init__(self, logger=None, topic = '/point_cloud', on_frame=None, angle_range=(-180, 180)) -> None:
        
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
        ts = msg.header.stamp.secs + msg.header.stamp.nsecs / 1000000000
        if datetime.datetime.fromtimestamp(ts).year < 2025:
            ts = time.time()
        if self._on_frame and callable(self._on_frame):
            points = [p for p in point_cloud2.read_points(msg)]
            seq = msg.header.seq if msg.header.seq else self._count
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
        self._subscriber = rospy.Subscriber(self.topic, PointCloud2, self._on_scan, queue_size=10)
    def stop(self):
        if not self._subscriber:
            return True
        self._subscriber.unregister()
        self._subscriber = None
        return True
    def is_started(self):
        return self._subscriber is not None