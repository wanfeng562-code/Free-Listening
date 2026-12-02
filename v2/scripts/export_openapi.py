import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from freelisten.app import create_app
from freelisten.config import Settings

with tempfile.TemporaryDirectory() as directory:
    app = create_app(Settings(data_dir=Path(directory)))
    (ROOT / "backend/openapi.json").write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding="utf-8")
    app.state.store.close()
