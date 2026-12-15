from __future__ import annotations

import multiprocessing

from deskpilot_daemon.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
