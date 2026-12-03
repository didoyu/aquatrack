"""Benchmark each trained model in separate subprocesses."""
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
process = ROOT/"benchmark_model_process.py"
for model in ("Dense Autoencoder","Isolation Forest","One-Class SVM"):
    subprocess.run([sys.executable,str(process),"--model",model,"--repetitions","30"],
                   cwd=str(ROOT.parent),check=True)
