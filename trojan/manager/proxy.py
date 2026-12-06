import asyncio
import ipaddress
import itertools
import json
import logging
import socket
import time
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from certificates import RUN, STATE, TLS, command
from proxy_users import write_private_json
from storage import logged_process

BASE = Path("/opt/gateway")
TROJAN_SERVER = "trojan-gateway"
SERVER_PORT = 1443
RELAY_PORT = 4443
SOCKS_PORT = 1080
PEER_METADATA_SIZE = 24
ESTABLISHED_EVENT_SIZE = PEER_METADATA_SIZE + 1
NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")
SITES = {
    "Google": "https://www.google.com/generate_204",
    "GitHub": "https://github.com/",
    "ChatGPT": "https://chatgpt.com/",
    "Claude": "https://claude.ai/",
    "Instagram": "https://www.instagram.com/",
    "YouTube": "https://www.youtube.com/",
    "Netflix": "https://www.netflix.com/",
}


async def stop_process(process):
    if process is None or process.returncode is not None:
        return
    try:
        process.terminate()
    except ProcessLookupError:
        await process.wait()
        return
    try:
        await asyncio.wait_for(process.wait(), 5)
    except TimeoutError:
        if process.returncode is None:
            process.kill()
        await process.wait()


async def wait_for_port(port, process):
    for _ in range(40):
        if process.returncode is not None:
            break
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            await writer.wait_closed()
            return
        except OSError:
            await asyncio.sleep(0.1)
    raise RuntimeError(f"进程未能监听端口 {port}")


async def public_probe_addresses(domain):
    try:
        records = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            domain + ".", 443, type=socket.SOCK_STREAM,
        ), 4)
    except socket.gaierror as error:
        raise ValueError("无法解析该域名。") from error
    except TimeoutError as error:
        raise ValueError("域名解析超时。") from error

    addresses = []
    for family, _, _, _, sockaddr in records:
        if family not in (socket.AF_INET, socket.AF_INET6):
            continue
        address = ipaddress.ip_address(sockaddr[0])
        if isinstance(address, ipaddress.IPv6Address):
            if address.scope_id or address.sixtofour or address.teredo:
                continue
            address = address.ipv4_mapped or address
        eligibility = ipaddress.IPv4Address(int(address) & 0xffffffff) if address in NAT64_WELL_KNOWN else address
        if eligibility.is_global and not eligibility.is_multicast and not eligibility.is_reserved and address not in addresses:
            addresses.append(address)
    if not addresses:
        raise ValueError("该域名没有可测试的公网地址。")
    first = addresses[0]
    alternate = next((address for address in addresses[1:] if address.version != first.version), None)
    return [first, alternate] if alternate is not None else addresses[:2]


