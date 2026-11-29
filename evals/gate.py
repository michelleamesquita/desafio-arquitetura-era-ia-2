#!/usr/bin/env python3
"""O gate de qualidade. Uso: python3 evals/gate.py   (código de saída 0 só quando tudo está aprovado)"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from veval.gate import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
