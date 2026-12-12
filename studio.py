"""Public entry point for the War Thunder livery studio."""
import sys
from pathlib import Path


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
    from skin_studio import main

    raise SystemExit(main())
