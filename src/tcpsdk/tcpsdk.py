import logging
import queue
import time

from tcpsdk import wrapper

_device_manager = None

def get_device_manager():
    global _device_manager
    if not _device_manager:
        _device_manager = DeviceManager()
    return _device_manager
class DeviceManager():
    def __init__(self) -> None:
        wrapper.vzlprtcp_setup()
        self._dev_cache = []
        self._dev_find_starttime = None
        self._c_dev_find_cb = wrapper.VZLPRC_FIND_DEVICE_CALLBACK(self._on_dev_find)
    def _on_dev_find(self, name, addr, port, port2, sl, sh, netmask, gateway, user_data):
        self._dev_cache.append({
            'name':name, 
            'address':addr,
            'port':port,
            'sn':'%08x-%08x'%(sh, sl),
            'netmask':netmask,
            'gateway':gateway,
        })

    def connect(self, addr, port, username, password):
        cam = Camera(address=addr, port=port, username=username, 
                password=password)
        if not cam.open():
            return None
        return cam
    def find_device(self, timeout=10):
        self._dev_find_starttime = time.time()
        self._dev_cache = []
        wrapper.vzlprtcp_start_find_device(self._c_dev_find_cb)
        time.sleep(timeout)
        wrapper.vzlprtcp_stop_find_device()
        return self._dev_cache

class PlateResult():
    def __init__(self, result:wrapper.TH_PlateResult) -> None:
        self._result = result
        self.id = self._result.uId
        self.plate_code = self._result.license.decode('gbk')
        self.ts = self._result.tvPTS.tv_sec + self._result.tvPTS.tv_usec / 1000000
        self.color = self._result.nColor
        self.confidence = self._result.nConfidence
        self.plate_type = self._result.nType
        self.car_color = self._result.nCarColor
class PlateRecord():
    def __init__(self, plate_list, img = None, img_clip = None) -> None:
        self._plates = plate_list
        self._img = img
        self._img_clip = img_clip
    def get_plates(self):
        return self._plates

class Camera():
    def __init__(self, address, port, username, password) -> None:
        self._address = address
        self._port = port
        self._username = username
        self._password = password
        self._handle = None
        self._c_plat_info_callback = wrapper.VZLPRC_TCP_PLATE_INFO_CALLBACK(self._on_plate_info)
        self._logger = logging.getLogger(self.__class__.__name__)
        self._plate_queue = queue.Queue()
    def _on_plate_info(self, handle, userdata, result, result_len, 
            result_type, img_full, img_full_size, img_clip, img_clip_size):
        if handle != self._handle:
            return 0
        if result_len <= 0:
            return 0
        ResultArrayType = wrapper.TH_PlateResult * result_len
        result_arr = ResultArrayType()
        wrapper.memmove(wrapper.byref(result_arr), result, result_len * wrapper.sizeof(wrapper.TH_PlateResult))
        plates = []
        for res in result_arr:
            plates.append(PlateResult(res))
        img_content = img_clip_content = None
        if img_full:
            img_content = wrapper.string_at(img_full, img_full_size)
        if img_clip:
            img_clip_content = wrapper.string_at(img_clip, img_clip_size)
        self._plate_queue.put(PlateRecord(plates, img_content, img_clip_content))
        return 0
        
    def open(self):
        self._handle = wrapper.vzlprtcp_open(self._address, self._port, 
                self._username, self._password)
        if not self._handle:
            return False
        ret = wrapper.vzlprtcp_set_plate_info_callback(self._handle, 
                callback=self._c_plat_info_callback)
        if ret != 0:
            self._logger.error('fail to register plate info callback')
            self.close()
            return False
        return True
    def close(self):
        if not self._handle:
            return True
        ret = wrapper.vzlprtcp_close(self._handle)
        if 0 == ret:
            self._handle = None
            return True
        return False
    def get_plate_count(self):
        return self._plate_queue.qsize()
    def get_reocrd(self):
        if self._plate_queue.qsize <= 0:
            return None
        return self._plate_queue.get()
    def is_connected(self):
        return wrapper.vzlprtcp_is_connected(self._handle)
    def force_trigger(self):
        ret = wrapper.vzlprtcp_force_trigger(self._handle)
        if 0 == ret:
            return True
        return False
    
        