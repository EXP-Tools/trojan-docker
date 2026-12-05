import shutil
import time
from pathlib import Path


class HostResources:
    def __init__(self, state_directory):
        self.state_directory = state_directory
        self.cpu_sample = None
        self.cpu_percent = None
        self.sampled_at = float("-inf")
        self.sample_cpu()

    def sample_cpu(self):
        now = time.monotonic()
        if now - self.sampled_at < 1:
            return self.cpu_percent
        self.sampled_at = now
        try:
            with Path("/proc/stat").open(encoding="ascii") as stats:
                label, *counters = stats.readline().split()
            if label != "cpu" or len(counters) < 8:
                raise ValueError("CPU counters missing")
            ticks = [int(value) for value in counters[:8]]
        except (OSError, ValueError):
            self.cpu_sample = self.cpu_percent = None
            return None
        # guest and guest_nice are already counted in user and nice.
        total, idle = sum(ticks), ticks[3] + ticks[4]
        previous = self.cpu_sample
        self.cpu_sample = (total, idle)
        if previous is not None:
            total_delta, idle_delta = total - previous[0], idle - previous[1]
            self.cpu_percent = (round(100 * (total_delta - idle_delta) / total_delta, 1)
                                if total_delta > 0 and 0 <= idle_delta <= total_delta else None)
        return self.cpu_percent

    def status(self):
        disk = None
        try:
            usage = shutil.disk_usage(self.state_directory)
            if usage.total > 0:
                disk = {"used_bytes": usage.used, "total_bytes": usage.total,
                        "percent": round(100 * usage.used / usage.total, 1)}
        except OSError:
            pass
        return {"cpu_percent": self.sample_cpu(), "disk": disk}
