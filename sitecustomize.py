from __future__ import annotations

import asyncio
import sys


def _configure_windows_event_loop() -> None:
    if sys.platform != "win32":
        return
    current = asyncio.get_event_loop_policy().__class__.__name__
    if current != "WindowsProactorEventLoopPolicy":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())


_configure_windows_event_loop()

