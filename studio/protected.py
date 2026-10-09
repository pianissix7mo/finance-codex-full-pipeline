"""DPAPI protection for credential-bearing resumable upload session URLs."""
import base64
import os
PREFIX='dpapi:v1:'

def protect(value):
    if value.startswith(PREFIX):return value
    if os.name != 'nt':raise RuntimeError('Desktop upload session storage requires Windows DPAPI')
    import win32crypt
    blob=win32crypt.CryptProtectData(value.encode('utf-8'),'Finance Video Studio upload',None,None,None,0)
    return PREFIX+base64.b64encode(blob).decode('ascii')

def reveal(value):
    if not value.startswith(PREFIX):raise RuntimeError('Unprotected desktop upload session refused')
    import win32crypt
    return win32crypt.CryptUnprotectData(base64.b64decode(value[len(PREFIX):]),None,None,None,0)[1].decode('utf-8')
