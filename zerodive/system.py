"""Which computer this is. `desktop` knows its windows and screen, `keys` its mouse and keyboard.

win32.py, mac.py and linux.py offer the same functions, and so do win_input.py, mac_input.py and linux_input.py. Everything else in ZeroDive is shared.
"""
from __future__ import annotations

import sys

MAC = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")
SYSTEM, PC = ("macOS", "Mac") if MAC else ("Linux", "PC") if LINUX else ("Windows", "PC")

if MAC:
    from . import mac as desktop
    from . import mac_input as keys
elif LINUX:
    from . import linux as desktop
    from . import linux_input as keys
else:
    from . import win32 as desktop
    from . import win_input as keys

__all__ = ["LINUX", "MAC", "PC", "SYSTEM", "desktop", "keys"]
