"""Tie spawned child processes to the backend's lifetime on Windows.

Problem: the backend auto-starts node sub-runtimes (browser_runtime, hollow-search-core)
via asyncio.create_subprocess_exec. On Windows, killing the parent does NOT kill its
children, and the graceful shutdown handlers only run on a clean exit. So whenever the
backend dies abnormally (crash, kill, minimized-window closed) the node processes — and
any chromium they spawned — are orphaned. Across repeated restarts these orphans pile up
and exhaust system resources ("fork: Resource temporarily unavailable"), degrading and
eventually wedging the backend.

Fix: assign each spawned process to a Job Object configured with
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE. The job handle is held for this process's lifetime, so
when the backend dies for ANY reason the OS closes the handle and terminates the whole
job tree (node + chromium descendants). No orphans, ever.

No-op on non-Windows. Failures are swallowed (best-effort) so they never break startup.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from core.logging import get_logger

logger = get_logger(__name__)

# Keep job handles alive for the whole process lifetime — closing a handle is what
# triggers KILL_ON_JOB_CLOSE, so these must NOT be garbage collected early.
_held_job_handles: list[int] = []

if os.name == "nt":
    _SIZE_T = ctypes.c_size_t
    _ULONG_PTR = ctypes.c_size_t

    class _BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", _SIZE_T),
            ("MaximumWorkingSetSize", _SIZE_T),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", _ULONG_PTR),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BASIC_LIMIT),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", _SIZE_T),
            ("JobMemoryLimit", _SIZE_T),
            ("PeakProcessMemoryUsed", _SIZE_T),
            ("PeakJobMemoryUsed", _SIZE_T),
        ]

    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JobObjectExtendedLimitInformation = 9
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_SET_QUOTA = 0x0100


class WindowsProcessJob:
    """Owned Job Object used for one cancellable subprocess tree.

    Unlike ``tie_process_to_backend_lifetime``, this handle is deliberately
    closeable by the caller after the command settles.  ``terminate`` kills all
    descendants before closing the handle.
    """

    def __init__(self) -> None:
        self.handle: int | None = None

    def attach(self, pid: int | None) -> bool:
        if os.name != "nt" or not pid:
            return False
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.OpenProcess.restype = wintypes.HANDLE
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return False
            info = _EXTENDED_LIMIT()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(
                job,
                _JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            ):
                k32.CloseHandle(job)
                return False
            hproc = k32.OpenProcess(
                _PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, int(pid)
            )
            if not hproc:
                k32.CloseHandle(job)
                return False
            ok = bool(k32.AssignProcessToJobObject(job, hproc))
            k32.CloseHandle(hproc)
            if not ok:
                k32.CloseHandle(job)
                return False
            self.handle = int(job)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not create command Job Object for pid=%s: %s", pid, exc)
            return False

    def terminate(self, exit_code: int = 1) -> bool:
        if os.name != "nt" or not self.handle:
            return False
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            return bool(k32.TerminateJobObject(self.handle, int(exit_code)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not terminate command Job Object: %s", exc)
            return False

    def close(self) -> None:
        handle, self.handle = self.handle, None
        if os.name != "nt" or not handle:
            return
        try:
            ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(handle)
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self) -> "WindowsProcessJob":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def tie_process_to_backend_lifetime(pid: int | None) -> bool:
    """Assign *pid* to a kill-on-close Job Object so it dies with this backend.

    Returns True on success. Best-effort: returns False (and logs) on any failure,
    and is a no-op off Windows.
    """
    if os.name != "nt" or not pid:
        return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE

        job = k32.CreateJobObjectW(None, None)
        if not job:
            return False

        info = _EXTENDED_LIMIT()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(
            job, _JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)
        ):
            k32.CloseHandle(job)
            return False

        hproc = k32.OpenProcess(_PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, int(pid))
        if not hproc:
            k32.CloseHandle(job)
            return False

        ok = bool(k32.AssignProcessToJobObject(job, hproc))
        k32.CloseHandle(hproc)
        if ok:
            _held_job_handles.append(job)  # keep open for our lifetime
            logger.info(f"Tied child pid={pid} to kill-on-close job (no orphan on backend death).")
            return True
        k32.CloseHandle(job)
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Could not tie pid={pid} to job object (orphan-leak guard inactive): {exc}")
        return False
