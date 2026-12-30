import os
import sys

from ctypes import *

if sys.platform == 'linux2' or sys.platform == 'linux':
    try:
        libpath = os.path.join(os.path.dirname(__file__), 'lib/unix/libvztcpsdk_dynamic.so')
        dll = CDLL(libpath)
    except OSError:
        print("Cannot find libvztcpsdk_dynamic.so.")
else:
    print('platform unsupported')
    dll = None

class TH_Rect(Structure):
    _fields_ = [
        ('left', c_int),
        ('top', c_int),
        ('right', c_int),
        ('bottom', c_int),
    ]
    def __str__(self):
        return "%s\n%s" % (self.__class__.__name__, 
                "\n".join("%s:\t%s" % (n, getattr(self, n[0])) for n in self._fields_))

class VZ_Timeval(Structure):
    _fields_ = [
        ('tv_sec', c_uint),
        ('tv_usec', c_uint),
    ]
    def __str__(self):
        return "%s\n%s" % (self.__class__.__name__, 
                "\n".join("%s:\t%s" % (n, getattr(self, n[0])) for n in self._fields_))

class VzBDTime(Structure):
    _fields_ = [
        ('bdt_sec', c_ubyte),   #秒，取值范围[0,59]
        ('bdt_min', c_ubyte),   #分，取值范围[0,59]
        ('bdt_hour', c_ubyte),  #时，取值范围[0,23]
        ('bdt_mday', c_ubyte),  #一个月中的日期，取值范围[1,31]
        ('bdt_mon', c_ubyte),   #月份，取值范围[1,12]
        ('res1', c_ubyte*3),    #预留
        ('bdt_year', c_uint),   #年份
        ('res2', c_ubyte*4),    #预留
    ]
    def __str__(self):
        return "%s\n%s" % (self.__class__.__name__, 
                "\n".join("%s:\t%s" % (n, getattr(self, n[0])) for n in self._fields_))

def string_encoding(string):
    """
    :breif      Python3.X: String encoded as bytes
    :param      string
    :return:
    """
    if sys.version_info.major == 3:
        string = string.encode()
    return string


def string_decoding(string):
    """
    :brief      Python3.X: bytes decoded as string
    :param      string
    :return:
    """
    if sys.platform == 'linux2' or sys.platform == 'linux':
        try:
            string = string.decode()
        except UnicodeDecodeError:
            string = string.decode("gbk")
    else:
        try:
            string = string.decode("gbk")
        except UnicodeDecodeError:
            string = string.decode()
    return string

class TH_PlateResult(Structure):
    _fields_ = [
        ('license', c_char * 16),   #车牌号码
        ('color', c_char * 8),      #车牌颜色
        ('nColor', c_int),          #车牌颜色序号，详见车牌颜色定义LC_X
        ('nType', c_int),           #车牌类型，详见车牌类型定义LT_X
        ('nConfidence', c_int),     #车牌可信度
        ('nBright', c_int),         #亮度评价
        ('nDirection', c_int),      #运动方向，详见运动方向定义 DIRECTION_X
        ('rcLocation', TH_Rect),    #车牌位置
        ('nTime', c_int),           #识别所用时间
        ('tvPTS', VZ_Timeval),      #识别时间点
        ('uBitsTrigType', c_uint),  #强制触发结果的类型,见TH_TRIGGER_TYPE_BIT
        ('nCarBright', c_uint8),    #车的亮度
        ('nCarColor', c_uint8),     #车的颜色，详见车辆颜色定义LCOLOUR_X
        ('reserved0', c_char * 2),  #为了对齐
        ('uId', c_uint),            #记录的编号
        ('struBDTime', VzBDTime),   #分解时间
        ('reserved', c_char * 68),  #保留

    ]
    def __str__(self):
        return "%s\n%s" % (self.__class__.__name__, 
                "\n".join("%s:\t%s" % (n, getattr(self, n[0])) for n in self._fields_))
    
class VZ_TM(Structure):
    _fields_ = [
        ('nYear', c_short), #年
        ('nMonth', c_short),#月
        ('nMDay', c_short), #日
        ('nHour', c_short), #时
        ('nMin', c_short),  #分
        ('nSec', c_short),  #秒
    ]
    def __str__(self):
        return "%s\n%s" % (self.__class__.__name__, 
                "\n".join("%s:\t%s" % (n, getattr(self, n[0])) for n in self._fields_))

