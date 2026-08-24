import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import config  # noqa: E402


@pytest.fixture
def tmp_data(monkeypatch, tmp_path):
    """Point every data path at a temp dir and set a known identity."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "PAIRS_PATH", tmp_path / "pairs.jsonl")
    monkeypatch.setattr(config, "STYLE_GUIDE_PATH", tmp_path / "style_guide.md")
    monkeypatch.setattr(config, "STYLE_STATS_PATH", tmp_path / "style_stats.json")
    monkeypatch.setattr(config, "VOICEPACK_PATH", tmp_path / "voicepack.md")
    monkeypatch.setattr(config, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(config, "FINETUNE_PATH", tmp_path / "finetune.jsonl")
    monkeypatch.setattr(config, "MY_ADDRESSES", ["me@example.com"])
    return tmp_path
