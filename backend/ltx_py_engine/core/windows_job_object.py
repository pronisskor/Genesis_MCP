from __future__ import annotations

import ctypes
from dataclasses import dataclass
import os
from typing import Protocol

from .process_identity import ForeignOrReusedPid, ProcessIdentity, assert_owned_process


@dataclass(frozen=True, slots=True)
class OwnershipStopReport:
    terminated_pids: tuple[int, ...] = ()
    residual_pids: tuple[int, ...] = ()
    error_code: str | None = None


class WindowsJobObjectError(OSError):
    pass


class _JobObjectBasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JobObjectExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JobObjectBasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _JobObjectBasicProcessIdList(ctypes.Structure):
    _fields_ = [
        ("NumberOfAssignedProcesses", ctypes.c_uint32),
        ("NumberOfProcessIdsInList", ctypes.c_uint32),
        ("ProcessIdList", ctypes.c_size_t * 1),
    ]


class _ThreadEntry32(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ThreadID", ctypes.c_uint32),
        ("th32OwnerProcessID", ctypes.c_uint32),
        ("tpBasePri", ctypes.c_long),
        ("tpDeltaPri", ctypes.c_long),
        ("dwFlags", ctypes.c_uint32),
    ]


class _CtypesWindowsJobApi:
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3
    PROCESS_ASSIGN_ACCESS = 0x0001 | 0x0100 | 0x1000 | 0x00100000
    PROCESS_WAIT_ACCESS = 0x1000 | 0x00100000
    THREAD_SUSPEND_RESUME = 0x0002
    TH32CS_SNAPTHREAD = 0x00000004
    WAIT_OBJECT_0 = 0x00000000
    WAIT_TIMEOUT = 0x00000102
    ERROR_MORE_DATA = 234
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    def __init__(self) -> None:
        if os.name != "nt":
            raise WindowsJobObjectError("Windows Job Objects require Windows")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._create_job = kernel32.CreateJobObjectW
        self._create_job.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
        self._create_job.restype = ctypes.c_void_p
        self._set_information = kernel32.SetInformationJobObject
        self._set_information.argtypes = (
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        )
        self._set_information.restype = ctypes.c_int
        self._open_process = kernel32.OpenProcess
        self._open_process.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        self._open_process.restype = ctypes.c_void_p
        self._assign_process = kernel32.AssignProcessToJobObject
        self._assign_process.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        self._assign_process.restype = ctypes.c_int
        self._query_information = kernel32.QueryInformationJobObject
        self._query_information.argtypes = (
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        )
        self._query_information.restype = ctypes.c_int
        self._create_snapshot = kernel32.CreateToolhelp32Snapshot
        self._create_snapshot.argtypes = (ctypes.c_uint32, ctypes.c_uint32)
        self._create_snapshot.restype = ctypes.c_void_p
        self._thread_first = kernel32.Thread32First
        self._thread_first.argtypes = (ctypes.c_void_p, ctypes.POINTER(_ThreadEntry32))
        self._thread_first.restype = ctypes.c_int
        self._thread_next = kernel32.Thread32Next
        self._thread_next.argtypes = (ctypes.c_void_p, ctypes.POINTER(_ThreadEntry32))
        self._thread_next.restype = ctypes.c_int
        self._open_thread = kernel32.OpenThread
        self._open_thread.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        self._open_thread.restype = ctypes.c_void_p
        self._resume_thread = kernel32.ResumeThread
        self._resume_thread.argtypes = (ctypes.c_void_p,)
        self._resume_thread.restype = ctypes.c_uint32
        self._is_process_in_job = kernel32.IsProcessInJob
        self._is_process_in_job.argtypes = (
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
        )
        self._is_process_in_job.restype = ctypes.c_int
        self._wait = kernel32.WaitForSingleObject
        self._wait.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        self._wait.restype = ctypes.c_uint32
        self._close = kernel32.CloseHandle
        self._close.argtypes = (ctypes.c_void_p,)
        self._close.restype = ctypes.c_int

    @staticmethod
    def _raise_last_error(operation: str) -> None:
        error = ctypes.get_last_error()
        raise WindowsJobObjectError(error, f"{operation} failed with Win32 error {error}")

    def create_job(self) -> int:
        handle = self._create_job(None, None)
        if not handle:
            self._raise_last_error("CreateJobObjectW")
        return int(handle)

    def set_kill_on_close(self, job_handle: int) -> None:
        information = _JobObjectExtendedLimitInformation()
        information.BasicLimitInformation.LimitFlags = self.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self._set_information(
            ctypes.c_void_p(job_handle),
            self.JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(information),
            ctypes.sizeof(information),
        ):
            self._raise_last_error("SetInformationJobObject")

    def open_process_for_assignment(self, pid: int) -> int:
        handle = self._open_process(self.PROCESS_ASSIGN_ACCESS, False, pid)
        if not handle:
            self._raise_last_error("OpenProcess(assignment)")
        return int(handle)

    def assign_process(self, job_handle: int, process_handle: int) -> None:
        if not self._assign_process(
            ctypes.c_void_p(job_handle), ctypes.c_void_p(process_handle)
        ):
            self._raise_last_error("AssignProcessToJobObject")

    def member_pids(self, job_handle: int) -> tuple[int, ...]:
        capacity = 16
        while capacity <= 131072:
            size = _JobObjectBasicProcessIdList.ProcessIdList.offset + (
                capacity * ctypes.sizeof(ctypes.c_size_t)
            )
            buffer = ctypes.create_string_buffer(size)
            returned = ctypes.c_uint32()
            if self._query_information(
                ctypes.c_void_p(job_handle),
                self.JOB_OBJECT_BASIC_PROCESS_ID_LIST,
                buffer,
                size,
                ctypes.byref(returned),
            ):
                header = ctypes.cast(
                    buffer, ctypes.POINTER(_JobObjectBasicProcessIdList)
                ).contents
                count = int(header.NumberOfProcessIdsInList)
                pid_array = (ctypes.c_size_t * count).from_address(
                    ctypes.addressof(buffer)
                    + _JobObjectBasicProcessIdList.ProcessIdList.offset
                )
                return tuple(int(pid) for pid in pid_array)
            if ctypes.get_last_error() != self.ERROR_MORE_DATA:
                self._raise_last_error("QueryInformationJobObject(ProcessIdList)")
            capacity *= 2
        raise WindowsJobObjectError("Job membership exceeded the query limit")

    def thread_ids(self, pid: int) -> tuple[int, ...]:
        snapshot = self._create_snapshot(self.TH32CS_SNAPTHREAD, 0)
        if not snapshot or int(snapshot) == self.INVALID_HANDLE_VALUE:
            self._raise_last_error("CreateToolhelp32Snapshot(threads)")
        try:
            entry = _ThreadEntry32()
            entry.dwSize = ctypes.sizeof(entry)
            if not self._thread_first(snapshot, ctypes.byref(entry)):
                self._raise_last_error("Thread32First")
            found: list[int] = []
            while True:
                if int(entry.th32OwnerProcessID) == pid:
                    found.append(int(entry.th32ThreadID))
                if not self._thread_next(snapshot, ctypes.byref(entry)):
                    break
            return tuple(found)
        finally:
            if not self.close_handle(int(snapshot)):
                raise WindowsJobObjectError("CloseHandle(thread snapshot) failed")

    def open_thread_for_resume(self, thread_id: int) -> int:
        handle = self._open_thread(self.THREAD_SUSPEND_RESUME, False, thread_id)
        if not handle:
            self._raise_last_error("OpenThread(resume)")
        return int(handle)

    def resume_thread(self, thread_handle: int) -> int:
        previous_count = int(self._resume_thread(ctypes.c_void_p(thread_handle)))
        if previous_count == 0xFFFFFFFF:
            self._raise_last_error("ResumeThread")
        return previous_count

    def open_process_for_wait(self, pid: int) -> int | None:
        handle = self._open_process(self.PROCESS_WAIT_ACCESS, False, pid)
        return int(handle) if handle else None

    def is_process_in_job(self, process_handle: int, job_handle: int) -> bool:
        result = ctypes.c_int()
        if not self._is_process_in_job(
            ctypes.c_void_p(process_handle),
            ctypes.c_void_p(job_handle),
            ctypes.byref(result),
        ):
            self._raise_last_error("IsProcessInJob")
        return bool(result.value)

    def wait_process(self, process_handle: int, timeout_s: float) -> bool:
        timeout_ms = min(max(int(max(timeout_s, 0) * 1000), 0), 0xFFFFFFFE)
        result = int(self._wait(ctypes.c_void_p(process_handle), timeout_ms))
        if result == self.WAIT_OBJECT_0:
            return True
        if result == self.WAIT_TIMEOUT:
            return False
        self._raise_last_error("WaitForSingleObject")
        return False

    def close_handle(self, handle: int) -> bool:
        return bool(self._close(ctypes.c_void_p(handle)))


