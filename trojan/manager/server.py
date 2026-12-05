import asyncio
import hashlib
import hmac
import logging
import os
import re
import secrets
import signal
import time
from collections import OrderedDict, deque

from aiohttp import web

from certificates import Certificates, command
from proxy import BASE, RELAY_PORT, Proxy, stop_process, wait_for_port

COOKIE = "trojan_admin"
SESSION_LIFETIME = 12 * 60 * 60
NGINX = ("nginx", "-c", str(BASE / "nginx.conf"))


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).digest()


class Admin:
    def __init__(self, username, password, proxy, certificates, reload_services):
        self.username = digest(username)
        self.password = digest(password)
        self.proxy = proxy
        self.certificates = certificates
        self.reload_services = reload_services
        self.sessions = {}
        self.failures = OrderedDict()
        self.global_failures = deque()
        self.app = web.Application(client_max_size=16384, middlewares=[self.auth])
        self.app.add_routes([
            web.get("/health", self.health),
            web.post("/api/login", self.login),
            web.get("/api/session", self.session),
            web.post("/api/logout", self.logout),
            web.get("/api/status", self.status),
            web.post("/api/proxy/{action:start|stop|restart}", self.control),
            web.post("/api/certificates/refresh", self.refresh),
            web.post("/api/traffic/clear", self.clear),
            web.post(r"/api/connections/{id:\d+}/disconnect", self.disconnect),
            web.post(r"/api/connections/{action:block|unblock}", self.block),
            web.post("/api/probes", self.probes),
        ])

    @staticmethod
    def error(message, status):
        return web.json_response({"error": message}, status=status)

    @web.middleware
    async def auth(self, request, handler):
        if request.path in {"/health", "/api/login"}:
            return await handler(request)
        session = self.sessions.get(request.cookies.get(COOKIE))
        if session is None or session["expires"] <= time.monotonic():
            return self.error("请先登录", 401)
        if request.method != "GET" and not hmac.compare_digest(
            request.headers.get("X-CSRF-Token", "").encode("utf-8"), session["csrf"].encode()
        ):
            return self.error("请求校验失败，请刷新页面后重试", 403)
        request["session"] = session
        return await handler(request)

    async def payload(self, request):
        if request.content_type == "application/json":
            try:
                data = await request.json()
                if isinstance(data, dict):
                    return data
            except (ValueError, UnicodeError):
                pass
        return {}

    async def health(self, request):
        return web.Response(text="ok\n")

    async def login(self, request):
        now = time.monotonic()
        ip = request.headers.get("X-Real-IP", request.remote)
        while self.global_failures and self.global_failures[0] <= now - 60:
            self.global_failures.popleft()
        count, expiry = self.failures.get(ip, (0, 0))
        if len(self.global_failures) >= 40 or (count >= 8 and expiry > now):
            return self.error("登录失败次数过多，请稍后再试", 429)
        data = await self.payload(request)
        username, password = data.get("username"), data.get("password")
        try:
            correct = (
                isinstance(username, str) and isinstance(password, str)
                and (hmac.compare_digest(self.username, digest(username))
                     & hmac.compare_digest(self.password, digest(password)))
            )
        except UnicodeError:
            correct = False
        if not correct:
            self.global_failures.append(now)
            self.failures[ip] = (count + 1, expiry) if expiry > now else (1, now + 600)
            self.failures.move_to_end(ip)
            if len(self.failures) > 1024:
                self.failures.popitem(last=False)
            return self.error("账号或密码有误", 401)
        self.failures.pop(ip, None)
        self.sessions = {key: value for key, value in self.sessions.items() if value["expires"] > now}
        self.sessions.pop(request.cookies.get(COOKIE), None)
        if len(self.sessions) >= 128:
            self.sessions.pop(next(iter(self.sessions)))
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.sessions[token] = {"csrf": csrf, "expires": now + SESSION_LIFETIME}
        response = web.json_response({"csrf": csrf})
        response.set_cookie(COOKIE, token, max_age=SESSION_LIFETIME, secure=True,
                            httponly=True, samesite="Strict", path="/")
        return response

    async def session(self, request):
        return web.json_response({"csrf": request["session"]["csrf"]})

    async def logout(self, request):
        self.sessions.pop(request.cookies.get(COOKIE), None)
        response = web.json_response({"ok": True})
        response.set_cookie(COOKIE, "", max_age=0, path="/", secure=True,
                            httponly=True, samesite="Strict")
        return response

    async def status(self, request):
        return web.json_response({
            "domain": self.certificates.domain,
            "certificate": self.certificates.status(),
            **self.proxy.status(),
        })

    async def control(self, request):
        try:
            await self.proxy.change(request.match_info["action"])
        except (OSError, RuntimeError, TimeoutError):
            return self.error("代理进程操作失败，请查看容器日志", 503)
        return web.json_response({"online": self.proxy.online})

    async def refresh(self, request):
        if not self.certificates.request(self.reload_services):
            return self.error("已有证书任务正在运行", 409)
        return web.json_response({"ok": True}, status=202)

    async def clear(self, request):
        self.proxy.clear()
        return web.json_response({"ok": True})

    async def disconnect(self, request):
        self.proxy.disconnected(int(request.match_info["id"]))
        return web.json_response({"ok": True})

    async def block(self, request):
        value = (await self.payload(request)).get("network")
        if not isinstance(value, str) or len(value) > 100:
            return self.error("请输入 IP 地址或 CIDR 网段", 400)
        try:
            self.proxy.change_block(value, request.match_info["action"] == "block")
        except ValueError:
            return self.error("IP 地址或网段无效，或封禁列表已达 256 条", 400)
        except OSError:
            return self.error("无法保存封禁规则，请检查状态卷", 503)
        return web.json_response({"ok": True})

    async def probes(self, request):
        if not self.proxy.online:
            return self.error("请先启动代理", 409)
        if self.proxy.probes_running:
            return self.error("已有一组连通性测试正在运行", 409)
        self.proxy.request_probes()
        return web.json_response({"ok": True}, status=202)