class VZ_LPR_WLIST_VEHICLE(Structure):
    _fields_ = [
        ('uVehicleID', c_uint),     #车辆在数据库的ID
        ('strPlateID', c_char * 32),#车牌字符串
        ('uCustomerID', c_uint), #客户在数据库的ID，与VZ_LPR_WLIST_CUSTOMER::uCustomerID对应
        ('bEnable', c_uint), #该记录有效标记
        ('bEnableTMEnable', c_uint),  #是否开启生效时间
        ('bEnableTMOverdule', c_uint),  #是否开启过期时间
        ('struTMEnable', VZ_TM),  #该记录生效时间
        ('struTMOverdule', VZ_TM),  #该记录过期时间
        ('bUsingTimeSeg', c_uint),  #是否使用周期时间段
        ('bAlarm', c_uint),  #是否触发报警（黑名单记录）
        ('iColor', c_int),  #车辆颜色
        ('iPlateType', c_int),  #车牌类型
        ('strCode', c_char * 32),#车辆编码
        ('strComment', c_char * 64),#备注信息

    ]
    def __str__(self):
        return "%s\n%s" % (self.__class__.__name__, 
                "\n".join("%s:\t%s" % (n, getattr(self, n[0])) for n in self._fields_))

if hasattr(dll, 'VzLPRTcp_Setup'):
    def vzlprtcp_setup():
        """
        @brief      全局初始化接口
        @return     None
        @note       在程序启动时调用一次，初始化SDK的资源, 不能重复调用。
        """
        return dll.VzLPRTcp_Setup()

if hasattr(dll, 'VzLPRTcp_Cleanup'):
    def vzlprtcp_cleanup():
        """
        @brief      全局释放
        @return     None
        @note       在程序结束时调用一次，释放SDK的资源，不能重复调用。
        """
        return dll.VzLPRTcp_Cleanup()

if hasattr(dll, 'VzLPRTcp_IsConnected'):
    def vzlprtcp_is_connected(handle):
        """
        @brief      获取连接状态
        @param handle 由VzLPRTcp_Open函数获得的句柄
        @return     bool
        """
        handle_c = c_int()
        handle_c.value = handle
        status_c = c_byte(0)
        ret = dll.VzLPRTcp_IsConnected(handle_c, byref(status_c))
        if 0 != ret:
            raise Exception('VzLPRTcp_IsConnected return err(%d)', ret)
        return status_c.value == 1

VZLPRC_TCP_COMMON_NOTIFY_CALLBACK = CFUNCTYPE(None, c_int, c_void_p, c_int, c_char_p)
if hasattr(dll, 'VzLPRTcp_SetCommonNotifyCallBack'):
    def vzlprtcp_set_common_notify_callback(callback):
        """
        @brief      设置设备连接反馈结果相关的回调函数
        @param callback 设备连接结果和状态，通过该回调函数返回(@VZLPRC_TCP_COMMON_NOTIFY_CALLBACK)
        @return     bool
        """

        ret = dll.VzLPRTcp_SetCommonNotifyCallBack(callback, None)
        return 0 == ret
VZLPRC_FIND_DEVICE_CALLBACK = CFUNCTYPE(None, c_char_p, c_char_p, c_ushort, c_ushort, 
        c_uint, c_uint, c_char_p, c_char_p, c_void_p)
if hasattr(dll, 'VzLPRTcp_StartFindDevice'):
    def vzlprtcp_start_find_device(func):
        """
        @brief      启动设备发现
        @param func 回调函数(@VZLPRC_FIND_DEVICE_CALLBACK)
        @return     int 0表示成功，-1表示失败
        """
        return dll.VzLPRTcp_StartFindDevice(func, None)
if hasattr(dll, 'VZLPRTcp_StopFindDevice'):
    def vzlprtcp_stop_find_device():
        """
        @brief      停止设备发现
        @return     None
        """
        dll.VZLPRTcp_StopFindDevice()
if hasattr(dll, 'VzLPRTcp_Open'):
    def vzlprtcp_open(address, port, username, password):
        """
        @brief      打开一个设备
        @param address 设备的IP地址
        @param port 设备端口
        @param username 用户名
        @param password 密码
        @return     int 返回设备的操作句柄，当打开失败时，返回0
        """
        address_c = create_string_buffer(string_encoding(address))
        port_c = c_ushort(port)
        username_c = create_string_buffer(string_encoding(username))
        pass_c = create_string_buffer(string_encoding(password))
        return dll.VzLPRTcp_Open(address_c, port_c, username_c, pass_c)
if hasattr(dll, 'VzLPRTcp_Close'):
    def vzlprtcp_close(handle):
        """
        @brief      通过操作句柄关闭指定设备
        @param handle 由VzLPRTcp_Open函数获得的句柄
        @return     int 0表示成功，-1表示失败
        """
        handle_c = c_int(handle)
        return dll.VzLPRTcp_Close(handle_c)

