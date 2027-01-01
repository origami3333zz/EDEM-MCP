"""仅用于本机只读 EDEMpy 查询进程。内核限制子进程提交的内存，退出关闭句柄。"""
import subprocess
from pathlib import Path

def bounded(cmd,tmp,timeout,mib):
    import win32job,win32api,win32con
    h=win32job.CreateJobObject(None,'')
    try:
        cfg=win32job.QueryInformationJobObject(h,win32job.JobObjectExtendedLimitInformation)
        cfg['ProcessMemoryLimit']=mib*2**20
        cfg['BasicLimitInformation']['LimitFlags']|=(win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY|win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        win32job.SetInformationJobObject(h,win32job.JobObjectExtendedLimitInformation,cfg)
        with subprocess.Popen(cmd,cwd=tmp,stdin=subprocess.DEVNULL,shell=False,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                handle=win32api.OpenProcess(win32con.PROCESS_SET_QUOTA|win32con.PROCESS_TERMINATE,False,proc.pid)
                try:win32job.AssignProcessToJobObject(h,handle)
                finally:handle.Close()
                (Path(tmp)/'ready').touch(exist_ok=False)
                stdout,stderr=proc.communicate(timeout=timeout)
            except BaseException:
                if proc.poll() is None:proc.kill()
                proc.communicate()
                raise
        result=subprocess.CompletedProcess(cmd,proc.returncode,stdout,stderr)
        result.peak=win32job.QueryInformationJobObject(h,win32job.JobObjectExtendedLimitInformation)['PeakProcessMemoryUsed']
        return result
    finally:h.Close()
