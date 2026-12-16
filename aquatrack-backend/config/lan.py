"""Accept only named local hosts and private addresses assigned to this machine."""
from ipaddress import IPv4Address, ip_network
from socket import AF_INET

import psutil

PRIVATE = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


class LocalHosts(list):
    def __iter__(self):
        yield from super().__iter__()
        try:
            interfaces = psutil.net_if_addrs()
        except (OSError, psutil.Error):
            return
        for addresses in interfaces.values():
            for entry in addresses:
                if entry.family == AF_INET and any(IPv4Address(entry.address) in net for net in PRIVATE):
                    yield entry.address


def local_hosts(configured):
    names = ["localhost", "127.0.0.1", "[::1]", "aquatrack.local"]
    for host in configured:
        host = host.lower()
        if host.endswith(".local") and not host.startswith(".") and "*" not in host:
            names.append(host)
    return LocalHosts(dict.fromkeys(names))