class Proxy:
    def __init__(self, domain, users, connection_history):
        self.domain = domain
        self.users = users
        self.connection_history = connection_history
        self.process = None
        self.disabled = STATE / "proxy-disabled"
        self.desired = not self.disabled.exists()
        self.family_path = STATE / "proxy-families.json"
        self.families = set(json.loads(self.family_path.read_text())) if self.family_path.exists() else {4, 6}
        self.lock = asyncio.Lock()
        self.probe_task = None
        self.domain_probe_task = None
        self.probe_results = {}
        self.probe_error = None
        self.sessions = {}
        self.ids = itertools.count(1)
        self.block_path = STATE / "blocked.json"
        saved = json.loads(self.block_path.read_text()) if self.block_path.exists() else []
        self.blocked = {ipaddress.ip_network(value) for value in saved}
        self.clear()
        self.server_config = json.loads((BASE / "server.json").read_text())
        self.config = RUN / "server.json"
        self.write_config(self.users.saved)

    def write_config(self, saved):
        active = self.users.active(saved)
        passwords = [user["password"] for user in active.values()]
        write_private_json(self.config, {**self.server_config, "password": passwords})
        self.connection_accounts = tuple((key, user["name"]) for key, user in active.items())

    @property
    def online(self):
        return self.process is not None and self.process.returncode is None

    async def start(self):
        if self.online:
            return
        consume = partial(self.established_connections, accounts=self.connection_accounts)
        self.process = await logged_process(TROJAN_SERVER, "-c", self.config, consume_stdout=consume)
        try:
            await wait_for_port(SERVER_PORT, self.process)
        except (RuntimeError, OSError):
            await stop_process(self.process)
            raise

    async def change(self, action):
        async with self.lock:
            if action == "stop":
                self.disabled.touch()
            else:
                self.disabled.unlink(missing_ok=True)
            self.desired = action != "stop"
            if action in {"stop", "restart"}:
                self.disconnect_all()
                await stop_process(self.process)
            if self.desired:
                await self.start()

    async def reload(self):
        async with self.lock:
            if self.desired:
                await command(TROJAN_SERVER, "-t", "-c", self.config)
                await self.restart()

    async def restart(self):
        self.disconnect_all()
        await stop_process(self.process)
        await self.start()

    async def update_users(self, change, value):
        async with self.lock:
            previous = self.users.saved
            candidate, key = change(value)
            if self.users.active(candidate) == self.users.active(previous):
                self.users.save(candidate)
                return {"id": key, "users": self.users.public()}
            self.write_config(candidate)
            restarting = False
            try:
                await command(TROJAN_SERVER, "-t", "-c", self.config)
                if self.desired:
                    restarting = True
                    await self.restart()
                self.users.save(candidate)
            except (OSError, RuntimeError, TimeoutError, asyncio.CancelledError):
                self.write_config(previous)
                if restarting:
                    await self.restart()
                raise
            return {"id": key, "users": self.users.public()}

    async def monitor(self):
        while True:
            await asyncio.sleep(5)
            async with self.lock:
                if self.desired and not self.online:
                    try:
                        await self.start()
                    except (OSError, RuntimeError) as error:
                        logging.warning("Trojan restart failed: %s", error)

    def clear(self):
        self.total = {"up": 0, "down": 0}
        self.minutes = {}
        self.since = time.time()
        for session in self.sessions.values():
            session["up"] = session["down"] = 0

    def disconnected(self, session_id):
        session = self.sessions.get(session_id)
        if session is not None:
            session["task"].cancel()

    def disconnect_all(self):
        for session_id in self.sessions:
            self.disconnected(session_id)

    def change_family(self, family, enabled):
        updated = self.families | {family} if enabled else self.families - {family}
        pending = self.family_path.with_suffix(".tmp")
        pending.write_text(json.dumps(sorted(updated)), encoding="utf-8")
        pending.replace(self.family_path)
        self.families = updated
        if not enabled:
            for session_id, session in self.sessions.items():
                if session["family"] == family:
                    self.disconnected(session_id)

    def change_block(self, value, block):
        network = ipaddress.ip_network(value.strip(), strict=False)
        updated = self.blocked.copy()
        if block:
            if len(updated) >= 256 and network not in updated:
                raise ValueError("封禁列表已达 256 条")
            updated.add(network)
        else:
            updated.discard(network)
        pending = self.block_path.with_suffix(".tmp")
        pending.write_text(json.dumps(sorted(map(str, updated))), encoding="utf-8")
        pending.replace(self.block_path)
        self.blocked = updated
        if block:
            for session_id, session in self.sessions.items():
                if ipaddress.ip_address(session["ip"]) in network:
                    self.disconnected(session_id)

    def count(self, session, direction, size):
        minute = int(time.time() // 60)
        if minute not in self.minutes:
            self.minutes = {key: value for key, value in self.minutes.items()
                            if minute - 59 <= key <= minute}
        bucket = self.minutes.setdefault(minute, {"up": 0, "down": 0})
        for counter in (session, self.total, bucket):
            counter[direction] += size

    def status(self):
        minute = int(time.time() // 60)
        return {
            "online": self.online,
            "desired": self.desired,
            "families": {family: family in self.families for family in (4, 6)},
            "traffic": self.total,
            "since": self.since,
            "history": [self.minutes.get(key, {"up": 0, "down": 0})
                        for key in range(minute - 59, minute + 1)],
            "sessions": [{key: value for key, value in session.items() if key not in {"task", "established"}}
                         for session in self.sessions.values() if session.get("established")],
            "blocked": sorted(map(str, self.blocked)),
            "probes": {
                "running": self.probes_running,
                "busy": self.probes_busy,
                "results": list(self.probe_results.values()),
                "error": self.probe_error,
            },
        }

    async def established_connections(self, reader, accounts):
        while True:
            try:
                event = await reader.readexactly(ESTABLISHED_EVENT_SIZE)
            except asyncio.IncompleteReadError:
                return
            session_id = int.from_bytes(event[:8], "big")
            ipv6 = ipaddress.IPv6Address(event[8:PEER_METADATA_SIZE])
            address = ipv6.ipv4_mapped or ipv6
            if address.is_loopback:
                continue
            session = self.sessions.get(session_id)
            if session is not None:
                session["established"] = True
            # The slot identifies the password's position in this process's config.
            slot = event[-1]
            account_id, name = accounts[slot - 1] if 0 < slot <= len(accounts) else ("", None)
            self.connection_history.record(address, account_id, name)

    async def relay(self, reader, writer):
        ip = writer.get_extra_info("peername")[0]
        address = ipaddress.ip_address(ip)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        if (not self.online or address.version not in self.families or len(self.sessions) >= 512
                or any(address in network for network in self.blocked)):
            writer.close()
            return
        session_id = next(self.ids)
        session = {"id": session_id, "ip": str(address), "family": address.version, "at": time.time(),
                   "up": 0, "down": 0, "task": asyncio.current_task()}
        self.sessions[session_id] = session
        upstream = None
        tasks = []

        async def copy(source, target, direction):
            while data := await source.read(65536):
                target.write(data)
                await target.drain()
                self.count(session, direction, len(data))
            target.write_eof()

        try:
            incoming, upstream = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", SERVER_PORT), 3
            )
            # Only the local relay adds the session ID and IPv6 or IPv4-mapped peer address.
            peer = b"\0" * 10 + b"\xff\xff" + address.packed if address.version == 4 else address.packed
            upstream.write(session_id.to_bytes(8, "big") + peer)
            await upstream.drain()
            tasks = [asyncio.create_task(copy(reader, upstream, "up")),
                     asyncio.create_task(copy(incoming, writer, "down"))]
            await asyncio.gather(*tasks)
        except (OSError, TimeoutError):
            pass
        finally:
            self.sessions.pop(session_id, None)
            writer.close()
            if upstream is not None:
                upstream.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def probes_running(self):
        return self.probe_task is not None and not self.probe_task.done()

    @property
    def probes_busy(self):
        return self.probes_running or (self.domain_probe_task is not None and not self.domain_probe_task.done())

    def request_probes(self):
        self.probe_results.clear()
        self.probe_error = None
        self.probe_task = asyncio.create_task(self.probes())

    def request_domain_probe(self, domain):
        self.domain_probe_task = asyncio.create_task(self.domain_probe(domain))
        return self.domain_probe_task

    @asynccontextmanager
    async def probe_client(self):
        user = next(iter(self.users.active().values()), None)
        if user is None:
            raise RuntimeError("请先新增一个代理用户")
        ca = RUN / "probe-ca.pem"
        path = RUN / "client.json"
        process = None
        try:
            ca.write_bytes(Path("/etc/ssl/certs/ca-certificates.crt").read_bytes()
                           + b"\n" + (TLS / "fullchain.pem").read_bytes())
            config = {
                "run_type": "client",
                "local_addr": "127.0.0.1", "local_port": SOCKS_PORT,
                "remote_addr": "127.0.0.1" if 4 in self.families else "::1",
                "remote_port": RELAY_PORT,
                "password": [user["password"]], "log_level": 2,
                "ssl": {
                    "verify": True, "verify_hostname": True, "sni": self.domain,
                    "cert": str(ca), "alpn": ["http/1.1"],
                },
            }
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            path.chmod(0o600)
            process = await logged_process("trojan", "-c", path)
            await wait_for_port(SOCKS_PORT, process)
            yield
        finally:
            await stop_process(process)
            path.unlink(missing_ok=True)
            ca.unlink(missing_ok=True)

    async def probes(self):
        concurrency = asyncio.Semaphore(3)

        async def check(name, url):
            async with concurrency:
                self.probe_results[name] = await self.probe(name, url)

        try:
            async with self.probe_client():
                await asyncio.gather(*(check(name, url) for name, url in SITES.items()))
        except (OSError, RuntimeError, TimeoutError) as error:
            logging.warning("Could not run the connectivity checks: %s", error)
            self.probe_error = "无法运行连通性测试，请查看容器日志。"

    async def domain_probe(self, domain):
        addresses = await public_probe_addresses(domain)
        async with self.probe_client():
            return await self.probe(domain, f"https://{domain}/", addresses)

    async def probe(self, name, url, addresses=None):
        start = time.monotonic()
        code = 0
        for address in addresses or (None,):
            connect = []
            limit = 22
            if address is not None:
                # Pin the checked destination without changing the HTTPS host or SNI.
                peer = f"[{address}]" if address.version == 6 else str(address)
                connect = ["--connect-to", f"::{peer}:443"]
                limit = 7
            try:
                code = int(await command(
                    "curl", "--disable", "--silent", "--show-error", "--output", "/dev/null",
                    "--connect-timeout", str(min(15, limit)), "--max-time", str(limit),
                    "--noproxy", "", "--socks5-hostname", f"127.0.0.1:{SOCKS_PORT}",
                    *connect, "--write-out", "%{http_code}", url, timeout=limit + 1,
                ))
            except (OSError, RuntimeError, TimeoutError, ValueError):
                continue
            if code:
                break
        return {"name": name, "code": code, "ok": 200 <= code < 400,
                "ms": round((time.monotonic() - start) * 1000)}
