import os
import json
from datetime import datetime

DATA_DIR = os.path.join(os.path.expanduser("~"), ".resume_agent")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
RESULTS_PATH = os.path.join(DATA_DIR, "batch_results.json")


def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def save_config(cfg: dict):
    _ensure_dir()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        return {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def save_results(results: list, position: str = "", requirements: str = ""):
    _ensure_dir()
    data = {
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "target_position": position,
        "job_requirements": requirements,
        "results": results,
    }
    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)


def save_batch_state(files: list = None, position: str = "", requirements: str = "",
                     results: list = None, api_key: str = "", base_url: str = "", model: str = ""):
    _ensure_dir()
    existing = load_results()
    data = {
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "target_position": position or existing.get("target_position", ""),
        "job_requirements": requirements if requirements is not None else existing.get("job_requirements", ""),
        "files": files if files is not None else existing.get("files", []),
        "results": results if results is not None else existing.get("results", []),
        "api_key": api_key or existing.get("api_key", ""),
        "base_url": base_url or existing.get("base_url", ""),
        "model": model or existing.get("model", ""),
    }
    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)


def load_results() -> dict:
    if not os.path.exists(RESULTS_PATH):
        return {}
    try:
        with open(RESULTS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
