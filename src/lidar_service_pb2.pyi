from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Iterable as _Iterable, Mapping as _Mapping, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Errcode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    ERRCODE_OK: _ClassVar[Errcode]
    ERRCODE_NOT_EXIST: _ClassVar[Errcode]
    ERRCODE_REPEATED_REQ: _ClassVar[Errcode]
    ERRCODE_PARAM_ERR: _ClassVar[Errcode]
ERRCODE_OK: Errcode
ERRCODE_NOT_EXIST: Errcode
ERRCODE_REPEATED_REQ: Errcode
ERRCODE_PARAM_ERR: Errcode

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
    __slots__ = ("req_id",)
    REQ_ID_FIELD_NUMBER: _ClassVar[int]
    req_id: str
    def __init__(self, req_id: _Optional[str] = ...) -> None: ...

class StartResp(_message.Message):
    __slots__ = ("common",)
    COMMON_FIELD_NUMBER: _ClassVar[int]
    common: CommonResp
    def __init__(self, common: _Optional[_Union[CommonResp, _Mapping]] = ...) -> None: ...

class VolumeEventReq(_message.Message):
    __slots__ = ("req_id",)
    REQ_ID_FIELD_NUMBER: _ClassVar[int]
    req_id: str
    def __init__(self, req_id: _Optional[str] = ...) -> None: ...

class Image(_message.Message):
    __slots__ = ("id", "img")
    ID_FIELD_NUMBER: _ClassVar[int]
    IMG_FIELD_NUMBER: _ClassVar[int]
    id: str
    img: str
    def __init__(self, id: _Optional[str] = ..., img: _Optional[str] = ...) -> None: ...

class VolumeEventResp(_message.Message):
    __slots__ = ("common", "status", "status_msg", "data_path", "volume", "imgs")
    COMMON_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    STATUS_MSG_FIELD_NUMBER: _ClassVar[int]
    DATA_PATH_FIELD_NUMBER: _ClassVar[int]
    VOLUME_FIELD_NUMBER: _ClassVar[int]
    IMGS_FIELD_NUMBER: _ClassVar[int]
    common: CommonResp
    status: int
    status_msg: str
    data_path: str
    volume: str
    imgs: _containers.RepeatedCompositeFieldContainer[Image]
    def __init__(self, common: _Optional[_Union[CommonResp, _Mapping]] = ..., status: _Optional[int] = ..., status_msg: _Optional[str] = ..., data_path: _Optional[str] = ..., volume: _Optional[str] = ..., imgs: _Optional[_Iterable[_Union[Image, _Mapping]]] = ...) -> None: ...
