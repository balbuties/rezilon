"""Where things live. Her program can be replaced by an update; what is yours stays in the data folder."""

import os
import tomllib
from pathlib import Path

APP = Path(__file__).parent
HOME = Path(os.environ.get("REZILON_HOME") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Rezilon")
DATA, MODELS, BODY = HOME / "data", HOME / "models", HOME / "body"
SETTINGS = DATA / "settings.toml"


def _over(base, more):
    for key, value in more.items():
        base[key] = _over(base[key], value) if isinstance(value, dict) and isinstance(base.get(key), dict) else value
    return base


def settings():
    """The settings she comes with, with yours on top. A mistake in your file never stops her from starting."""
    cfg = tomllib.loads((APP / "config.toml").read_text(encoding="utf-8"))
    try:
        return _over(cfg, tomllib.loads(SETTINGS.read_text(encoding="utf-8-sig"))), None
    except FileNotFoundError:
        return cfg, None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        return cfg, f"I couldn't read your settings.toml, so I'm using my own settings: {e}"
