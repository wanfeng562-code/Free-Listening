"""Lock the tested runtime dependency closure, excluding unrelated global packages."""
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
pending = [line for line in (ROOT / "backend/requirements.txt").read_text().splitlines() if line and not line.startswith("#")]
versions = {}
while pending:
    requirement = Requirement(pending.pop())
    if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
        continue
    name = requirement.name.lower().replace("_", "-")
    if name in versions:
        continue
    versions[name] = metadata.version(requirement.name)
    pending.extend(metadata.requires(requirement.name) or [])
(ROOT / "backend/requirements.lock").write_text("# Generated from the verified runtime dependency closure.\n" + "\n".join(f"{name}=={version}" for name, version in sorted(versions.items())) + "\n", encoding="utf-8")
print(f"Locked {len(versions)} runtime dependencies")
