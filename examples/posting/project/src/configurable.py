import json
from pathlib import Path


def accepts(delta):
    limit = json.loads(Path("config/limit.json").read_text())
    return abs(delta) <= limit
