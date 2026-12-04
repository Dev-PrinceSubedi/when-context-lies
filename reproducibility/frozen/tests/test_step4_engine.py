"""Step 4 engine helpers that can be tested without a Mac (fake tokenizer)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import whisper_mlx as wm  # noqa: E402


class FakeTok:   # one token per character group of 3, plus 1 for the leading space: deterministic and simple
    def encode(self, s):
        return list(range(1 + (len(s) - 1 + 2) // 3))


def test_prompt_cut_keeps_front_and_respects_budget():
    names = ["Lamar", "Forrest", "lamar", "Purvis"] + [f"Town {i}" for i in range(500)]
    p = wm.build_prompt(names, FakeTok(), budget=40)
    assert p["prompt"].startswith("Lamar, Forrest, Purvis") and "lamar" not in p["prompt"]
    assert p["tokens"] <= 40 and p["truncated"]
    assert wm.prompt_tokens(FakeTok(), p["prompt"]) == p["tokens"]


def test_short_list_not_truncated_or_padded_and_empty_prompt():
    p = wm.build_prompt(["Bude", "Gloster"], FakeTok(), budget=223)
    assert p["prompt"] == "Bude, Gloster" and not p["truncated"] and p["names_used"] == 2
    e = wm.build_prompt([], FakeTok())
    assert e["prompt"] == "" and e["tokens"] == 0


def test_decode_settings_are_frozen():
    assert wm.DECODE["temperature"] == 0.0 and wm.DECODE["condition_on_previous_text"] is False
    assert wm.DECODE["no_speech_threshold"] is None and wm.DECODE["logprob_threshold"] is None
    assert wm.DECODE["compression_ratio_threshold"] is None and wm.DECODE["language"] == "en"


def test_fingerprint_covers_complete_provenance():
    prov = {"repo": "r", "revision": "abc", "files": {"weights.npz": "f1"}, "decode": wm.DECODE,
            "prompt_budget": 223, "mlx-whisper": "1", "mlx": "2", "numpy": "2.5.5", "python": "3.13"}
    a = wm.call_fingerprint("h1", "Bude", prov)
    assert a == wm.call_fingerprint("h1", "Bude", dict(prov))
    for k, v in (("numpy", "2.1.3"), ("revision", "def"), ("files", {"weights.npz": "f2"}), ("mlx", "3")):
        assert a != wm.call_fingerprint("h1", "Bude", dict(prov, **{k: v})), k
    assert a != wm.call_fingerprint("h2", "Bude", prov) and a != wm.call_fingerprint("h1", "Bude, Gloster", prov)


def test_lock_verification_detects_changed_files(tmp_path, monkeypatch):
    snap = tmp_path / "snap"
    snap.mkdir()
    (snap / "config.json").write_text("{}")
    (snap / "weights.npz").write_bytes(b"w")
    import types
    fake_hub = types.SimpleNamespace(snapshot_download=lambda repo, revision: str(snap))
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)
    lock = {"repo": "r", "revision": "abc", "files": wm.snapshot_files(snap)}
    assert wm.verified_snapshot(lock) == str(snap)
    (snap / "weights.npz").write_bytes(b"changed")
    import pytest
    with pytest.raises(RuntimeError, match="does not match"):
        wm.verified_snapshot(lock)
