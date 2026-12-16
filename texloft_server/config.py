"""Settings from environment variables. Generic defaults; personal values live only in the server's .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _on(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "on", "true", "yes")


@dataclass
class Settings:
    data: Path = Path("/data")                      # SQLite + blobs/
    bind: str = "0.0.0.0"
    port: int = 8950
    registration: str = "invite"                    # closed | invite | open
    session_days: int = 30
    ai: bool = True
    ollama: str = "http://127.0.0.1:11434"
    model: str = "qwen2.5:7b"
    embed_model: str = "bge-m3"
    demo_ai: str = ""                               # "" outside the demo; off | fake | real inside it
    build_timeout: float = 300.0
    run_background: bool = True                     # sweeps and presence checks; tests turn this off

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data=Path(os.environ.get("TEXLOFT_DATA", "/data")),
            bind=os.environ.get("TEXLOFT_BIND", "0.0.0.0"),
            port=int(os.environ.get("TEXLOFT_PORT", "8950")),
            registration=os.environ.get("TEXLOFT_REGISTRATION", "invite").strip().lower(),
            session_days=int(os.environ.get("TEXLOFT_SESSION_DAYS", "30")),
            ai=_on("TEXLOFT_AI", "on"),
            ollama=os.environ.get("TEXLOFT_OLLAMA", "http://127.0.0.1:11434").rstrip("/"),
            model=os.environ.get("TEXLOFT_MODEL", "qwen2.5:7b"),
            embed_model=os.environ.get("TEXLOFT_EMBED_MODEL", "bge-m3"),
        )
