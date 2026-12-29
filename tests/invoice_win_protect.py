"""Current-user DPAPI used by the standalone, isolated CI copy."""
import os
import ctypes


def protect(data, decrypt=False):
    """Current-user DPAPI, no UI, no machine-wide key and no unencrypted fallback."""
    if os.name != "nt":
        raise ValueError("Нет защиты Windows DPAPI")
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("ptr", ctypes.c_void_p)]
    buf = ctypes.create_string_buffer(data)
    src, dst = Blob(len(data), ctypes.addressof(buf)), Blob()
    lib = ctypes.WinDLL("crypt32")
    call = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    call.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob)]
    if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise ValueError("Windows DPAPI не смогла защитить или прочитать разметку")
    try:
        return ctypes.string_at(dst.ptr, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.ptr))
