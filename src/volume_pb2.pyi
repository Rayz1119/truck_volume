from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Iterable as _Iterable, Mapping as _Mapping, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class PCFieldType(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    PC_FIELD_TYPE_UNSPECIFIED: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_INT8: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_UINT8: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_INT16: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_UINT16: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_INT32: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_UINT32: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_INT64: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_UINT64: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_FLOAT: _ClassVar[PCFieldType]
    PC_FIELD_TYPE_DOUBLE: _ClassVar[PCFieldType]
PC_FIELD_TYPE_UNSPECIFIED: PCFieldType
PC_FIELD_TYPE_INT8: PCFieldType
PC_FIELD_TYPE_UINT8: PCFieldType
PC_FIELD_TYPE_INT16: PCFieldType
PC_FIELD_TYPE_UINT16: PCFieldType
PC_FIELD_TYPE_INT32: PCFieldType
PC_FIELD_TYPE_UINT32: PCFieldType
PC_FIELD_TYPE_INT64: PCFieldType
PC_FIELD_TYPE_UINT64: PCFieldType
PC_FIELD_TYPE_FLOAT: PCFieldType
PC_FIELD_TYPE_DOUBLE: PCFieldType

class Emptypb(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class ResetResp(_message.Message):
    __slots__ = ("common",)
    COMMON_FIELD_NUMBER: _ClassVar[int]
    common: CommonResp
    def __init__(self, common: _Optional[_Union[CommonResp, _Mapping]] = ...) -> None: ...

class CommonResp(_message.Message):
    __slots__ = ("req_id", "code", "msg")
    REQ_ID_FIELD_NUMBER: _ClassVar[int]
    CODE_FIELD_NUMBER: _ClassVar[int]
    MSG_FIELD_NUMBER: _ClassVar[int]
    req_id: str
    code: int
    msg: str
    def __init__(self, req_id: _Optional[str] = ..., code: _Optional[int] = ..., msg: _Optional[str] = ...) -> None: ...

class StartReq(_message.Message):
    __slots__ = ("req_id", "plate_number", "direction", "length")
    REQ_ID_FIELD_NUMBER: _ClassVar[int]
    PLATE_NUMBER_FIELD_NUMBER: _ClassVar[int]
    DIRECTION_FIELD_NUMBER: _ClassVar[int]
    LENGTH_FIELD_NUMBER: _ClassVar[int]
    req_id: str
    plate_number: str
    direction: int
    length: int
    def __init__(self, req_id: _Optional[str] = ..., plate_number: _Optional[str] = ..., direction: _Optional[int] = ..., length: _Optional[int] = ...) -> None: ...

class StartResp(_message.Message):
    __slots__ = ("common",)
    COMMON_FIELD_NUMBER: _ClassVar[int]
    common: CommonResp
    def __init__(self, common: _Optional[_Union[CommonResp, _Mapping]] = ...) -> None: ...

class Image(_message.Message):
    __slots__ = ("id", "img")
    ID_FIELD_NUMBER: _ClassVar[int]
    IMG_FIELD_NUMBER: _ClassVar[int]
    id: str
    img: str
    def __init__(self, id: _Optional[str] = ..., img: _Optional[str] = ...) -> None: ...

class VolumeEventReq(_message.Message):
    __slots__ = ("common", "status", "status_msg", "data_path", "volume", "imgs", "direction", "length", "width", "height")
    COMMON_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    STATUS_MSG_FIELD_NUMBER: _ClassVar[int]
    DATA_PATH_FIELD_NUMBER: _ClassVar[int]
    VOLUME_FIELD_NUMBER: _ClassVar[int]
    IMGS_FIELD_NUMBER: _ClassVar[int]
    DIRECTION_FIELD_NUMBER: _ClassVar[int]
    LENGTH_FIELD_NUMBER: _ClassVar[int]
    WIDTH_FIELD_NUMBER: _ClassVar[int]
    HEIGHT_FIELD_NUMBER: _ClassVar[int]
    common: CommonResp
    status: int
    status_msg: str
    data_path: str
    volume: str
    imgs: _containers.RepeatedCompositeFieldContainer[Image]
    direction: int
    length: int
    width: int
    height: int
    def __init__(self, common: _Optional[_Union[CommonResp, _Mapping]] = ..., status: _Optional[int] = ..., status_msg: _Optional[str] = ..., data_path: _Optional[str] = ..., volume: _Optional[str] = ..., imgs: _Optional[_Iterable[_Union[Image, _Mapping]]] = ..., direction: _Optional[int] = ..., length: _Optional[int] = ..., width: _Optional[int] = ..., height: _Optional[int] = ...) -> None: ...

class VolumeEventResp(_message.Message):
    __slots__ = ("req_id",)
    REQ_ID_FIELD_NUMBER: _ClassVar[int]
    req_id: str
    def __init__(self, req_id: _Optional[str] = ...) -> None: ...

class StatusReq(_message.Message):
    __slots__ = ("req_id", "plate_number")
    REQ_ID_FIELD_NUMBER: _ClassVar[int]
    PLATE_NUMBER_FIELD_NUMBER: _ClassVar[int]
    req_id: str
    plate_number: str
    def __init__(self, req_id: _Optional[str] = ..., plate_number: _Optional[str] = ...) -> None: ...

class StatusResp(_message.Message):
    __slots__ = ("common", "status_code", "status_msg")
    COMMON_FIELD_NUMBER: _ClassVar[int]
    STATUS_CODE_FIELD_NUMBER: _ClassVar[int]
    STATUS_MSG_FIELD_NUMBER: _ClassVar[int]
    common: CommonResp
    status_code: int
    status_msg: str
    def __init__(self, common: _Optional[_Union[CommonResp, _Mapping]] = ..., status_code: _Optional[int] = ..., status_msg: _Optional[str] = ...) -> None: ...

class PCField(_message.Message):
    __slots__ = ("name", "type", "big_endian")
    NAME_FIELD_NUMBER: _ClassVar[int]
    TYPE_FIELD_NUMBER: _ClassVar[int]
    BIG_ENDIAN_FIELD_NUMBER: _ClassVar[int]
    name: str
    type: PCFieldType
    big_endian: bool
    def __init__(self, name: _Optional[str] = ..., type: _Optional[_Union[PCFieldType, str]] = ..., big_endian: bool = ...) -> None: ...

class PCFrame(_message.Message):
    __slots__ = ("fields", "content", "req_id", "timestamp", "name", "ref_v", "flag_box")
    FIELDS_FIELD_NUMBER: _ClassVar[int]
    CONTENT_FIELD_NUMBER: _ClassVar[int]
    REQ_ID_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    REF_V_FIELD_NUMBER: _ClassVar[int]
    FLAG_BOX_FIELD_NUMBER: _ClassVar[int]
    fields: _containers.RepeatedCompositeFieldContainer[PCField]
    content: bytes
    req_id: str
    timestamp: int
    name: str
    ref_v: int
    flag_box: bool
    def __init__(self, fields: _Optional[_Iterable[_Union[PCField, _Mapping]]] = ..., content: _Optional[bytes] = ..., req_id: _Optional[str] = ..., timestamp: _Optional[int] = ..., name: _Optional[str] = ..., ref_v: _Optional[int] = ..., flag_box: bool = ...) -> None: ...

class PcEventReq(_message.Message):
    __slots__ = ("interval",)
    INTERVAL_FIELD_NUMBER: _ClassVar[int]
    interval: int
    def __init__(self, interval: _Optional[int] = ...) -> None: ...
