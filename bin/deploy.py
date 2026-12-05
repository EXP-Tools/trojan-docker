#!/usr/bin/env python3
"""Configure and start the gateway on a Linux host with Docker Compose."""

from getpass import getpass
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
COMPOSE = ["docker", "compose", "--env-file", ".env"]
CONFIG_KEYS = (
    "COMPOSE_FILE", "DOMAIN", "PUBLIC_IPV4", "PUBLIC_IPV6", "CERT_MODE", "ACME_EMAIL",
    "PREFER_IPV6", "DNS64_PRIMARY", "DNS64_SECONDARY", "HTTP_PORT", "PROXY_PORT", "ADMIN_PORT",
    "PROXY_USERNAME", "PROXY_PASSWORD", "ADMIN_USERNAME", "ADMIN_PASSWORD",
)


def ask(label, default="", valid=lambda value: True):
    prompt = f"{label} [{default}]：" if default else f"{label}："
    while True:
        value = input(prompt).strip() or default
        if valid(value):
            return value
        print("输入无效，请重新填写。")


def public_address(version, certificate_mode):
    def valid(value):
        if not value:
            return True
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return False
        return (address.version == version and "%" not in value
                and not address.is_multicast and not address.is_unspecified
                and (certificate_mode == "manual" or address.is_global))

    return ask(f"公网 IPv{version}（留空跳过）", valid=valid)


def password(label):
    while True:
        value = getpass(f"{label}（回车随机生成）：")
        if not value:
            return secrets.token_urlsafe(24)
        if len(value.encode()) > 1024 or any(c in value for c in "\r\n\0"):
            print("请输入单行密码，最长 1024 字节。")
        elif getpass(f"确认{label}：") == value:
            return value
        else:
            print("两次输入不同，请重试。")


def configure():
    mode = ask("证书模式 letsencrypt / manual", "letsencrypt", {"letsencrypt", "manual"}.__contains__)
    domain = ask("域名（留空使用裸 IP）", valid=lambda value: not value or (
        len(value) <= 253 and bool(re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", value, re.I | re.ASCII
        ))
    ))
    ipv4 = ipv6 = ""
    while not (domain or ipv4 or ipv6):
        ipv4, ipv6 = public_address(4, mode), public_address(6, mode)
        if not (ipv4 or ipv6):
            print("裸 IP 模式请至少填写一个地址。")
    email = ask("ACME 邮箱（可留空）") if mode == "letsencrypt" else ""
    if mode == "manual" and not all((ROOT / "cert" / name).is_file() for name in ("fullchain.pem", "privkey.pem")):
        raise RuntimeError("请先把 fullchain.pem 和 privkey.pem 放入 cert/，并按 README 设置文件权限。")

    ipv6_only = ask("宿主机只有 IPv6 出口？ y/n", "y" if ipv6 and not ipv4 else "n", {"y", "n"}.__contains__) == "y"
    files = ["docker-compose.yml"]
    prefer_ipv6 = ipv6_only
    if ipv6_only:
        files.append("compose.ipv6-build.yml")
        if ask("为容器启用公共 DNS64/NAT64？ y/n", "y", {"y", "n"}.__contains__) == "y":
            files.append("compose.dns64.yml")
    else:
        prefer_ipv6 = ask("出站优先 IPv6？ y/n", "y" if ipv6 else "n", {"y", "n"}.__contains__) == "y"

    ports = {}
    for label, key, default in (("HTTP 端口", "HTTP_PORT", "80"), ("代理端口", "PROXY_PORT", "443"),
                                ("Web 管理端口", "ADMIN_PORT", "8443")):
        ports[key] = ask(label, default, lambda value: value.isascii() and value.isdecimal()
                         and len(value) <= 5 and 1 <= int(value) <= 65535 and int(value) not in ports.values())
        ports[key] = int(ports[key])

    username = ask("Web 管理用户名", "admin")
    admin_password = password("Web 管理密码")
    values = {
        "COMPOSE_FILE": ":".join(files), "DOMAIN": domain.lower(), "PUBLIC_IPV4": ipv4, "PUBLIC_IPV6": ipv6,
        "CERT_MODE": mode, "ACME_EMAIL": email, "PREFER_IPV6": "1" if prefer_ipv6 else "0",
        **ports, "ADMIN_USERNAME": username, "ADMIN_PASSWORD": admin_password,
    }
    # Compose expands $ in double-quoted dotenv values. Escape it before quoting.
    content = "".join(f"{key}={json.dumps(str(value).replace('$', '$$'), ensure_ascii=False)}\n"
                      for key, value in values.items())
    fd = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as env_file:
        env_file.write(content)
    print(f"已写入 {ENV_FILE}（权限 600）。Web 用户名为 {username}，密码保存在 .env。", flush=True)


def admin_urls(environment):
    domain = environment.get("DOMAIN", "").strip()
    ipv4 = environment.get("PUBLIC_IPV4", "").strip()
    ipv6 = environment.get("PUBLIC_IPV6", "").strip()
    hosts = [domain] if domain else [host for host in (ipv4, f"[{ipv6}]" if ipv6 else "") if host]
    port = int(environment.get("ADMIN_PORT", "8443").rsplit(":", 1)[-1])
    suffix = "" if port == 443 else f":{port}"
    return [f"https://{host}{suffix}/" for host in hosts]


def main():
    if sys.platform != "linux" or not sys.stdin.isatty():
        raise RuntimeError("请在 Linux 的交互式终端运行此脚本。")
    if ENV_FILE.is_symlink():
        raise RuntimeError(".env 必须是普通文件。")
    env = os.environ.copy()
    for key in CONFIG_KEYS:
        env.pop(key, None)
    options = {"cwd": ROOT, "env": env, "check": True}
    subprocess.run(["docker", "compose", "version", "--short"], **options)
    engine_version = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                                    stdout=subprocess.PIPE, text=True, **options).stdout.strip()
    print(f"Docker Engine {engine_version}", flush=True)
    major = engine_version.split(".", 1)[0]
    if major.isdecimal() and int(major) < 27:
        print("建议使用 Docker Engine 27 或更新版本。旧版可能需要手动配置 IPv6 网桥地址池和出站转发。",
              file=sys.stderr, flush=True)
    if ENV_FILE.exists():
        if not ENV_FILE.is_file():
            raise RuntimeError(".env 必须是普通文件。")
        print("使用已有 .env。", flush=True)
    else:
        configure()
    rendered = subprocess.run([*COMPOSE, "config", "--format", "json"], stdout=subprocess.PIPE,
                              text=True, encoding="utf-8", **options)
    environment = json.loads(rendered.stdout)["services"]["gateway"]["environment"]
    urls = admin_urls(environment)
    if environment.get("CERT_MODE") == "letsencrypt":
        print("自动签发证书需要每个待验证的公网地址都能通过 TCP 80 访问。请检查云防火墙和服务器防火墙。", flush=True)
    subprocess.run([*COMPOSE, "up", "-d", "--build", "--wait"], **options)
    print("容器已启动。请登录 Web 后台，在「客户端配置」中创建代理用户。")
    for url in urls:
        print(f"Web 管理入口 {url}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\n已取消部署。")
    except FileNotFoundError:
        sys.exit("未找到 Docker 命令。请先按 README 安装 Docker Engine 和 Compose。")
    except (OSError, RuntimeError) as error:
        sys.exit(str(error))
    except subprocess.CalledProcessError as error:
        sys.exit(f"Docker 命令失败（退出码 {error.returncode}）。请检查上方输出。")
