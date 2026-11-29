"""Copy the canonical skill into each plugin adapter (plugins cannot reference files
outside their own folder, and symlinks are unreliable on Windows)."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "skill" / "crosscheck"
for dest in (ROOT / "adapters/claude-code/skills/crosscheck",
             ROOT / "adapters/copilot/skills/crosscheck"):
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(SRC, dest)
    print(f"synced {dest.relative_to(ROOT)}")
