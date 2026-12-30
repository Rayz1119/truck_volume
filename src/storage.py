import logging
import os
import sqlite3
import shutil
import time
import tarfile
import threading

from configparser import ConfigParser
from datetime import datetime
from copy import deepcopy
from io import BytesIO

class Point():
    def __init__(self, x, y, z) -> None:
        self.x = x
        self.y = y
        self.z = z

class SessionRecord():
    STATUS_WAITING = 0
    STATUS_COLLECTING = 1
    STATUS_COLLECT_FINISH = 2
    STATUS_ANALYSING = 3
    STATUS_ANALYSE_FINISH = 4
    
    DIRECT_IN = 0
    DIRECT_OUT = 1
    def __init__(self, name, starttime=None, finishtime=None, width=0, 
                height=0, length=0, volume=0, path='', plate='', inout=0, 
                status=0, time_enter=None, time_leave=None):
        self.name = name
        self.starttime = starttime if starttime else datetime.now()
        self.time_enter = time_enter
        self.time_leave = time_leave
        self.finishtime = finishtime
        self.width = width
        self.height = height
        self.volume = volume
        self.length = length
        self.plate = plate
        self.inout = inout
        self.status = status
        self.data_path = os.path.join(path, name)
        self.data_size = 0
        self._status_str_idx = {
            '%d'%self.STATUS_COLLECTING:'collecting',
            '%d'%self.STATUS_COLLECT_FINISH:'collect finish',
            '%d'%self.STATUS_ANALYSING:'analysing',
            '%d'%self.STATUS_ANALYSE_FINISH:'analyse finish',
        }
        self.data_check()
    def data_check(self):
        if not os.path.exists(self.data_path):
            return False
        self.data_size = 0
        for root, dirs, files in os.walk(self.data_path):
            for filename in files:
                self.data_size += os.path.getsize(os.path.join(root, filename))
        return True
    def data_export(self, target_path):
        if not os.path.exists(self.data_path):
            return False
        if not self.data_size:
            return False
        if not os.path.exists(target_path):
            return False
        path = target_path
        if not os.path.exists(path):
            os.makedirs(path, exist_ok=True)
        shutil.copytree(self.data_path, path, dirs_exist_ok=True)
        return True
    def data_remove(self):
        if not os.path.exists(self.data_path):
            return False
        shutil.rmtree(self.data_path, ignore_errors=True)
        return True
    def info(self):
        return {
            'name':self.name,
            'starttime':self.starttime.strftime('%Y-%m-%d %H:%M:%S'),
            'finishtime':self.finishtime.strftime('%Y-%m-%d %H:%M:%S') if self.finishtime else None,
            'width':self.width,
            'height':self.height,
            'volume':self.volume,
            'datasize':self.data_size,
            'inout':self.inout,
            'status':self.status,
            }
    def status_str(self):
        return self._status_str_idx.get('%d'%self.status, 
                'unknown(%d)'%self.status)
    def is_finish(self):
        return self.finishtime is not None

class TruckRecord():
    def __init__(self, plate, width=0, height=0, length=0, updatetime=None):
        self.plate = plate
        self.width = width
        self.height = height
        self.length = length
        self.updatetime = updatetime

