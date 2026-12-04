import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import make_archive as ma  # noqa: E402


def test_archive_keeps_transcripts_audio_and_secrets_local(tmp_path, monkeypatch, capsys):
    r = tmp_path / "proj"
    files = {
        "run_step4.py": "print('x')\n",
        "gate1/studio.html": "<html></html>",
        "docs/RESEARCH_HANDOFF.md": "# h\n",
        "config.yaml": "prompt_token_budget: 223\n",
        "secrets.yaml": "hf_token: abc\n",
        "data/audio/WHLT.m4a": "AUDIO",
        "data/step4/runs/none/W1.json": json.dumps({"words": [{"word": "Pike"}], "text": "Pike County"}),
        "data/step4/runs/manifest.json": json.dumps({"sha256": {"none/W1.json": "ab"}}),
        "data/step4/analysis/results.json": json.dumps({"variants": {"primary": {"P1": {"estimate": 1}}}}),
        "data/step4/scores/window_policy.csv": "policy,broadcast,window_index,ref,matched\nnone,B,1,2,1\n",
        "data/step4/scores/window_entity.csv": "policy,entity,ref\nnone,pike,1\n",
        "data/step3/reference_v1/mentions.csv": "clip_id,heard_as\nC1,Pike\n",
        "data/step3/local/blind_records/x.csv": "a\n1\n",
        "data/step4/evidence/local_only/g2_examples.md": "excerpt",
        "data/step4/evidence/diag.json": json.dumps({"tokens": [1, 2]}),
        "captions/WHLT.en-orig.vtt": "WEBVTT",
        ".venv/lib/x.py": "",
        "old.zip": "PK",
        "annotation/readalong/C288PE.txt": "the tornado is near Pike County now",
        "annotation/.backups/mentions_2026.csv": "clip_id,heard_as\nC1,Pike\n",
        "annotation/mentions.csv": "clip_id,type\nC1,place\n",
        "annotation/ANNOTATION_RULES.md": "# rules\n",
        "outputs/WHLT/notes.txt": "anchor said Amite County",
        "data/audio_checksums.txt": "abc  WHLT.m4a\n",
        "data/step4/final/status.json": json.dumps({"E15": "complete"}),
        "data/step4/e10/scores/window_policy.csv": "policy,window_index,words,ref\nab_none,1,84,2\n",
        "data/step4/e10/scores/bad.csv": "policy,words\nab_none,the tornado is near\n",
        "data/step4/e10/run_log.txt": "E10a complete 0.88 h; 0 check failures\nrecall 0.72 [0.62, 0.81]\n",
        "data/step4/ext/run_log.txt": "the tornado is on the ground near the town of sumrall moving northeast at forty "
                                      "miles per hour so take cover now\n",
        "data/step4/ext/cache_d0/W1.json": json.dumps({"n": 1}),
        "data/raw_products/TORJAN_2020-04-19.txt": "WFUS54 KJAN 192300\nTORJAN\n",
        "requirements-step4-lock.txt": "mlx-whisper==0.4.3\ntokenizers==0.20.0\n",
        "data/.DS_Store": "x",
    }
    for rel, txt in files.items():
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text(txt)
    code_h = hashlib.sha256((r / "run_step4.py").read_bytes()).hexdigest()
    (r / "data/step4/freeze.json").write_text(json.dumps({"sha256": {"code/run_step4.py": code_h,
                                                                     "code/gone.py": "00"}}))
    monkeypatch.setattr(ma, "ROOT", r)
    monkeypatch.setattr(ma, "environment", lambda: "env\n")
    monkeypatch.setattr(ma, "REQUIRED", ["run_step4.py", "data/step4/analysis/results.json", "data/step4/freeze.json"])
    ma.main(["--out", str(tmp_path / "out")])
    z = zipfile.ZipFile(next((tmp_path / "out").glob("*.zip")))
    names = {n.split("/", 1)[1] for n in z.namelist()}
    assert {"run_step4.py", "gate1/studio.html", "docs/RESEARCH_HANDOFF.md", "config.yaml",
            "data/step4/runs/manifest.json", "data/step4/analysis/results.json",
            "data/step4/scores/window_policy.csv", "data/step4/freeze.json", "annotation/ANNOTATION_RULES.md",
            "data/audio_checksums.txt", "data/step4/final/status.json", "data/step4/e10/scores/window_policy.csv",
            "data/step4/e10/run_log.txt", "data/raw_products/TORJAN_2020-04-19.txt",
            "requirements-step4-lock.txt"} <= names
    for gone in ("secrets.yaml", "data/audio/WHLT.m4a", "data/step4/runs/none/W1.json",
                 "data/step4/scores/window_entity.csv", "data/step3/reference_v1/mentions.csv",
                 "data/step3/local/blind_records/x.csv", "data/step4/evidence/local_only/g2_examples.md",
                 "data/step4/evidence/diag.json", "captions/WHLT.en-orig.vtt", ".venv/lib/x.py", "old.zip",
                 "annotation/readalong/C288PE.txt", "annotation/.backups/mentions_2026.csv", "annotation/mentions.csv",
                 "outputs/WHLT/notes.txt", "data/step4/e10/scores/bad.csv", "data/step4/ext/run_log.txt",
                 "data/step4/ext/cache_d0/W1.json", "data/.DS_Store"):
        assert gone not in names, gone
    root = z.namelist()[0].split("/")[0]
    fc = z.read(f"{root}/FREEZE_CODE_CHECK.csv").decode()
    assert "run_step4.py,match" in fc and "gone.py,missing" in fc
    sums = z.read(f"{root}/SHA256SUMS.txt").decode()
    assert f"{code_h}  run_step4.py" in sums
    ex = z.read(f"{root}/EXCLUDED_LOCAL.csv").decode()
    assert "data/step4/runs/none/W1.json" in ex and "secrets.yaml" in ex
    assert "Pike" not in z.read(f"{root}/ARCHIVE_MANIFEST.csv").decode()
    ma.main(["--out", str(tmp_path / "out2"), "--include-reference"])
    z2 = zipfile.ZipFile(next((tmp_path / "out2").glob("*.zip")))
    assert any(n.endswith("reference_v1/mentions.csv") for n in z2.namelist())
    assert not any(n.endswith("runs/none/W1.json") for n in z2.namelist())     # transcripts never