class NativeWindowsJobObject:
    def __init__(self, job_handle: int, api: object) -> None:
        self._job_handle = job_handle
        self._api = api
        self._closed = False
        self._assigned = False

    @classmethod
    def create(cls, *, api: object | None = None) -> NativeWindowsJobObject:
        native_api = api or _CtypesWindowsJobApi()
        job_handle = native_api.create_job()
        try:
            native_api.set_kill_on_close(job_handle)
        except BaseException as exc:
            if not native_api.close_handle(job_handle):
                raise WindowsJobObjectError(
                    "CloseHandle(Job Object after setup failure) failed"
                ) from exc
            raise
        return cls(job_handle, native_api)

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def assigned(self) -> bool:
        return self._assigned

    def member_pids(self) -> tuple[int, ...]:
        if self._closed:
            return ()
        return self._api.member_pids(self._job_handle)

    def assign_suspended_process(self, pid: int) -> None:
        if self._closed:
            raise WindowsJobObjectError("cannot assign to a closed Job Object")
        process_handle = self._api.open_process_for_assignment(pid)
        try:
            self._api.assign_process(self._job_handle, process_handle)
            self._assigned = True
            if pid not in self.member_pids():
                raise WindowsJobObjectError("assigned process is absent from Job membership")
            thread_ids = self._api.thread_ids(pid)
            if len(thread_ids) != 1:
                raise WindowsJobObjectError("suspended process must have exactly one thread")
            thread_handle = self._api.open_thread_for_resume(thread_ids[0])
            try:
                if self._api.resume_thread(thread_handle) != 1:
                    raise WindowsJobObjectError("primary thread suspend count was not one")
            finally:
                if not self._api.close_handle(thread_handle):
                    raise WindowsJobObjectError(
                        "CloseHandle(primary thread) failed"
                    )
        finally:
            if not self._api.close_handle(process_handle):
                raise WindowsJobObjectError(
                    "CloseHandle(assignment process) failed"
                )

    def close_empty(self) -> bool:
        if self._closed:
            return True
        if self.member_pids():
            return False
        self._closed = bool(self._api.close_handle(self._job_handle))
        return self._closed

    def close_for_kill(
        self,
        *,
        timeout_s: float,
        fallback_pid: int,
    ) -> OwnershipStopReport:
        if self._closed:
            return OwnershipStopReport()
        try:
            member_pids = self.member_pids()
        except OSError:
            close_succeeded = bool(self._api.close_handle(self._job_handle))
            self._closed = close_succeeded
            return OwnershipStopReport(
                residual_pids=(fallback_pid,),
                error_code=(
                    "JOB_MEMBERSHIP_QUERY_FAILED"
                    if close_succeeded
                    else "JOB_HANDLE_CLOSE_FAILED"
                ),
            )

        verified: list[tuple[int, int]] = []
        uncertain: list[int] = []
        member_close_failures: list[int] = []
        for pid in member_pids:
            process_handle = self._api.open_process_for_wait(pid)
            if process_handle is None:
                uncertain.append(pid)
                continue
            try:
                if not self._api.is_process_in_job(process_handle, self._job_handle):
                    uncertain.append(pid)
                    if not self._api.close_handle(process_handle):
                        member_close_failures.append(pid)
                    continue
            except OSError:
                uncertain.append(pid)
                if not self._api.close_handle(process_handle):
                    member_close_failures.append(pid)
                continue
            verified.append((pid, process_handle))

        close_succeeded = bool(self._api.close_handle(self._job_handle))
        self._closed = close_succeeded
        terminated: list[int] = []
        residual = list(uncertain)
        for pid, process_handle in verified:
            exited = False
            try:
                exited = close_succeeded and self._api.wait_process(
                    process_handle, timeout_s
                )
            except OSError:
                exited = False
            finally:
                member_closed = bool(self._api.close_handle(process_handle))
            if not member_closed:
                member_close_failures.append(pid)
            if exited and member_closed:
                terminated.append(pid)
            else:
                residual.append(pid)

        if not close_succeeded:
            error_code = "JOB_HANDLE_CLOSE_FAILED"
            residual.extend(member_pids)
        elif member_close_failures:
            error_code = "JOB_MEMBER_HANDLE_CLOSE_FAILED"
            residual.extend(member_close_failures)
        elif uncertain:
            error_code = "JOB_MEMBER_VERIFICATION_FAILED"
        elif residual:
            error_code = "JOB_MEMBER_EXIT_TIMEOUT"
        else:
            error_code = None
        return OwnershipStopReport(
            terminated_pids=tuple(terminated),
            residual_pids=tuple(sorted(set(residual))),
            error_code=error_code,
        )


