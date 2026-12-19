"""Repository paths. Original assignment files are read-only inputs."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
DATA = PUBLIC / "data"
MMS_PATH = DATA / "mms-2026-01.json"
DEV_NOTES_PATH = DATA / "dev_notes.jsonl"
SCORE_PATH = PUBLIC / "score.py"
KNOWLEDGE = ROOT / "knowledge"
EXPERIMENTS = ROOT / "experiments"
