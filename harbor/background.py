"""Start helper programs without a console window appearing on the desktop."""

import subprocess

# Windows opens a visible terminal for every console program unless told not to.
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