def _mini(tmp_path):
    r = tmp_path / "p"
    for rel, txt in {"run_step4.py": "a = 1\n", "data/step4/analysis/results.json": "{}",
                     "data/step4/evidence/e16_prompts.json": json.dumps({"W": {"text": "near Pike County"}})}.items():
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text(txt)
    return r


def test_required_file_excluded_or_missing_stops_the_build(tmp_path, monkeypatch, capsys):
    import pytest
    r = _mini(tmp_path)
    monkeypatch.setattr(ma, "ROOT", r)
    monkeypatch.setattr(ma, "environment", lambda: "env\n")
    monkeypatch.setattr(ma, "REQUIRED", ["data/step4/evidence/e16_prompts.json", "data/step4/final/final_freeze.json"])
    with pytest.raises(SystemExit, match="required files"):
        ma.main(["--out", str(tmp_path / "o")])
    out = capsys.readouterr().out
    assert "e16_prompts.json: excluded: data file with transcript-like fields" in out
    assert "final_freeze.json: not in the project" in out
    assert not (tmp_path / "o").exists() or not list((tmp_path / "o").glob("*.zip"))


def test_freeze_code_mismatch_is_reported_and_strict_fails(tmp_path, monkeypatch, capsys):
    import pytest
    r = _mini(tmp_path)
    (r / "data/step4/freeze.json").write_text(json.dumps({"sha256": {"code/run_step4.py": "0" * 64}}))
    monkeypatch.setattr(ma, "ROOT", r)
    monkeypatch.setattr(ma, "environment", lambda: "env\n")
    monkeypatch.setattr(ma, "REQUIRED", ["run_step4.py"])
    ma.main(["--out", str(tmp_path / "o")])
    assert "FREEZE CODE MISMATCH: run_step4.py (CHANGED since freeze)" in capsys.readouterr().out
    z = zipfile.ZipFile(next((tmp_path / "o").glob("*.zip")))
    readme = z.read(next(n for n in z.namelist() if n.endswith("ARCHIVE_README.md"))).decode()
    assert "## FREEZE CODE MISMATCHES" in readme and "run_step4.py" in readme
    with pytest.raises(SystemExit, match="strict"):
        ma.main(["--out", str(tmp_path / "o2"), "--strict"])
