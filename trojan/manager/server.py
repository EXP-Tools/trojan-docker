import asyncio
import hashlib
import hmac
import ipaddress
import logging
import os
import re
import secrets
import signal
import sqlite3
import time
from collections import OrderedDict, deque

from aiohttp import web

from billing import BillingError, VultrBilling
from certificates import RUN, STATE, Certificates, command
from client_config import make_client_config
from connection_history import ConnectionHistory
from geolocation import add_locations, maintain_geolocation
from proxy import BASE, RELAY_PORT, Proxy, stop_process, wait_for_port
from proxy_users import DEFAULT_USER, ProxyUsers
from resources import HostResources
from storage import GatewayStorage, logged_process

COOKIE = "trojan_admin"
SESSION_LIFETIME = 12 * 60 * 60
NGINX = ("nginx", "-c", str(BASE / "nginx.conf"))
# Docker's private IPv6 addresses need the same label as public IPv6 destinations.
IPV6_ADDRESS_LABELS = """\
label ::1/128 0
label ::/0 1
label 2002::/16 2
label ::/96 3
label ::ffff:0:0/96 4
label fec0::/10 5
label fc00::/7 1
label 2001:0::/32 7
"""
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).digest()


class Admin:
    def __init__(self, username, password, proxy, certificates, reload_services, public_port, storage):
        self.username = digest(username)
        self.password = digest(password)
        self.proxy = proxy
        self.certificates = certificates
        self.reload_services = reload_services
        self.public_port = public_port
        self.storage = storage
        self.resources = HostResources(STATE)
        self.billing = VultrBilling(STATE / "vultr-billing.json")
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
            web.get("/api/connections/history", self.connection_history),
            web.get("/api/proxy/users", self.proxy_users),
            web.post("/api/proxy/users", self.create_proxy_user),
            web.post("/api/proxy/users/{id}/{action:freeze|unfreeze|delete}", self.change_proxy_user),
            web.post("/api/proxy/{action:start|stop|restart}", self.control),
            web.post("/api/proxy/families/{family:4|6}", self.control_family),
            web.post("/api/certificates/refresh", self.refresh),
            web.post("/api/client-config", self.client_config),
            web.post("/api/traffic/clear", self.clear),
            web.post("/api/storage/cleanup", self.cleanup_storage),
            web.post(r"/api/connections/{id:\d+}/disconnect", self.disconnect),
            web.post(r"/api/connections/{action:block|unblock}", self.block),
            web.post("/api/probes", self.probes),
            web.post("/api/probes/domain", self.probe_domain),
            web.get("/api/billing/vultr", self.billing_status),
            web.post("/api/billing/vultr/refresh", self.billing_status),
            web.post("/api/billing/vultr", self.save_billing),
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

    async def billing_status(self, request):
        data = await self.billing.status(force=request.method == "POST")
        return web.json_response(data, headers={"Cache-Control": "no-store"})

    async def save_billing(self, request):
        try:
            data = await self.billing.save((await self.payload(request)).get("api_key"))
        except ValueError as error:
            return self.error(str(error), 400)
        except BillingError as error:
            return self.error(str(error), 502)
        except OSError:
            logging.warning("Could not save Vultr billing configuration")
            return self.error("无法保存 API Key，请检查状态卷权限。", 500)
        return web.json_response(data, headers={"Cache-Control": "no-store"})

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
            "storage": self.storage.status(),
            "resources": self.resources.status(),
            **self.proxy.status(),
        })

    async def control(self, request):
        try:
            await self.proxy.change(request.match_info["action"])
        except (OSError, RuntimeError, TimeoutError):
            return self.error("代理进程操作失败，请查看容器日志", 503)
        return web.json_response({"online": self.proxy.online})

    async def connection_history(self, request):
        page = request.query.get("page", "1")
        if not page.isascii() or not page.isdecimal() or len(page) > 8 or int(page) < 1:
            return self.error("请输入有效页码。", 400)
        try:
            result = self.proxy.connection_history.page(int(page))
            for item in result["items"]:
                address = ipaddress.ip_address(item["ip"])
                item["blocked"] = any(address in network for network in self.proxy.blocked)
            if result["items"]:
                add_locations(result["items"])
            return web.json_response(result)
        except sqlite3.Error as error:
            logging.warning("Could not load connection history: %s", error)
            return self.error("无法读取接入历史，请检查状态卷。", 503)

    async def control_family(self, request):
        enabled = (await self.payload(request)).get("enabled")
        if not isinstance(enabled, bool):
            return self.error("请选择启用或关闭", 400)
        try:
            self.proxy.change_family(int(request.match_info["family"]), enabled)
        except OSError:
            return self.error("无法保存代理接入设置，请检查状态卷", 503)
        return web.json_response({"ok": True})

    async def refresh(self, request):
        if not self.certificates.request(
            self.reload_services, force=self.certificates.mode == "letsencrypt"
        ):
            return self.error("已有证书任务正在运行", 409)
        return web.json_response({"ok": True}, status=202)

    async def proxy_users(self, request):
        return web.json_response({"users": self.proxy.users.public()}, headers={"Cache-Control": "no-store"})

    async def create_proxy_user(self, request):
        data = await self.payload(request)
        password = data.get("password", "")
        try:
            if (not isinstance(password, str) or len(password.encode()) > 1024
                    or any(ch in password for ch in "\r\n\0") or (password and not password.strip())):
                raise ValueError
        except ValueError:
            return self.error("请输入有效的单行密码，最长 1024 字节", 400)
        if password and hmac.compare_digest(self.password, digest(password)):
            return self.error("代理密码与 Web 密码必须不同", 400)
        return await self.update_proxy_users(self.proxy.users.add, (data.get("name"), password), 201)

    async def change_proxy_user(self, request):
        return await self.update_proxy_users(self.proxy.users.change,
                                             (request.match_info["id"], request.match_info["action"]), 200)

    async def update_proxy_users(self, change, value, status):
        try:
            result = await self.proxy.update_users(change, value)
        except ValueError as error:
            return self.error(str(error), 400)
        except KeyError:
            return self.error("代理用户不存在或已撤销", 404)
        except (OSError, RuntimeError, TimeoutError) as error:
            logging.warning("Could not apply proxy user changes: %s", error)
            return self.error("无法更新代理用户，请检查代理状态和状态卷", 503)
        return web.json_response(result, status=status, headers={"Cache-Control": "no-store"})

    async def client_config(self, request):
        data = await self.payload(request)
        client = data.get("client")
        address = data.get("address")
        if client not in ("shadowrocket", "v2rayn", "linux", "windows"):
            return self.error("请选择支持的客户端", 400)
        if address not in self.certificates.status()["identifiers"]:
            return self.error("请选择已配置的服务器地址", 400)
        key = data.get("user", DEFAULT_USER)
        if not isinstance(key, str):
            return self.error("请选择代理用户", 400)
        async with self.proxy.lock:
            user = self.proxy.users.active().get(key)
            if user is None:
                return self.error("代理用户不存在或已冻结", 404)
            config = make_client_config(client, address, self.public_port, user["password"], user["name"])
        return web.json_response(config, headers={"Cache-Control": "no-store"})

    async def clear(self, request):
        self.proxy.clear()
        return web.json_response({"ok": True})

    async def cleanup_storage(self, request):
        try:
            self.storage.cleanup(force=True)
        except OSError as error:
            logging.warning("Manual storage cleanup failed: %s", error)
            return self.error("无法清理日志，请检查状态卷。", 503)
        return web.json_response(self.storage.status())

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

    def probe_unavailable(self):
        if not self.proxy.online:
            return self.error("请先启动代理", 409)
        if not self.proxy.families:
            return self.error("请至少启用一种代理接入协议", 409)
        if not self.proxy.users.active():
            return self.error("请先新增一个代理用户", 409)
        if self.proxy.probes_busy:
            return self.error("已有连通性测试正在运行，请稍后再试", 409)
        return None

    async def probes(self, request):
        error = self.probe_unavailable()
        if error is not None:
            return error
        self.proxy.request_probes()
        return web.json_response({"ok": True}, status=202)

    async def probe_domain(self, request):
        value = (await self.payload(request)).get("domain")
        error_message = "请输入公网域名，例如 example.com。"
        if not isinstance(value, str) or len(value) > 254:
            return self.error(error_message, 400)
        try:
            domain = value.strip().encode("idna").decode("ascii").lower().removesuffix(".")
        except UnicodeError:
            return self.error(error_message, 400)
        labels = domain.split(".")
        if (len(domain) > 253 or len(labels) < 2 or not all(DNS_LABEL.fullmatch(label) for label in labels)
                or not labels[-1][0].isalpha()):
            return self.error(error_message, 400)
        error = self.probe_unavailable()
        if error is not None:
            return error
        try:
            result = await self.proxy.request_domain_probe(domain)
        except ValueError as error:
            return self.error(str(error), 400)
        except (OSError, RuntimeError, TimeoutError) as error:
            logging.warning("Could not run the domain connectivity check: %s", error)
            return self.error("无法运行连通性测试，请查看容器日志。", 503)
        return web.json_response(result)


