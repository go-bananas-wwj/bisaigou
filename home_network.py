"""Use Home Server's working systemd-resolved resolver only in this process.
The server's default port-53 stub can return SERVFAIL. Never change system DNS,
hard-code provider IPs, or disable TLS host verification.
"""

from functools import lru_cache
import ipaddress, os, re, socket, subprocess, time

_original = socket.getaddrinfo


@lru_cache(maxsize=256)
def _resolve(name, bucket):
    result = subprocess.run(
        ["/usr/bin/resolvectl", "query", "-4", name],
        timeout=8,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        return ()
    addrs = []
    for line in result.stdout.splitlines():
        addr = line.partition(" -- ")[0].removeprefix(name + ":").strip().split()
        if not addr:
            continue
        try:
            ip = ipaddress.IPv4Address(addr[0])
        except ValueError:
            continue
        if ip.is_global and str(ip) not in addrs:
            addrs.append(str(ip))
    return tuple(addrs)


def _address(host, port, family=0, type=0, proto=0, flags=0):
    name = host.decode("ascii", "ignore") if isinstance(host, bytes) else host
    if (
        isinstance(name, str)
        and family in (0, socket.AF_INET)
        and not flags & socket.AI_NUMERICHOST
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{1,250}\.[a-zA-Z]{2,63}", name)
    ):
        try:
            ips = _resolve(name, int(time.monotonic() // 120))
        except (OSError, subprocess.SubprocessError):
            ips = ()
        if ips:
            return [
                info
                for ip in ips
                for info in _original(
                    ip, port, socket.AF_INET, type, proto, flags | socket.AI_NUMERICHOST
                )
            ]
    return _original(host, port, family, type, proto, flags)


def configure():
    if os.getenv("BISAIGOU_RESOLVED") == "1":
        socket.getaddrinfo = _address
