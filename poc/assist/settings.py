"""Paths and settings. Everything tunable lives in poc/config.yaml."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

POC_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = POC_DIR.parent


def load_env(path: Path) -> None:
    """Read KEY=value lines from poc/.env into os.environ, without overriding what is already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if value.strip():
            os.environ.setdefault(key.strip(), value.strip())


@dataclass
class Settings:
    cfg: dict
    data_dir: Path
    docs_dir: Path
    tools_yaml: Path
    extra: dict = field(default_factory=dict)

    @property
    def vector_db(self) -> Path:
        return self.data_dir / "vector.db"

    @property
    def chat_db(self) -> Path:
        return self.data_dir / "chatbot.db"

    @property
    def orders_db(self) -> Path:
        return self.data_dir / "orders.db"

    @property
    def traces_dir(self) -> Path:
        return self.data_dir / "traces"

    @property
    def eval_runs_dir(self) -> Path:
        return self.data_dir / "eval_runs"


def load_settings(data_dir: Path | None = None, config_path: Path | None = None) -> Settings:
    load_env(POC_DIR / ".env")
    cfg = yaml.safe_load((config_path or POC_DIR / "config.yaml").read_text())
    data_dir = Path(data_dir or POC_DIR / ".data")
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        cfg=cfg,
        data_dir=data_dir,
        docs_dir=POC_DIR / "data" / "docs",
        tools_yaml=REPO_DIR / "contracts" / "tools.yaml",
    )
