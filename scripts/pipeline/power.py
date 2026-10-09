"""Process-owned Windows power requests; never require the display or change policy."""
from contextlib import contextmanager
import os


@contextmanager
def keep_awake():
    if os.name != 'nt':
        yield
        return
    import ctypes
    from ctypes import wintypes

    class Detailed(ctypes.Structure):
        _fields_ = [('module', wintypes.HMODULE), ('reason_id', wintypes.ULONG),
                    ('count', wintypes.ULONG), ('strings', ctypes.POINTER(wintypes.LPWSTR))]

    class Reason(ctypes.Union):
        _fields_ = [('detailed', Detailed), ('simple', wintypes.LPWSTR)]

    class Context(ctypes.Structure):
        _fields_ = [('version', wintypes.ULONG), ('flags', wintypes.DWORD), ('reason', Reason)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.PowerCreateRequest.argtypes = [ctypes.POINTER(Context)]
    kernel.PowerCreateRequest.restype = wintypes.HANDLE
    for name in ('PowerSetRequest', 'PowerClearRequest'):
        fn = getattr(kernel, name)
        fn.argtypes = [wintypes.HANDLE, ctypes.c_int]
        fn.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    context = Context(0, 1, Reason(simple='Finance Video Studio 正在制作视频'))
    handle = kernel.PowerCreateRequest(ctypes.byref(context))
    if not handle or handle == ctypes.c_void_p(-1).value:
        raise ValueError('Windows 防休眠请求创建失败：'+str(ctypes.get_last_error()))
    active = []
    try:
        # SystemRequired and ExecutionRequired, supported on Windows 10/11.
        # No DisplayRequired or AwayMode: explicit user sleep is not overridden.
        for request_type in (1, 3):
            if not kernel.PowerSetRequest(handle, request_type):
                raise ValueError('Windows 防休眠请求启用失败：'+str(ctypes.get_last_error()))
            active.append(request_type)
        yield
    finally:
        for request_type in reversed(active):
            kernel.PowerClearRequest(handle, request_type)
        kernel.CloseHandle(handle)
