import asyncio
import calendar
import json
import logging
import re
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from aiohttp import ClientError, ClientSession, ClientTimeout

from proxy_users import write_private_json


VULTR_ACCOUNT_URL = "https://api.vultr.com/v2/account"
CACHE_SECONDS = 300
API_KEY = re.compile(r"[A-Za-z0-9._~+/=-]{8,512}")


class BillingError(RuntimeError):
    pass


class VultrBilling:
    def __init__(self, path):
        self.path = path
        self.lock = asyncio.Lock()
        self.key = ""
        self.checked_at = None
        self.snapshot = None
        self.error = None
        try:
            key = json.loads(path.read_text(encoding="utf-8"))["api_key"]
            if not isinstance(key, str) or not API_KEY.fullmatch(key):
                raise ValueError("invalid stored API key")
            self.key = key
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError, KeyError):
            logging.warning("Could not load Vultr billing configuration")
            self.error = "无法读取 Vultr 配置，请重新保存 API Key。"

    async def query(self, key):
        try:
            async with ClientSession(timeout=ClientTimeout(total=8)) as session:
                async with session.get(VULTR_ACCOUNT_URL, allow_redirects=False,
                                       headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}) as response:
                    if response.status in (401, 403):
                        raise BillingError("Vultr 拒绝访问，请检查 API Key 权限和服务器出口 IP 白名单。")
                    if response.status == 429:
                        raise BillingError("Vultr 查询频率受限，请稍后刷新。")
                    if response.status != 200:
                        raise BillingError(f"Vultr 返回 HTTP {response.status}，请稍后刷新。")
                    data = await response.json()
        except (ClientError, TimeoutError, ValueError):
            raise BillingError("暂时无法读取 Vultr 账单，请检查服务器网络后重试。") from None

        try:
            account = data["account"]
            balance = Decimal(str(account["balance"]))
            pending = Decimal(str(account["pending_charges"]))
            if not balance.is_finite() or not pending.is_finite():
                raise ValueError("invalid amount")
            balance = balance.quantize(Decimal("0.01"))
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise BillingError("Vultr 返回的账单金额格式无效。") from None

        now = datetime.now(UTC)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        elapsed = Decimal(str((now - month_start).total_seconds()))
        month_seconds = calendar.monthrange(now.year, now.month)[1] * 86400
        estimate = pending * month_seconds / elapsed if elapsed >= 86400 and pending >= 0 else None
        # Vultr's ledger treats prepaid credit as a negative receivable.
        return {"balance": format(balance, ".2f"),
                "balance_kind": "due" if balance > 0 else "credit", "balance_amount": format(abs(balance), ".2f"),
                "pending_charges": format(pending, ".2f"),
                "estimated_month": format(estimate, ".2f") if estimate is not None else None,
                "updated_at": now.timestamp()}

    def public(self):
        return {"key_hint": "••••••••" + self.key[-4:] if self.key else None,
                "account": self.snapshot, "error": self.error}

    async def save(self, key):
        if not isinstance(key, str) or not API_KEY.fullmatch(key):
            raise ValueError("请输入有效的 Vultr API Key。")
        async with self.lock:
            snapshot = await self.query(key)
            write_private_json(self.path, {"api_key": key})
            self.key = key
            self.snapshot = snapshot
            self.checked_at = time.monotonic()
            self.error = None
            return self.public()

    async def status(self, force=False):
        async with self.lock:
            if self.key and (force or self.checked_at is None or time.monotonic() - self.checked_at >= CACHE_SECONDS):
                try:
                    self.snapshot = await self.query(self.key)
                    self.error = None
                except BillingError as error:
                    self.error = str(error)
                self.checked_at = time.monotonic()
            return self.public()
