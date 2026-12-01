"""Los tests usan una carpeta de datos temporal y el motor demo: nunca tocan data/."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["CV_DATA_DIR"] = tempfile.mkdtemp(prefix="cv-autopilot-tests-")
os.environ["CV_AI_BACKEND"] = "demo"
os.environ["CV_NOTIFY_CMD"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
