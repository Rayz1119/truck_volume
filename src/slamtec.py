import logging
import datetime
import threading
import math

import rospy
import numpy
from sensor_msgs.msg import LaserScan
class ROSLidar():
    def __init__(self, topic='/scan', frame_id='') -> None:
        self.topic = topic
        self.frame_id = frame_id
        self._logger = logging.getLogger(self.__class__.__name__)
        
        self._thread = None


    def _on_scan(self, msg):
        ts = msg.header.stamp.secs + msg.header.stamp.nsecs / 1000000000
        self._logger.debug('recv scan msg, seq:%d, stamp:%s, frame_id:%s, \
                angle_min:%f, angle_max:%f, angle_inc:%f, \
                time_inc:%f, scan_time:%f, range_min:%f, range_max:%f, \
                node_count:%d'%(
            msg.header.seq,
            datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S.%f'),
            msg.header.frame_id,
            msg.angle_min, msg.angle_max, msg.angle_increment,
            msg.time_increment, msg.scan_time,
            msg.range_min, msg.range_max,
            len(msg.ranges)
        ))
        if msg.header.frame_id != self.frame_id:
            return
    
    def start_listen(self):
        self._subscriber = rospy.Subscriber(self.topic, LaserScan,self._on_scan, queue_size=10)

    def stop_listen(self):
        self._subscriber.unregister()
        self._subscriber = None
    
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
        self.arr_coordinte = None
    def cal_distance(self, angle_range=(-90, 90)):
        
        angle_min = max(self.angle_range[0], math.radians(angle_range[0]))
        angle_max = min(self.angle_range[1], math.radians(angle_range[1]))
        if angle_max <= angle_min:
            return None
        idx_start = int((angle_min - self.angle_range[0]) / self.angle_inc)
        idx_end = int((angle_max - self.angle_range[0]) / self.angle_inc) + 1
        angle_min = self.angle_range[0] + idx_start * self.angle_inc
        angle_max = self.angle_range[0] + (idx_end) * self.angle_inc
        arr_angle = self.arr_angle[idx_start:idx_end]
        result = numpy.zeros(len(arr_angle), dtype=self._dtype)
        result['angle'] = arr_angle
        result['distance'] = self.data[idx_start:idx_end]
        result['x'] = result['distance'] * numpy.sin(arr_angle)
        result['y'] = result['distance'] * numpy.cos(arr_angle)
        return result
    def correct_angle(self, target_angle):
        rad = math.radians(target_angle)
        shift = round(rad / self.angle_inc)
        self.data = numpy.roll(self.data, shift=-shift)
        
class LidarListener():
    def __init__(self, logger=None, topic = '/scan', on_frame=None, angle_range=(-180, 180)) -> None:
        
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._logger.setLevel(logging.DEBUG)
        self.topic = topic
        self._subscriber = None
        self._on_frame = on_frame
        self._pi = 3.141593
        self._angle_range = (self._radians(angle_range[0]), self._radians(angle_range[1]))
    def _radians(slef, degree):
        return round(degree * 3.141593 / 180, 6)
    def _degree(self, radians):
        return radians * 180 / 3.141593
    def _on_scan(self, msg):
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

            #shift = int((msg.angle_max - msg.angle_min) / 2 / msg.angle_increment)
            data = numpy.array(msg.ranges)
            #data = numpy.roll(numpy.array(msg.ranges), shift=shift)
            data[numpy.isinf(data)] = numpy.nan
            # self._logger.debug('angle range: %f - %f', angle_min, angle_max)
            # self._logger.debug('idx range: %f - %f', idx_start, idx_end)
            self._on_frame(LidarFrame(msg.header.seq, ts, msg.header.frame_id,
                    angle_min, angle_max, msg.angle_increment, msg.scan_time,
                    msg.time_increment, msg.range_min, msg.range_max, data[idx_start:idx_end]))
        
    def start(self):
        if self._subscriber:
            return False
        self._subscriber = rospy.Subscriber(self.topic, LaserScan,self._on_scan, queue_size=10)
    def stop(self):
        if not self._subscriber:
            return True
        self._subscriber.unregister()
        return True