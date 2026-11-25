#!/usr/bin/env python3
"""Local LAN Docker deployment controller for Windows & cross-platform validation."""

import argparse
import ctypes
import getpass
import ipaddress
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / '.env'
MIN_BUDGET_RAM_MB = 512


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ('dwLength', ctypes.c_uint32),
        ('dwMemoryLoad', ctypes.c_uint32),
        ('ullTotalPhys', ctypes.c_uint64),
        ('ullAvailPhys', ctypes.c_uint64),
        ('ullTotalPageFile', ctypes.c_uint64),
        ('ullAvailPageFile', ctypes.c_uint64),
        ('ullTotalVirtual', ctypes.c_uint64),
        ('ullAvailVirtual', ctypes.c_uint64),
        ('sullAvailExtendedVirtual', ctypes.c_uint64),
    ]


def get_host_resources():
    """Return (total_ram_mb, avail_ram_mb, cpu_cores)."""
    cpu_cores = os.cpu_count() or 2
    if os.name == 'nt' and hasattr(ctypes, 'windll'):
        stat = _MemoryStatusEx()
        stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total_mb = int(stat.ullTotalPhys // (1024 * 1024))
            avail_mb = int(stat.ullAvailPhys // (1024 * 1024))
            return total_mb, avail_mb, cpu_cores
    meminfo = Path('/proc/meminfo')
    if meminfo.exists():
        vals = {}
        for line in meminfo.read_text(encoding='utf-8').splitlines():
            parts = line.split(':')
            if len(parts) == 2:
                num = parts[1].strip().split()[0]
                if num.isdigit():
                    vals[parts[0]] = int(num) // 1024
        total_mb = vals.get('MemTotal', 4096)
        avail_mb = vals.get('MemAvailable', vals.get('MemFree', total_mb // 2))
        return total_mb, avail_mb, cpu_cores
    return 4096, 2048, cpu_cores


def calculate_host_limits(total_ram_mb, avail_ram_mb, cpu_cores):
    """Cap project containers at <= 85% host CPU and <= min(80% total RAM, 80% available RAM)."""
    if total_ram_mb <= 0 or avail_ram_mb <= 0 or cpu_cores <= 0:
        raise ValueError('Invalid host resource measurements.')
    budget_ram_mb = min(int(total_ram_mb * 0.80), int(avail_ram_mb * 0.80))
    if budget_ram_mb < MIN_BUDGET_RAM_MB:
        raise ValueError(
            f'Insufficient free RAM: {avail_ram_mb} MB available ({total_ram_mb} MB total). '
            f'80% of available RAM ({budget_ram_mb} MB) is below the {MIN_BUDGET_RAM_MB} MB minimum. '
            'Close unused applications and retry.'
        )

    db_mem_mb = max(256, int(budget_ram_mb * 0.375))
    web_mem_mb = max(256, budget_ram_mb - db_mem_mb)
    if web_mem_mb + db_mem_mb > budget_ram_mb:
        web_mem_mb = budget_ram_mb - db_mem_mb

    cpu_budget = round(max(1.0, cpu_cores * 0.85), 2)
    web_cpus = round(max(0.5, cpu_budget * (55.0 / 85.0)), 2)
    db_cpus = round(max(0.5, cpu_budget - web_cpus), 2)
    if round(web_cpus + db_cpus, 2) > cpu_budget and web_cpus > 0.5:
        web_cpus = round(cpu_budget - db_cpus, 2)

    web_threads = max(8, min(32, int(round(web_cpus * 4))))
    web_conn_limit = max(120, web_threads * 12)
    return {
        'total_ram_mb': total_ram_mb,
        'avail_ram_mb': avail_ram_mb,
        'cpu_cores': cpu_cores,
        'budget_ram_mb': budget_ram_mb,
        'cpu_budget': cpu_budget,
        'web_cpus': web_cpus,
        'db_cpus': db_cpus,
        'web_mem_mb': web_mem_mb,
        'db_mem_mb': db_mem_mb,
        'web_threads': web_threads,
        'web_conn_limit': web_conn_limit,
    }


def detect_lan_ips():
    """Return sorted active non-loopback IPv4 addresses, preferring RFC1918 private addresses."""
    found = set()
    for target in ('192.168.1.1', '10.0.0.1', '172.16.0.1'):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 80))
                found.add(s.getsockname()[0])
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    valid = []
    for ip in found:
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_link_local:
            continue
        valid.append((0 if addr.is_private else 1, ip))
    valid.sort()
    return [ip for _, ip in valid]


def read_env(path=ENV_PATH):
    data = {}
    if path.exists():
        for raw in path.read_text(encoding='utf-8').splitlines():
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            data[k.strip()] = v.strip()
    return data


def write_env(updates, path=ENV_PATH):
    existing = read_env(path)
    existing.update(updates)
    lines = [
        '# Auto-managed by start.bat / scripts/lan_ctl.py - DO NOT COMMIT',
    ]
    for k, v in existing.items():
        lines.append(f'{k}={v}')
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def cmd_check_docker():
    if not shutil.which('docker'):
        print('[ERROR] Docker CLI was not found on PATH.', file=sys.stderr)
        print('Install Docker Desktop for Windows, start it, and run start.bat again.', file=sys.stderr)
        return 1
    r = subprocess.run(['docker', 'info'], capture_output=True, text=True)
    if r.returncode != 0:
        print('[ERROR] Docker Desktop daemon is not running.', file=sys.stderr)
        print('Start Docker Desktop, wait until it shows "Engine running", then re-run start.bat.', file=sys.stderr)
        return 1
    c = subprocess.run(['docker', 'compose', 'version'], capture_output=True, text=True)
    if c.returncode != 0:
        print('[ERROR] "docker compose" plugin is not available.', file=sys.stderr)
        return 1
    print('[OK] Docker Desktop is running.')
    return 0


def cmd_limits():
    total_mb, avail_mb, cores = get_host_resources()
    try:
        lim = calculate_host_limits(total_mb, avail_mb, cores)
    except ValueError as exc:
        print(f'[ERROR] {exc}', file=sys.stderr)
        return 1

    env = read_env()
    secret = env.get('SECRET_KEY', '')
    if not secret or secret.startswith(('change-me', 'dev-insecure')) or len(secret) < 32:
        secret = secrets.token_urlsafe(48)
    db_pass = env.get('DB_PASSWORD', '')
    if not db_pass or len(db_pass) < 16:
        db_pass = secrets.token_urlsafe(24)

    lan_ips = detect_lan_ips()
    hosts = ['localhost', '127.0.0.1'] + [ip for ip in lan_ips if ip not in ('localhost', '127.0.0.1')]

    write_env({
        'SECRET_KEY': secret,
        'DEBUG': '0',
        'DB_PASSWORD': db_pass,
        'ALLOWED_HOSTS': ','.join(hosts),
        'CSRF_TRUSTED_ORIGINS': env.get('CSRF_TRUSTED_ORIGINS', ''),
        'ALLOW_SQLITE_PRODUCTION': '0',
        'NUM_PROXIES': env.get('NUM_PROXIES', '0'),
        'LOGIN_FAIL_LIMIT': env.get('LOGIN_FAIL_LIMIT', '300'),
        'DRAFT_RATE_LIMIT': env.get('DRAFT_RATE_LIMIT', '60'),
        'SUBMIT_RATE_LIMIT': env.get('SUBMIT_RATE_LIMIT', '20'),
        'HTTPS': env.get('HTTPS', '0'),
        'WEB_CPUS': str(lim['web_cpus']),
        'DB_CPUS': str(lim['db_cpus']),
        'WEB_MEM_LIMIT': f"{lim['web_mem_mb']}m",
        'DB_MEM_LIMIT': f"{lim['db_mem_mb']}m",
        'WEB_THREADS': str(lim['web_threads']),
        'WEB_CONN_LIMIT': str(lim['web_conn_limit']),
    })

    print(
        f"[OK] Host: {cores} CPU cores, {total_mb} MB total RAM, {avail_mb} MB free RAM\n"
        f"     Project caps (<=85% CPU, <=80% free/total RAM): "
        f"web={lim['web_cpus']} CPUs / {lim['web_mem_mb']} MB (threads={lim['web_threads']}), "
        f"db={lim['db_cpus']} CPUs / {lim['db_mem_mb']} MB\n"
        f"     ALLOWED_HOSTS={','.join(hosts)}"
    )
    if os.name == 'nt':
        wslcfg = Path.home() / '.wslconfig'
        if not wslcfg.exists():
            print('[NOTE] Optional: create %USERPROFILE%\\.wslconfig if you also want to cap the WSL2 VM globally.')
    return 0


def cmd_wait_healthy(timeout=90):
    url = 'http://127.0.0.1:8000/api/health'
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                if resp.status == 200 and data.get('ok'):
                    print('[OK] App and PostgreSQL are healthy.')
                    return 0
        except Exception:
            pass
        time.sleep(2)
    print('[ERROR] Timed out waiting for /api/health.', file=sys.stderr)
    return 1


def cmd_ensure_admin():
    check = subprocess.run(
        [
            'docker', 'compose', 'exec', '-T', 'web', 'python', 'manage.py', 'shell', '-c',
            'from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 1)',
        ],
        cwd=ROOT,
    )
    if check.returncode == 0:
        print('[OK] Existing administrator account found.')
        return 0

    print('\nFirst-time setup: create the administrator account for /dashboard/ and /admin/')
    while True:
        username = input('Admin username [admin]: ').strip() or 'admin'
        password = getpass.getpass('Admin password (min 8 chars): ')
        confirm = getpass.getpass('Confirm password: ')
        if len(password) < 8:
            print('Password must be at least 8 characters.')
            continue
        if password != confirm:
            print('Passwords do not match. Try again.')
            continue
        break

    payload = json.dumps({'u': username, 'p': password})
    create = subprocess.run(
        [
            'docker', 'compose', 'exec', '-T', 'web', 'python', 'manage.py', 'shell', '-c',
            'import json,sys; from django.contrib.auth import get_user_model as g; '
            'd=json.loads(sys.stdin.read()); g().objects.create_superuser(d["u"], "", d["p"])',
        ],
        input=payload,
        text=True,
        cwd=ROOT,
    )
    if create.returncode != 0:
        print('[ERROR] Could not create administrator account.', file=sys.stderr)
        return 1
    print(f'[OK] Administrator "{username}" created.')
    return 0


def cmd_summary():
    ips = detect_lan_ips()
    primary = ips[0] if ips else '<HOST-LAN-IP>'
    print('\n================================================')
    print('  Contest Platform is ready for the LAN event!')
    print('================================================')
    print(f'  Student URL   : http://{primary}:8000/')
    if len(ips) > 1:
        print(f'  Other LAN IPs : {", ".join(f"http://{ip}:8000/" for ip in ips[1:])}')
    print('  Admin Panel   : http://localhost:8000/dashboard/')
    print('  Health Check  : http://localhost:8000/api/health')
    print('  Backup Command: backup.bat')
    print('\n  If students cannot reach port 8000, run PowerShell as Admin once:')
    print('    netsh advfirewall firewall add rule name="Contest Platform LAN 8000" '
          'dir=in action=allow protocol=TCP localport=8000 profile=private')
    print('================================================\n')
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['check-docker', 'limits', 'wait-healthy', 'ensure-admin', 'summary'])
    args = parser.parse_args()
    handlers = {
        'check-docker': cmd_check_docker,
        'limits': cmd_limits,
        'wait-healthy': cmd_wait_healthy,
        'ensure-admin': cmd_ensure_admin,
        'summary': cmd_summary,
    }
    return handlers[args.command]()


if __name__ == '__main__':
    raise SystemExit(main())