class ProcessOwnershipBackend(Protocol):
    def attach(self, identity: ProcessIdentity) -> None: ...
    def terminate_owned_tree(self, expected: ProcessIdentity) -> OwnershipStopReport: ...
    def residual_pids(self) -> tuple[int, ...]: ...
    def close(self) -> None: ...


class FakeProcessOwnershipBackend:
    def __init__(self) -> None:
        self._owned: dict[int, ProcessIdentity] = {}
        self.unrelated_terminated = 0

    def attach(self, identity: ProcessIdentity) -> None:
        self._owned[identity.pid] = identity

    def terminate_owned_tree(self, expected: ProcessIdentity) -> OwnershipStopReport:
        observed = self._owned.get(expected.pid)
        if observed is None:
            return OwnershipStopReport(error_code="FOREIGN_OR_REUSED_PID")
        try:
            assert_owned_process(expected, observed)
        except ForeignOrReusedPid:
            return OwnershipStopReport(error_code="FOREIGN_OR_REUSED_PID")
        self._owned.pop(expected.pid, None)
        return OwnershipStopReport(terminated_pids=(expected.pid,))

    def residual_pids(self) -> tuple[int, ...]:
        return tuple(sorted(self._owned))

    def close(self) -> None:
        self._owned.clear()


class WindowsJobObjectBackend(FakeProcessOwnershipBackend):
    """Compatibility identity registry used beside the native process manager."""

    supported = os.name == "nt"
    limit_flag = "JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE"

    def smoke_status(self) -> str:
        return (
            "WINDOWS_JOB_OBJECT_SMOKE=REQUIRES_PROCESS_ASSIGNMENT"
            if self.supported
            else "WINDOWS_JOB_OBJECT_SMOKE=NOT_RUN_ENVIRONMENT"
        )