async def automatic_certificates(certificates, reload_services):
    while True:
        certificate = certificates.status()
        if (certificate["source"] != "letsencrypt"
                or certificate["expires"] - time.time() <= certificates.renew_window):
            certificates.request(reload_services)
        await asyncio.sleep(12 * 3600)


def published_port(name, default):
    value = os.environ.get(name, default).rsplit(":", 1)[-1]
    if not re.fullmatch(r"[0-9]{1,5}", value) or not 1 <= int(value) <= 65535:
        raise SystemExit(f"{name} 必须指定一个有效端口")
    return int(value)


def write_admin_redirect(identifiers, port):
    hosts = [f"[{value}]" if ":" in value else value for value in identifiers]
    suffix = "" if port == 443 else f":{port}"
    # Build redirect targets from the configured certificate names, not an arbitrary Host header.
    lines = ["map $host $admin_redirect_origin {", f"    default https://{hosts[0]}{suffix};"]
    lines.extend(f"    {host} https://{host}{suffix};" for host in hosts)
    lines.append("}")
    (RUN / "admin-redirect.conf").write_text("\n".join(lines) + "\n", encoding="utf-8")


async def main(storage):
    domain = os.environ.get("DOMAIN", "").strip().lower()
    if domain and (len(domain) > 253 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain
    )):
        raise SystemExit("DOMAIN 必须是 DNS 域名")
    mode = os.environ.get("CERT_MODE", "letsencrypt")
    email = os.environ.get("ACME_EMAIL", "").strip()
    if mode not in {"manual", "letsencrypt"}:
        raise SystemExit("请选择有效的 CERT_MODE")
    addresses = []
    if not domain:
        for family in (4, 6):
            name = f"PUBLIC_IPV{family}"
            value = os.environ.get(name, "").strip()
            if not value:
                continue
            try:
                address = ipaddress.ip_address(value)
            except ValueError:
                raise SystemExit(f"{name} 必须是有效的 IPv{family} 地址")
            if address.version != family or "%" in value or address.is_multicast or address.is_unspecified:
                raise SystemExit(f"{name} 必须是有效的 IPv{family} 单播地址")
            if mode == "letsencrypt" and not address.is_global:
                raise SystemExit(f"{name} 自动签发需要公网 IP 地址")
            addresses.append(str(address))
        if not addresses:
            raise SystemExit("请配置 DOMAIN、PUBLIC_IPV4 或 PUBLIC_IPV6")
    preference = os.environ.get("PREFER_IPV6", "").strip()
    if preference not in {"", "0", "1"}:
        raise SystemExit("PREFER_IPV6 可设为 1、0 或留空")
    if preference == "1" or (not preference and len(addresses) == 1 and ":" in addresses[0]):
        (RUN / "gai.conf").write_text(IPV6_ADDRESS_LABELS, encoding="utf-8")
    profile_name = os.environ.pop("PROXY_USERNAME", "").strip() or "proxy"
    proxy_password = os.environ.pop("PROXY_PASSWORD", "")
    admin_username = os.environ.pop("ADMIN_USERNAME", "")
    admin_password = os.environ.pop("ADMIN_PASSWORD", "")
    if not admin_username.strip() or not admin_password or len(admin_password.encode()) > 1024:
        raise SystemExit("请填写 Web 用户名和有效的 Web 密码")
    users_path = STATE / "proxy-users.json"
    if proxy_password and not users_path.exists():
        if len(proxy_password.encode()) > 1024:
            raise SystemExit("旧代理密码不能超过 1024 字节")
        if hmac.compare_digest(digest(proxy_password), digest(admin_password)):
            raise SystemExit("代理密码与 Web 密码必须不同")
    public_port = published_port("PROXY_PORT", "443")
    admin_port = published_port("ADMIN_PORT", "8443")
    write_admin_redirect([domain] if domain else addresses, admin_port)

    certificates = Certificates(domain, mode, email, addresses)
    await certificates.initialize()
    users = ProxyUsers(users_path, profile_name, proxy_password)
    admin_digest = digest(admin_password)
    if any(hmac.compare_digest(digest(user["password"]), admin_digest) for user in users.saved.values()):
        raise SystemExit("代理密码与 Web 密码必须不同")
    history = ConnectionHistory(STATE / "established-connections.sqlite3")
    proxy = Proxy(certificates.client_name, users, history)

    async def reload_services():
        await command(*NGINX, "-t")
        await proxy.reload()
        await command(*NGINX, "-s", "reload")

    nginx = await logged_process(*NGINX, "-g", "daemon off;")
    relay = None
    runner = None
    tasks = []
    try:
        await wait_for_port(8443, nginx)
        if proxy.desired:
            await proxy.start()
        relay = await asyncio.start_server(proxy.relay, ["0.0.0.0", "::"], RELAY_PORT)
        admin = Admin(admin_username, admin_password, proxy, certificates, reload_services,
                      public_port, storage)
        runner = web.AppRunner(admin.app, access_log=None, shutdown_timeout=8)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 9000).start()

        loop = asyncio.get_running_loop()
        stopping = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stopping.set)
        loop.add_signal_handler(signal.SIGUSR1, certificates.request, reload_services)
        tasks = [asyncio.create_task(stopping.wait()), asyncio.create_task(nginx.wait()),
                 asyncio.create_task(proxy.monitor()), asyncio.create_task(storage.maintain()),
                 asyncio.create_task(history.maintain()), asyncio.create_task(maintain_geolocation())]
        if mode == "letsencrypt":
            tasks.append(asyncio.create_task(automatic_certificates(certificates, reload_services)))
        logging.info("Gateway ready on %s (certificate: %s)", certificates.client_name,
                     certificates.current["source"])
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if not stopping.is_set():
            raise RuntimeError("网关子进程提前结束")
    finally:
        if certificates.task is not None:
            tasks.append(certificates.task)
        for task in (proxy.probe_task, proxy.domain_probe_task):
            if task is not None:
                tasks.append(task)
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
        history.close()


if __name__ == "__main__":
    os.umask(0o077)
    storage = GatewayStorage(STATE / "logs")
    logging.basicConfig(handlers=[storage.handler], level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main(storage))
    except SystemExit as error:
        logging.error("%s", error)
        raise
    except Exception:
        logging.exception("Gateway failed")
        raise