async def automatic_certificates(certificates, reload_services):
    while True:
        certificate = certificates.status()
        if (certificate["source"] != "letsencrypt"
                or certificate["expires"] - time.time() <= 30 * 86400):
            certificates.request(reload_services)
        await asyncio.sleep(12 * 3600)


async def main():
    os.umask(0o077)
    domain = os.environ["DOMAIN"].strip().lower()
    if len(domain) > 253 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain
    ):
        raise SystemExit("DOMAIN 必须是 DNS 域名")
    mode = os.environ.get("CERT_MODE", "letsencrypt")
    email = os.environ.get("ACME_EMAIL", "").strip()
    if mode not in {"manual", "letsencrypt"} or (mode == "letsencrypt" and not email):
        raise SystemExit("请选择有效的 CERT_MODE。自动签发需要设置 ACME_EMAIL。")
    username = os.environ.pop("PROXY_USERNAME")
    password = os.environ.pop("PROXY_PASSWORD")
    if not username or not password or len(password.encode()) > 1024:
        raise SystemExit("请填写用户名和有效的代理密码")

    certificates = Certificates(domain, mode, email)
    await certificates.initialize()
    proxy = Proxy(domain, password)

    async def reload_services():
        await command(*NGINX, "-t")
        await proxy.reload()
        await command(*NGINX, "-s", "reload")

    nginx = await asyncio.create_subprocess_exec(*NGINX, "-g", "daemon off;")
    relay = None
    runner = None
    tasks = []
    try:
        await wait_for_port(8443, nginx)
        if proxy.desired:
            await proxy.start()
        relay = await asyncio.start_server(proxy.relay, "0.0.0.0", RELAY_PORT)
        admin = Admin(username, password, proxy, certificates, reload_services)
        runner = web.AppRunner(admin.app, access_log=None, shutdown_timeout=8)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 9000).start()

        loop = asyncio.get_running_loop()
        stopping = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stopping.set)
        loop.add_signal_handler(signal.SIGUSR1, certificates.request, reload_services)
        tasks = [asyncio.create_task(stopping.wait()), asyncio.create_task(nginx.wait()),
                 asyncio.create_task(proxy.monitor())]
        if mode == "letsencrypt":
            tasks.append(asyncio.create_task(automatic_certificates(certificates, reload_services)))
        logging.info("Gateway ready on %s (certificate: %s)", domain, certificates.current["source"])
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if not stopping.is_set():
            raise RuntimeError("网关子进程提前结束")
    finally:
        if certificates.task is not None:
            tasks.append(certificates.task)
        if proxy.probe_task is not None:
            tasks.append(proxy.probe_task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if relay is not None:
            relay.close()
            await relay.wait_closed()
        if runner is not None:
            await runner.cleanup()
        proxy.disconnect_all()
        await stop_process(proxy.process)
        await stop_process(nginx)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(main())