class MainStorage():
    def __init__(self, data_path=''):
        self._data_path = data_path
        self._conn = None
        self._lock = threading.RLock()
        self._init()
    def __del__(self):
        self._deinit()
    def _init_session_table(self):
        sql = 'create table if not exists session (\
name text primary key, starttime timestamp, finishtime timestamp, \
time_enter timestamp, \
time_leave timestamp, \
datapath text default \'\', \
plate text default \'\', \
inout integer default 0, status integer default 0, \
width integer default 0, height integer default 0, length integer default 0,\
volume integer default 0)'
        with self._lock:
            self._conn.execute(sql)
            self._conn.commit()
    def _init_truck_table(self):
        sql = 'create table if not exists truck_table (\
plate text primary key, width integer default 0, \
height integer default 0, length integer default 0,\
updatetime timestamp\
)'
        with self._lock:
            self._conn.execute(sql)
            self._conn.commit()
    def _insert_session(self, name, path, starttime=None, finishtime=None, plate='', inout=0, status=0):
        if not starttime:
            starttime = datetime.now()
        with self._lock:
            self._conn.execute('insert or replace into session (name, starttime, finishtime, datapath, plate, inout, status) values (?,?,?,?,?,?,?)', 
                    (name, starttime, finishtime, path, plate, inout, status))
            self._conn.commit()
    def _update_session_status(self, name, status):
        sql = 'update session set (status) = \
(?) where name = ?'
        with self._lock:
            self._conn.execute(sql, (status, name))
            self._conn.commit()
        return True
    def _update_session(self, name, width, height, length, volume, status, time_enter=None, time_leave=None, finishtime=None):
        if not name:
            return False
        sql = 'update session set (width, height, length, volume, status, time_enter, time_leave, finishtime) = \
(?,?,?,?,?,?,?,?) where name = ?'
        with self._lock:
            self._conn.execute(sql, 
                    (width, height, length, volume, status, time_enter, time_leave, finishtime, name))
            self._conn.commit()
        return True
    def _delete_session(self, name):
        if not name:
            return False
        with self._lock:
            self._conn.execute('delete from session where name = ?', (name,))
            self._conn.commit()
    def _update_truck(self, plate, width=0, height=0, length=0, updatetime=None):
        if not plate:
            return False
        if not updatetime:
            updatetime = datetime.now()
        sql = 'insert or replace into truck_table (plate, width, height, length, updatetime) values (?,?,?,?,?)'
        with self._lock:
            self._conn.execute(sql, 
                    (plate, width, height, length, updatetime))
            self._conn.commit()
        return True
    def _init(self):
        dbname = os.path.join(self._data_path, 'main.db')
        if not os.path.exists(self._data_path):
            os.makedirs(self._data_path, exist_ok = True)
        self._conn = sqlite3.connect(dbname, detect_types=sqlite3.PARSE_DECLTYPES|sqlite3.PARSE_COLNAMES,
                check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_session_table()
        self._init_truck_table()
    def _deinit(self):
        if self._conn:
            self._conn.close()
        self._conn = None
    def session_start(self, datapath, name=None, plate='', inout=0):
        ts = time.time()
        if not name:
            name = datetime.fromtimestamp(ts).strftime('%Y%m%d%H%M%S%f')
        sess = SessionRecord(name, starttime=datetime.fromtimestamp(ts), 
                path=datapath, plate=plate)
        self._insert_session(name=name, path=datapath, 
                starttime=sess.starttime, finishtime=None, plate=plate, inout=inout)
        return sess
    def update_session_record(self, record:SessionRecord):
        return self._update_session(record.name, width=record.width, 
                height=record.height, length=record.length, 
                volume=record.volume, finishtime=record.finishtime, 
                status=record.status, time_enter=record.time_enter, 
                time_leave=record.time_leave)
    def session_finish(self, name, width, height, length, volume, finishtime=None):
        if not finishtime:
            finishtime = datetime.now()
        record = self.session_get(name)
        if not record:
            return False
        record.width = width
        record.height = height
        record.length = length
        record.volume = volume
        record.finishtime = finishtime
        return self.update_session_record(record=record)
    def session_update_enter_time(self, name, time_enter=None):
        record = self.session_get(name)
        if not record:
            return False
        record.time_enter = time_enter if time_enter else datetime.now()
        return self.update_session_record(record=record)
    def session_update_leave_time(self, name, time_leave=None):
        record = self.session_get(name)
        if not record:
            return False
        record.time_leave = time_leave if time_leave else datetime.now()
        return self.update_session_record(record=record)
    def session_status_update(self, name, status):
        record = self.session_get(name)
        if not record:
            return False
        if record.status != status:
            record.status = status
            self.update_session_record(record=record)
        return True
    def session_delete(self, name):
        self._delete_session(name)
    def session_get(self, name):
        with self._lock:
            cur = self._conn.execute('select * from session where name = ?', (name,))
            row = cur.fetchone()
            if not row:
                return None
        return SessionRecord(row['name'], starttime=row['starttime'], 
                    finishtime=row['finishtime'], width=row['width'],
                    height=row['height'], volume=row['volume'], length=row['length'], 
                    path=row['datapath'], plate=row['plate'], inout=row['inout'], 
                    status=row['status'], time_enter=row['time_enter'],
                    time_leave=row['time_leave'])
    def session_list(self):
        with self._lock:
            cur = self._conn.execute('select * from session order by starttime desc')
            records = []
            for row in cur:
                records.append(SessionRecord(row['name'], starttime=row['starttime'], 
                        finishtime=row['finishtime'], width=row['width'],
                        height=row['height'], volume=row['volume'], length=row['length'], 
                        path=row['datapath'], plate=row['plate'], inout=row['inout'], 
                        status=row['status']))
        return records
    def truck_get(self, plate):
        with self._lock:
            cur = self._conn.execute('select * from truck_table where plate = ?', (plate,))
            row = cur.fetchone()
            if not row:
                return None
        return TruckRecord(row['plate'], width=row['width']/1000,
                    height=row['height']/1000, length=row['length']/1000,
                    updatetime=row['updatetime'])
    def update_truck(self, plate, width=0, height=0, length=0):
        w = int(round(width, 3) * 1000)
        h = int(round(height, 3) * 1000)
        l = int(round(length, 3) * 1000)
        self._update_truck(plate, width=w, height=h, length=l, updatetime=datetime.now())
        return True
    def close(self):
        self._deinit()


class Config():
    def __init__(self, configfile):
        self._logger = logging.getLogger(self.__class__.__name__)
        self._configfile = configfile
        self._config = ConfigParser()
        self._config_cache = {}
        self._flag_update = False
        self._config_init()
    def _config_init(self):
        self._config_cache = {
            'common':{
                'loglevel':'debug',
            },
            'init':{
                'angle_h':0.0,
                'angle_v':0.0,
                'rotate_x':0.0,
                'rotate_y':0.0,
                'rotate_z':0.0,
                'ref_distance':0.0,
                'road_width':(-3.0, 3.0),
                'min_length':2.0,
                'th_enter':0.5,
                'th_leave':0.5,
                'reverse_in':False,
                'auto_detect':False,
            },
            'detect':{
                'angle_range_h':(-45, 45),
                'angle_range_v':(-60, 60),
                'threshold':1.0,
                'timeout':60,
                'static_mode':False,
            },
            'volume':{
                'enabled':True,
                'resolution':0.08,
                'wall_margin':0.10,
                'height_range':(0.7, 3.0),
                'rim_band':0.12,
                'rim_slice':0.20,
                'rim_inlier_tol':0.045,
                'rim_max_slope':0.10,
                'rim_min_samples':12,
                'plate_end':'front',
                'plate_min_rise':0.10,
                'plate_min_height':0.15,
                'plate_min_points':25,
                'plate_zone':1.10,
                'plate_max_depth':1.00,
                'plate_min_width_frac':0.50,
                'plate_leaning_max':0.80,
                'max_height_above_rim':1.50,
                'despike_dist':0.20,
                'max_gap_fill':0.90,
                'max_depth':2.20,
                'max_unobserved_ratio':0.35,
                'default_width':2.30,
                'default_box_height':1.40,
                'floor_height':0.0,
                'rim_height':0.0,
                'box_height':0.0,
                'roi_x':(0.0, 0.0),
                'roi_y':(0.0, 0.0),
                'output_mode':'deficit',
                'refine_yaw':True,
                'clean_ui':True,
            },
            'camera':{
                'enable':False,
                'address':'',
                'port':554,
                'username':'',
                'password':'',
            },
            'volume_service':{
                'address':'localhost',
                'port':20000,
            }
        }
        flag_update = False
        path, filename = os.path.split(self._configfile)
        if not os.path.exists(path):
            os.makedirs(path,exist_ok=True)
        else:
            self._config.read(self._configfile)
        for section in self._config_cache:
            if not self._config.has_section(section):
                self._config[section] = self._config_cache[section]
                flag_update = True
                continue
            if not self._config_cache[section]:
                for option, val in self._config.items(section):
                    self._config_cache[section][option] = val
                continue
            for option in self._config_cache[section]:
                if not self._config.has_option(section, option):
                    self._config.set(section, option, str(self._config_cache[section][option]))
                    flag_update = True
                    continue
                t = type(self._config_cache[section][option])
                val = self._config.get(section, option, fallback=None)
                if type(val) != t:
                    if t == bool:
                        val = val.lower() == 'true'
                    elif t == list:
                        val = self._convert_list(self._config_cache[section][option], val)
                        if not val:
                            self._config.set(section, option, str(self._config_cache[section][option]))
                            flag_update = True
                            continue
                    elif t == tuple:
                        val = self._convert_tuple(self._config_cache[section][option], val)
                        if not val:
                            self._config.set(section, option, str(self._config_cache[section][option]))
                            flag_update = True
                            continue
                    else:
                        try:
                            val = t(val)
                        except Exception:
                            self._config.set(section, option, str(self._config_cache[section][option]))
                            flag_update = True
                            continue
                self._config_cache[section][option] = val
        if flag_update:
            self._config_save()
    def _convert_list(self, ref, val):
        arr_new = val.strip('[]').split(',')
        for idx, item in enumerate(arr_new):
            t = type(ref[idx])
            if type(item) != t:
                try:
                    arr_new[idx] = t(item)
                except Exception:
                    return None
        return arr_new 
    def _convert_tuple(self, ref, val):
        arr_new = val.strip('()').split(',')
        
        for idx, item in enumerate(arr_new):
            t = type(ref[idx])
            if type(item) != t:
                try:
                    arr_new[idx] = t(item)
                except Exception:
                    return None
        return tuple(arr_new)
    def _config_save(self):
        fp = open(self._configfile, 'w')
        self._config.write(fp)
        fp.close()
        self._flag_update = False
    
    def set(self, section, option, value, create_if_not_exist=False):
        option = option.lower()
        if section not in self._config_cache:
            return False
        if option not in self._config_cache[section]:
            if not create_if_not_exist:
                return False
            self._config_cache[section][option] = None
        
        if self._config_cache[section][option] is not None:
            t = type(self._config_cache[section][option])
            if type(value) != t:
                try:
                    value = t(value)
                except Exception as err:
                    self._logger.error(err)
                    return False
        
        if not self._config.has_section(section):
            self._config[section] = {}
            self._config.set(section, option, str(value))
            self._flag_update = True
        else:
            old_val = self.get(section, option)
            if old_val != value:
                self._config.set(section, option, str(value))
                self._flag_update = True
        self._config_cache[section][option] = value
        return True
    def get(self, section, option):
        option = option.lower()
        if section not in self._config_cache:
            return None
        if option not in self._config_cache[section]:
            return None
        return self._config_cache[section][option]
    def to_dict(self):
        return deepcopy(self._config_cache)
    def sync(self):
        if self._flag_update:
            self._config_save()
    def __del__(self):
        self.sync()

class TarFileStorage():
    def __init__(self, name, path, rotate_size=0, logger=None):
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._name = name
        self._path = path
        self._cache = None
        self._tfp = None
        self._closed = False
        self._rotate_size = rotate_size
        self._idx = 1
        self._file_cnt = 0
        self._storage_init()
    def _storage_init(self):
        self._cache = BytesIO()
        self._tfp = tarfile.TarFile(fileobj=self._cache, mode='w')
    def _rotate(self):
        self._flush()
        self._storage_init()
        self._idx += 1
    def _flush(self):
        self._tfp.close()
        if self._file_cnt > 0:
            if self._rotate_size > 0:
                filename = "%s-%d.tar"%(self._name, self._idx)
            else:
                filename = "%s.tar"%(self._name)
            ts = time.time()
            with open(os.path.join(self._path, filename), 'wb') as fp:
                fp.write(self._cache.getvalue())
            self._logger.debug('write %s, size:%f, time cost:%f'%(filename, 
                len(self._cache.getbuffer())/1048675, time.time() - ts))
        self._cache = None
        self._tfp = None
    def add_file(self, name, content):
        if self._closed:
            return False
        if not self._tfp:
            self._storage_init()
        if type(content) == str:
            buffer = BytesIO(content.encode('utf-8'))
        elif type(content) == bytes:
            buffer = BytesIO(content)
        elif type(content) == BytesIO:
            buffer = content
        else:
            raise Exception('invalid content type')
        info = tarfile.TarInfo(name.replace('\\', '/'))
        info.mtime = time.time()
        info.size = len(buffer.getbuffer())
        #self._logger.debug('add file: %s, size:%d', name, info.size)
        self._tfp.addfile(info, fileobj=buffer)
        self._file_cnt += 1
        if self._rotate_size > 0 and self._cache.tell() >= self._rotate_size:
            self._rotate()
        return True
    def cache_size(self):
        return self._cache.tell()
    def close(self):
        self._flush()
        self._closed = True