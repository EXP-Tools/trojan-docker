import asyncio
import hashlib
import logging
import shutil
import ssl
import tempfile
import time
from pathlib import Path

RUN = Path("/run/trojan")
STATE = Path("/var/lib/trojan-gateway")
IMPORT = Path("/cert-import")
CERT_FILES = ("fullchain.pem", "privkey.pem")
TLS = RUN / "tls"
CHALLENGE = RUN / "challenge"
ACCEPTED = STATE / "accepted"


async def command(*args, timeout=15):
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        logging.warning("%s exited with %d: %s", args[0], process.returncode,
                        output.decode(errors="replace").strip()[-1200:])
        raise RuntimeError(f"{args[0]} 执行失败（退出码 {process.returncode}）")
    return output.decode(errors="replace").strip()


class Certificates:
    def __init__(self, domain, mode, email, addresses=()):
        self.domain = domain
        self.mode = mode
        self.email = email
        self.addresses = addresses if not domain else ()
        self.client_name = domain or self.addresses[0]
        self.cert_name = domain or "gateway-ip"
        self.live = STATE / "acme" / "live" / self.cert_name
        self.renew_window = (2 if self.addresses else 30) * 86400
        self.current = None
        self.task = None
        self.result = None

    async def inspect(self, directory):
        cert, key = (directory / name for name in CERT_FILES)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key, password=lambda: b"")
        verification = [("-verify_ip", ip) for ip in self.addresses]
        if self.domain:
            verification.append(("-verify_hostname", self.domain))
        for option, identifier in verification:
            await command("openssl", "verify", "-partial_chain", "-purpose", "sslserver",
                          option, identifier, "-trusted", cert, cert)
        expiry = await command("openssl", "x509", "-in", cert, "-noout", "-enddate")
        return {
            "directory": directory,
            "expires": ssl.cert_time_to_seconds(expiry.split("=", 1)[1]),
            "source": (directory / "source").read_text(),
            "fingerprint": hashlib.sha256(cert.read_bytes()).hexdigest(),
        }

    async def stage(self, source, label):
        stage = Path(tempfile.mkdtemp(prefix="cert-", dir=STATE))
        try:
            for filename in CERT_FILES:
                shutil.copyfile(source / filename, stage / filename)
                (stage / filename).chmod(0o600)
            (stage / "source").write_text(label)
            return await self.inspect(stage)
        except BaseException:
            shutil.rmtree(stage)
            raise

    def switch(self, candidate, link=TLS):
        pending = link.with_name(link.name + ".next")
        pending.unlink(missing_ok=True)
        pending.symlink_to(candidate["directory"], target_is_directory=True)
        pending.replace(link)

    async def initialize(self):
        CHALLENGE.mkdir(exist_ok=True)
        if ACCEPTED.is_symlink():
            try:
                self.current = await self.inspect(ACCEPTED.resolve(strict=True))
            except (OSError, ValueError, RuntimeError, TimeoutError) as error:
                logging.warning("Cannot load the last accepted certificate: %s", error)
        sources = [(IMPORT, "manual")]
        if self.mode == "letsencrypt":
            sources.insert(0, (self.live, "letsencrypt"))
        for directory, label in sources:
            if self.current is not None:
                break
            if not any((directory / name).exists() for name in CERT_FILES):
                continue
            try:
                self.current = await self.stage(directory, label)
                break
            except (OSError, ValueError, RuntimeError, TimeoutError) as error:
                logging.warning("Cannot load %s certificate: %s", label, error)
        if self.current is None:
            san = f"DNS:{self.domain}" if self.domain else ",".join(f"IP:{ip}" for ip in self.addresses)
            with tempfile.TemporaryDirectory(prefix="bootstrap-", dir=RUN) as directory:
                temp = Path(directory)
                await command("openssl", "req", "-x509", "-newkey", "ec",
                              "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                              "-days", "30", "-subj", "/CN=trojan-gateway",
                              "-addext", f"subjectAltName={san}",
                              "-keyout", temp / CERT_FILES[1], "-out", temp / CERT_FILES[0])
                self.current = await self.stage(temp, "bootstrap")
        self.switch(self.current)
        self.switch(self.current, ACCEPTED)
        for abandoned in STATE.glob("cert-*"):
            if abandoned != self.current["directory"] and abandoned.is_dir() and not abandoned.is_symlink():
                shutil.rmtree(abandoned)

    def status(self):
        return {
            "mode": self.mode,
            "identifiers": [self.domain] if self.domain else list(self.addresses),
            "renew_window_days": self.renew_window // 86400,
            "source": self.current["source"],
            "expires": self.current["expires"],
            "running": self.task is not None and not self.task.done(),
            "result": self.result,
        }

    def request(self, reload_services, *, force=False):
        if self.task is not None and not self.task.done():
            return False
        self.task = asyncio.create_task(self.refresh(reload_services, force=force))
        return True

    async def refresh(self, reload_services, *, force=False):
        try:
            if self.mode == "letsencrypt":
                identifiers = ["-d", self.domain]
                if self.addresses:
                    identifiers = ["--required-profile", "shortlived"]
                    for ip in self.addresses:
                        identifiers.extend(("--ip-address", ip))
                registration = ["-m", self.email] if self.email else ["--register-unsafely-without-email"]
                with tempfile.TemporaryDirectory(prefix="acme-", dir=RUN) as directory:
                    temp = Path(directory)
                    await command(
                        "/opt/certbot/bin/certbot", "certonly", "--non-interactive", "--agree-tos",
                        "--webroot", "--webroot-path", CHALLENGE,
                        "--force-renewal" if force else "--keep-until-expiring",
                        "--renew-with-new-domains", "--cert-name", self.cert_name,
                        *identifiers, *registration,
                        "--config-dir", STATE / "acme", "--work-dir", temp / "work",
                        "--logs-dir", temp / "logs", timeout=240,
                    )
                candidate = await self.stage(self.live, "letsencrypt")
            else:
                candidate = await self.stage(IMPORT, "manual")
            previous = self.current
            if candidate["fingerprint"] == previous["fingerprint"]:
                shutil.rmtree(candidate["directory"])
                self.result = {"ok": True, "message": "证书未变化", "at": time.time()}
                return
            switched = False
            try:
                self.switch(candidate)
                switched = True
                await reload_services()
                self.switch(candidate, ACCEPTED)
            except (OSError, RuntimeError, TimeoutError):
                if switched:
                    self.switch(previous)
                    await reload_services()
                shutil.rmtree(candidate["directory"])
                raise
            self.current = candidate
            shutil.rmtree(previous["directory"])
            self.result = {"ok": True, "message": "证书已生效", "at": time.time()}
        except (OSError, ValueError, RuntimeError, TimeoutError) as error:
            logging.warning("Certificate refresh failed: %s", error)
            self.result = {
                "ok": False,
                "message": "证书更新失败。请检查域名解析、端口 80 或导入的证书文件。详情见容器日志。",
                "at": time.time(),
            }
