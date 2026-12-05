import asyncio
import logging
import time
from logging.handlers import RotatingFileHandler


DAY = 86400
LOG_RETENTION_DAYS = 7
LOG_BACKUPS = 2
_output_tasks = set()


async def logged_process(*args, consume_stdout=None):
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE if consume_stdout is not None else asyncio.subprocess.STDOUT,
    )

    async def read_output():
        diagnostics = process.stderr if consume_stdout is not None else process.stdout
        while data := await diagnostics.read(4096):
            for line in data.decode(errors="replace").splitlines():
                logging.info("%s: %s", args[0], line)

    task = asyncio.create_task(read_output())
    _output_tasks.add(task)
    task.add_done_callback(_output_tasks.discard)
    if consume_stdout is not None:
        task = asyncio.create_task(consume_stdout(process.stdout))
        _output_tasks.add(task)
        task.add_done_callback(_output_tasks.discard)
    return process


class GatewayStorage:
    def __init__(self, directory):
        directory.mkdir(mode=0o700, exist_ok=True)
        self.current = directory / "gateway.log"
        self.files = [self.current, *(directory / f"gateway.log.{i}" for i in range(1, LOG_BACKUPS + 1))]
        self.last_cleanup = directory / ".last-cleanup"
        self.last_automatic = directory / ".last-automatic"
        self.handler = RotatingFileHandler(
            self.current, maxBytes=5 * 1024 * 1024, backupCount=LOG_BACKUPS, encoding="utf-8", delay=True,
        )

    @staticmethod
    def stat(path):
        try:
            return path.stat()
        except FileNotFoundError:
            return None

    def status(self):
        with self.handler.lock:
            logged = sum(info.st_blocks * 512 for path in self.files if (info := self.stat(path)) is not None)
            last = self.stat(self.last_cleanup)
        return {"cache_bytes": 0, "logs_bytes": logged, "last_cleanup": last.st_mtime if last else None}

    def cleanup(self, force=False):
        cutoff = time.time() - LOG_RETENTION_DAYS * DAY
        with self.handler.lock:
            for path in self.files:
                info = self.stat(path)
                if info is None or (not force and info.st_mtime > cutoff):
                    continue
                if path == self.current:
                    self.handler.close()
                path.unlink(missing_ok=True)
            self.last_cleanup.touch()

    async def maintain(self):
        while True:
            last = self.stat(self.last_automatic)
            if last:
                age = max(0, time.time() - last.st_mtime)
                await asyncio.sleep(max(0, DAY - age))
            try:
                self.cleanup()
                self.last_automatic.touch()
            except OSError as error:
                logging.warning("Storage cleanup failed: %s", error)
                await asyncio.sleep(3600)
