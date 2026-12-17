from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Sequence
from typing import Any

from .windows_job_object import NativeWindowsJobObject

_WINDOWS = os.name == "nt"
_CREATE_SUSPENDED = 0x00000004
_CREATE_NEW_PROCESS_GROUP = 0x00000200


def run_owned_command(
    command: Sequence[str],
    *,
    timeout: float,
    capture_output: bool = True,
    text: bool = True,
    check: bool = False,
    job_factory: Callable[[], NativeWindowsJobObject] | None = None,
) -> subprocess.CompletedProcess[str]:
    if not _WINDOWS:
        return subprocess.run(
            tuple(command),
            capture_output=capture_output,
            text=text,
            timeout=timeout,
            check=check,
        )

    factory = job_factory or NativeWindowsJobObject.create
    job = factory()
    popen_options: dict[str, Any] = {
        "text": text,
        "creationflags": _CREATE_NEW_PROCESS_GROUP | _CREATE_SUSPENDED,
        "stdin": subprocess.DEVNULL,
    }
    if capture_output:
        popen_options["stdout"] = subprocess.PIPE
        popen_options["stderr"] = subprocess.PIPE

    try:
        process = subprocess.Popen(tuple(command), **popen_options)
    except OSError:
        job.close_empty()
        raise

    try:
        job.assign_suspended_process(process.pid)
    except OSError:
        if getattr(job, "assigned", False):
            job.close_for_kill(timeout_s=1.0, fallback_pid=process.pid)
        else:
            try:
                process.kill()
            except OSError:
                pass
            job.close_empty()
        try:
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        raise

    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        job.close_for_kill(timeout_s=1.0, fallback_pid=process.pid)
        try:
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        raise

    report = job.close_for_kill(timeout_s=1.0, fallback_pid=process.pid)
    if report.residual_pids or report.error_code is not None:
        raise OSError(report.error_code or "owned subprocess cleanup failed")
    completed = subprocess.CompletedProcess(tuple(command), process.returncode, stdout, stderr)
    if check and completed.returncode != 0:
        raise subprocess.CalledProcessError(
            completed.returncode,
            completed.args,
            output=completed.stdout,
            stderr=completed.stderr,
        )
    return completed
