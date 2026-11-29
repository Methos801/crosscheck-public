"""Host resources and contending processes, standard library only.

Everything here is best effort and reports `None` rather than guessing. On Windows
under WDDM, nvidia-smi does not report per-process VRAM, so contention is judged from
total VRAM in use plus process names.
"""
from __future__ import annotations

import csv
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys

_GB = 1024 ** 3


def _run(cmd: list[str], timeout: float = 8.0) -> str | None:
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL,  # never inherit an MCP server's stdin pipe
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout


def ram() -> dict:
    system = platform.system()
    try:
        if system == "Windows":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return {"total_gb": None, "free_gb": None}  # unknown, not zero
            return {"total_gb": round(stat.ullTotalPhys / _GB, 1),
                    "free_gb": round(stat.ullAvailPhys / _GB, 1)}
        if system == "Linux":
            info = {}
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    key, _, rest = line.partition(":")
                    info[key] = int(rest.split()[0]) * 1024
            return {"total_gb": round(info["MemTotal"] / _GB, 1),
                    "free_gb": round(info.get("MemAvailable", info["MemFree"]) / _GB, 1)}
        if system == "Darwin":
            total = _run(["sysctl", "-n", "hw.memsize"])
            vm = _run(["vm_stat"])
            if total and vm:
                page = int(re.search(r"page size of (\d+)", vm).group(1))
                free_pages = sum(
                    int(m.group(1)) for m in re.finditer(
                        r"Pages (?:free|inactive|speculative|purgeable):\s+(\d+)", vm)
                )
                return {"total_gb": round(int(total) / _GB, 1),
                        "free_gb": round(free_pages * page / _GB, 1)}
    except Exception:
        pass
    return {"total_gb": None, "free_gb": None}


def gpus() -> list[dict]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    out = _run([exe, "--query-gpu=name,memory.total,memory.used",
                "--format=csv,noheader,nounits"])
    if not out:
        return []
    found = []
    for row in csv.reader(io.StringIO(out)):
        if len(row) < 3:
            continue
        try:
            total = float(row[1]) / 1024
            used = float(row[2]) / 1024
        except ValueError:
            continue
        found.append({"name": row[0].strip(), "vram_total_gb": round(total, 1),
                      "vram_used_gb": round(used, 1),
                      "vram_free_gb": round(max(total - used, 0.0), 1)})
    return found


def processes() -> list[str]:
    """Lower-cased 'name commandline' strings for running processes."""
    system = platform.system()
    if system == "Windows":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            out = _run([ps, "-NoProfile", "-NonInteractive", "-Command",
                        "Get-CimInstance Win32_Process | Select-Object Name,CommandLine "
                        "| ConvertTo-Json -Compress"], timeout=15)
            if out:
                try:
                    rows = json.loads(out)
                    if isinstance(rows, dict):
                        rows = [rows]
                    return [f"{r.get('Name') or ''} {r.get('CommandLine') or ''}".lower()
                            for r in rows]
                except json.JSONDecodeError:
                    pass
        out = _run(["tasklist", "/fo", "csv", "/nh"])
        if out:
            return [row[0].lower() for row in csv.reader(io.StringIO(out)) if row]
        return []
    out = _run(["ps", "-axo", "args="])
    return [line.strip().lower() for line in (out or "").splitlines() if line.strip()]


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0  # a malformed rule must not crash the scan


def contention(rules: list[dict], procs: list[str] | None = None) -> list[dict]:
    procs = processes() if procs is None else procs
    hits = []
    for rule in rules:
        patterns = [p.lower() for p in rule.get("match", [])]
        matched = [p for p in procs if any(pat in p for pat in patterns)]
        if matched:
            hits.append({
                "name": rule.get("name", patterns[0] if patterns else "?"),
                "count": len(matched),
                "reserve_vram_gb": _num(rule.get("reserve_vram_gb", 0.0)),
                "block_auto_load": bool(rule.get("block_auto_load", False)),
            })
    return hits


def snapshot(rules: list[dict]) -> dict:
    return {
        "host": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "ram": ram(),
        "gpus": gpus(),
        "contention": contention(rules),
    }
