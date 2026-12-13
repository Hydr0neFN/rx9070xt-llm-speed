"""Run a command at Low integrity level (stdlib ctypes, Windows).

usage: python lowil_launch.py [--cwd DIR] -- command [args...]
Duplicates this process's token, lowers it to S-1-16-4096, CreateProcessAsUserW with the
caller's stdio handles and environment, waits, exits with the child's exit code.
The child is put in a kill-on-close job so killing this wrapper kills it.
"""
import ctypes
import os
import subprocess
import sys
from ctypes import wintypes as w

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
adv = ctypes.WinDLL('advapi32', use_last_error=True)

TOKEN_ASSIGN_PRIMARY, TOKEN_DUPLICATE, TOKEN_QUERY, TOKEN_ADJUST_DEFAULT = 0x1, 0x2, 0x8, 0x80
SecurityImpersonation, TokenPrimary, TokenIntegrityLevel = 2, 1, 25
SE_GROUP_INTEGRITY = 0x20
STARTF_USESTDHANDLES = 0x100
CREATE_UNICODE_ENVIRONMENT, CREATE_NO_WINDOW, CREATE_SUSPENDED = 0x400, 0x08000000, 0x4
STD = (-10, -11, -12)
INFINITE = 0xFFFFFFFF


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [('Sid', ctypes.c_void_p), ('Attributes', w.DWORD)]


class TOKEN_MANDATORY_LABEL(ctypes.Structure):
    _fields_ = [('Label', SID_AND_ATTRIBUTES)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [('cb', w.DWORD), ('lpReserved', w.LPWSTR), ('lpDesktop', w.LPWSTR), ('lpTitle', w.LPWSTR),
                ('dwX', w.DWORD), ('dwY', w.DWORD), ('dwXSize', w.DWORD), ('dwYSize', w.DWORD),
                ('dwXCountChars', w.DWORD), ('dwYCountChars', w.DWORD), ('dwFillAttribute', w.DWORD),
                ('dwFlags', w.DWORD), ('wShowWindow', w.WORD), ('cbReserved2', w.WORD),
                ('lpReserved2', ctypes.c_void_p), ('hStdInput', w.HANDLE), ('hStdOutput', w.HANDLE),
                ('hStdError', w.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [('hProcess', w.HANDLE), ('hThread', w.HANDLE), ('dwProcessId', w.DWORD), ('dwThreadId', w.DWORD)]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                ('LimitFlags', w.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', w.DWORD),
                ('Affinity', ctypes.c_size_t), ('PriorityClass', w.DWORD), ('SchedulingClass', w.DWORD)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ('r', 'w', 'o', 'rb', 'wb', 'ob')]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [('Basic', JOBOBJECT_BASIC_LIMIT_INFORMATION), ('Io', IO_COUNTERS),
                ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]


k32.GetCurrentProcess.restype = w.HANDLE
k32.GetStdHandle.restype = w.HANDLE
k32.CreateJobObjectW.restype = w.HANDLE
k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
k32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
k32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
k32.ResumeThread.argtypes = [w.HANDLE]
k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
k32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
k32.SetHandleInformation.argtypes = [w.HANDLE, w.DWORD, w.DWORD]
adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
adv.DuplicateTokenEx.argtypes = [w.HANDLE, w.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(w.HANDLE)]
adv.ConvertStringSidToSidW.argtypes = [w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
adv.GetLengthSid.argtypes = [ctypes.c_void_p]
adv.GetLengthSid.restype = w.DWORD
adv.SetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
adv.CreateProcessAsUserW.argtypes = [w.HANDLE, w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL,
                                     w.DWORD, ctypes.c_void_p, w.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]


def check(ok, what):
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error(), what)


def low_token():
    cur = w.HANDLE()
    check(adv.OpenProcessToken(k32.GetCurrentProcess(), TOKEN_DUPLICATE | TOKEN_QUERY | TOKEN_ASSIGN_PRIMARY
                               | TOKEN_ADJUST_DEFAULT, ctypes.byref(cur)), 'OpenProcessToken')
    tok = w.HANDLE()
    check(adv.DuplicateTokenEx(cur, 0x2000000, None, SecurityImpersonation, TokenPrimary, ctypes.byref(tok)),
          'DuplicateTokenEx')
    sid = ctypes.c_void_p()
    check(adv.ConvertStringSidToSidW('S-1-16-4096', ctypes.byref(sid)), 'ConvertStringSidToSid')
    tml = TOKEN_MANDATORY_LABEL()
    tml.Label.Sid, tml.Label.Attributes = sid, SE_GROUP_INTEGRITY
    check(adv.SetTokenInformation(tok, TokenIntegrityLevel, ctypes.byref(tml),
                                  ctypes.sizeof(tml) + adv.GetLengthSid(sid)), 'SetTokenInformation')
    return tok


def main(argv):
    cwd = None
    if argv[:1] == ['--cwd']:
        cwd, argv = argv[1], argv[2:]
    if argv[:1] != ['--'] or len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 64
    cmd = argv[1:]
    tok = low_token()
    handles = [k32.GetStdHandle(n) for n in STD]
    for h in handles:  # a pipe must be inheritable for the child to use it as stdio
        if h and h != ctypes.c_void_p(-1).value:
            k32.SetHandleInformation(h, 1, 1)
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.dwFlags = STARTF_USESTDHANDLES
    si.hStdInput, si.hStdOutput, si.hStdError = handles
    pi = PROCESS_INFORMATION()
    cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
    text = '\0'.join(f'{k}={v}' for k, v in sorted(os.environ.items(), key=lambda kv: kv[0].upper())) + '\0\0'
    envb = ctypes.create_unicode_buffer(text, len(text))
    check(adv.CreateProcessAsUserW(tok, None, cmdline, None, None, True,
                                   CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW | CREATE_SUSPENDED,
                                   envb, cwd, ctypes.byref(si), ctypes.byref(pi)), 'CreateProcessAsUserW')
    job = k32.CreateJobObjectW(None, None)
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.Basic.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    check(k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)), 'SetInformationJobObject')
    check(k32.AssignProcessToJobObject(job, pi.hProcess), 'AssignProcessToJobObject')
    k32.ResumeThread(pi.hThread)
    k32.WaitForSingleObject(pi.hProcess, INFINITE)
    code = w.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    return code.value & 0xFFFFFFFF


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
