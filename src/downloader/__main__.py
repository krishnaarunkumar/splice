"""Run the command line with `python -m downloader` or as the built binary."""

import sys

from downloader.cli import main

if __name__ == "__main__":
    sys.exit(main())
