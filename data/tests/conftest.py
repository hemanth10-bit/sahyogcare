import pathlib
import sys

# data/ scripts import siblings as top-level modules (they run as `python data/x.py`)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
