"""Read one CAD model in the official Windows CPython environment."""
from pathlib import Path
import sys

import numpy as np


def main():
    app, source, detail, output = sys.argv[1:]
    sys.path.insert(0, app)
    from build_plate import read_model

    vertices, faces = read_model(Path(source), step_detail=detail)
    np.savez(output, vertices=vertices, faces=faces)


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