if hasattr(dll, 'VzLPRTcp_CloseByIP'):
    def vzlprtcp_close_by_ip(address):
        """
        @brief      通过设备IP地址关闭指定设备
        @param address 设备的IP地址
        @return     int 0表示成功，-1表示失败
        """
        address_c = create_string_buffer(string_encoding(address))
        return dll.VzLPRTcp_CloseByIP(address_c)

if hasattr(dll, 'VzLPRTcp_GetDeviceSN'):
    def vzlprtcp_get_device_sn(handle):
        """
        @brief      获取指定设备设备序列号
        @param handle 由VzLPRTcp_Open函数获得的句柄
        @return     string|None 设备序列号
        """
        handle_c = c_int(handle)
        buf = create_string_buffer(b'\x00', size=512)

        res = dll.VzLPRTcp_GetDeviceSN(handle_c, buf)
        if 0 == res:
            return string_decoding(string_at(buf))
        else:
            return None

if hasattr(dll, 'VzLPRTcp_GetIP'):
    dll.VzLPRTcp_GetIP.restype = c_char_p
    def vzlprtcp_get_ip(handle):
        """
        @brief      获取指定设备的IP地址
        @param handle 由VzLPRTcp_Open函数获得的句柄
        @return     string|None 设备ip地址
        """
        handle_c = c_int(handle)
        res = dll.VzLPRTcp_GetIP(handle_c)
        if not res:
            return None
        return string_decoding(res.value)

if hasattr(dll, 'VzLPRTcp_GetLastError'):
    def vzlprtcp_get_last_error():
        """
        @brief      获取上一次操作异常错误码
        @return     int 0表示无Error，其他表示Error的类型
        """
        return dll.VzLPRTcp_GetLastError()

VZLPRC_TCP_PLATE_INFO_CALLBACK = CFUNCTYPE(c_int, c_int, c_void_p, 
        POINTER(TH_PlateResult), c_uint, c_int, c_void_p, c_int, 
        c_void_p, c_int)
if hasattr(dll, 'VzLPRTcp_SetPlateInfoCallBack'):
    def vzlprtcp_set_plate_info_callback(handle, callback, enable_image=False):
        """
        @brief      设置识别结果的回调函数
        @param handle   由VzLPRTcp_Open函数获得的句柄
        @param callback 识别结果回调函数，如果为NULL，则表示关闭该回调函数的功能
        @param enable_image 指定识别结果的回调是否需要包含截图信息
        @return     int 0表示成功，-1表示失败
        """
        handle_c = c_int(handle)
        enable_image_c = c_int(0)
        if enable_image:
            enable_image_c.value = 1
        return dll.VzLPRTcp_SetPlateInfoCallBack(handle_c, callback, None, 
                enable_image_c)

if hasattr(dll, 'VzLPRTcp_LoadRecordById'):
    def vzlprtcp_set_load_record_by_id(handle, id):
        """
        @brief      根据ID获取车牌记录
        @param handle   由VzLPRTcp_Open函数获得的句柄
        @param id       车牌记录的ID
        @return     TH_PlateResult|None
        """
        handle_c = c_int(handle)
        id_c = c_int(id)
        result = TH_PlateResult()
        ret = dll.VzLPRTcp_LoadRecordById(handle_c, id_c, byref(result))
        if 0 == ret:
            return result
        else:
            return None

if hasattr(dll, 'VzLPRTcp_LoadImageById'):
    def vzlprtcp_set_load_image_by_id(handle, id, imagesize):
        """
        @brief      根据ID获取车牌图片
        @param handle   由VzLPRTcp_Open函数获得的句柄
        @param id       车牌记录的ID
        @param imagesize       图片大小
        @return     bytes|None 图片内容
        """
        handle_c = c_int(handle)
        id_c = c_int(id)
        result = TH_PlateResult()
        buf = create_string_buffer(size=imagesize)
        size_c = c_size_t(imagesize)
        ret = dll.VzLPRTcp_LoadImageById(handle_c, id_c, byref(buf), byref(size_c))
        if 0 == ret and size_c.value > 0:
            return string_at(buf, size_c.value)
        return None

if hasattr(dll, 'VzLPRTcp_ForceTrigger'):
    def vzlprtcp_force_trigger(handle):
        """
        @brief      发送软件触发信号，强制处理当前时刻的数据并输出结果
        @param handle 由VzLPRTcp_Open函数获得的句柄
        @return     int 0表示成功，-1表示失败
        @note   车牌识别结果通过回调函数的方式返回，如果当前视频画面中无车牌，输出为“_无_”的车牌结果。
        """
        handle_c = c_int(handle)
        return dll.VzLPRTcp_ForceTrigger(handle_c)