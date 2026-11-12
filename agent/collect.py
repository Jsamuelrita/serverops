import psutil
import time

def collect_metrics():
    return {
        "cpu_percent": psutil.cpu_percent(interval=1),
        "memory_percent": psutil.virtual_memory().percent,
        "disk_percent": psutil.disk_usage("/").percent,
        "uptime_seconds": int(time.time() - psutil.boot_time()),
        "cpu_count": psutil.cpu_count(),

   }

if __name__ == "__main__":
    print(collect_metrics())