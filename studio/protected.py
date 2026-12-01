"""DPAPI protection for credential-bearing resumable upload session URLs."""
import base64
import ctypes
from ctypes import wintypes
import os
PREFIX='dpapi:v1:'


class _DataBlob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _ctypes_protect(raw: bytes) -> bytes:
    crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), wintypes.LPCWSTR, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DataBlob(len(raw), in_buf)
    out_blob = _DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob), 'Finance Video Studio upload', None, None, None, 0, ctypes.byref(out_blob)
    ):
        raise OSError(ctypes.get_last_error(), 'CryptProtectData failed')
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _ctypes_reveal(blob: bytes) -> bytes:
    crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    in_buf = ctypes.create_string_buffer(blob, len(blob))
    in_blob = _DataBlob(len(blob), in_buf)
    out_blob = _DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    ):
        raise OSError(ctypes.get_last_error(), 'CryptUnprotectData failed')
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def protect(value):
    if value.startswith(PREFIX):return value
    if os.name != 'nt':raise RuntimeError('Desktop upload session storage requires Windows DPAPI')
    raw = value.encode('utf-8')
    try:
        import win32crypt
        blob = win32crypt.CryptProtectData(raw, 'Finance Video Studio upload', None, None, None, 0)
    except ImportError:
        blob = _ctypes_protect(raw)
    return PREFIX + base64.b64encode(blob).decode('ascii')


def reveal(value):
    if not value.startswith(PREFIX):raise RuntimeError('Unprotected desktop upload session refused')
    if os.name != 'nt':raise RuntimeError('Desktop upload session storage requires Windows DPAPI')
    blob = base64.b64decode(value[len(PREFIX):])
    try:
        import win32crypt
        raw = win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]
    except ImportError:
        raw = _ctypes_reveal(blob)
    return raw.decode('utf-8')
