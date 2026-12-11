import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "simulation"))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
