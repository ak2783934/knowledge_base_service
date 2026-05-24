"""
Loads prompt templates and generation config from pipeline_config.yaml.
All prompt behaviour is configured here — no prompts live in chain.py.
"""

from functools import lru_cache
from pathlib import Path

import yaml

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "pipeline_config.yaml"


@lru_cache(maxsize=1)
def _load_config() -> dict:
    return yaml.safe_load(_CONFIG_PATH.read_text())["generation"]


def get_system_prompt() -> str:
    cfg = _load_config()
    return cfg["system_prompt"].format(
        insufficient_answer=cfg["insufficient_answer"].strip()
    )


def get_user_prompt_template() -> str:
    return _load_config()["user_prompt_template"]


def get_insufficient_answer() -> str:
    return _load_config()["insufficient_answer"].strip()


def get_confidence_thresholds() -> dict:
    return _load_config()["confidence_thresholds"]


def get_max_context_results() -> int:
    return _load_config()["max_context_results"]


def get_min_rrf_score() -> float:
    return _load_config()["min_rrf_score"]
