#!/usr/bin/env python3
"""Roda a suíte de avaliação e grava o relatório JSON. Uso: python3 evals/run.py [--only ...] [--out ...]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from veval.runner import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
