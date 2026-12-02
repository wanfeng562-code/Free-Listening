"""Measure actual API queries over 10,000 generated records on the current machine."""
import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from fastapi.testclient import TestClient
from freelisten.app import create_app
from freelisten.config import Settings
from freelisten.contracts import MediaInput, Source

(ROOT / ".runtime").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(prefix="benchmark-", dir=ROOT / ".runtime") as directory:
    app = create_app(Settings(data_dir=Path(directory), desktop_token="benchmark-only"))
    for i in range(10000):
        app.state.store.put("media", MediaInput(title=f"参考曲目 {i:05}", artist=f"artist-{i % 50}", duration_ms=180000, sources=[Source(kind="local")]).model_dump(mode="json"))
    timings = {}
    with TestClient(app, headers={"Authorization": "Bearer benchmark-only"}) as client:
        for label, route in {"first_100": "/media?limit=100", "search": "/media?q=09999", "statistics": "/statistics"}.items():
            samples = []
            for _ in range(3):
                started = time.perf_counter()
                response = client.get("/api/v1" + route)
                response.raise_for_status()
                samples.append(round((time.perf_counter() - started) * 1000, 2))
            timings[label] = {"first_ms": samples[0], "median_ms": statistics.median(samples)}
    result = {"platform": platform.platform(), "processor": platform.processor(), "python": platform.python_version(), "media_count": 10000, "fixture": "metadata without embedded covers; no actual media files", "timings": timings}
    destination = ROOT / ".runtime/benchmark.json"
    destination.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    assert timings["first_100"]["first_ms"] < 1000, "First page exceeded the 1-second target on this machine"
