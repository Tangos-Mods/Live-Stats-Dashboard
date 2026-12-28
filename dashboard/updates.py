"""Newer releases. The EXE that started this dashboard looks for them and puts them in its place, see tools/launcher.cs."""
import logging
import os
import re
import subprocess
import tempfile
import threading

PAGE = "https://github.com/Tangos-Mods/Live-Stats-Dashboard/releases/latest"
CHECK_S, LOAD_S = 60, 15 * 60       # the EXE is given up after this time

log = logging.getLogger(__name__)


class Updates:
    def __init__(self, program, arguments=(), changed=lambda: None, failure=None):
        """program: the EXE, None if the dashboard runs from its source. arguments: those of this start, also for the new program.
        failure: why an update did not work that had closed the dashboard already, so that this one was started in its place."""
        self.program, self.arguments, self.changed, self.failure = program, arguments, changed, failure
        if failure:
            log.warning("--update: %s", failure)
        self.version = self.step = None                     # step: "new", "loading" or "failed"
        self.lock = threading.Lock()

    def state(self):
        """For the page: the newer release, or None."""
        return {"version": self.version, "step": self.step, "page": PAGE} if self.version else None

    def look(self):
        if self.program:
            threading.Thread(target=self._look, name="look for updates", daemon=True).start()

    def start(self):
        with self.lock:                                     # two clicks, or two pages
            if self.step not in ("new", "failed"):
                return
            self.step = "loading"
        self.changed()
        threading.Thread(target=self._update, name="update", daemon=True).start()

    def _look(self):
        version = self._run(CHECK_S, 0, "--check")
        if version and re.fullmatch(r"\d+(\.\d+)+", version):
            self.version, self.step = version, "failed" if self.failure else "new"
            self.changed()

    def _update(self):
        # it has to outlive this process, see dashboard.tame(), and is not meant to run at its low priority
        flags = subprocess.CREATE_BREAKAWAY_FROM_JOB | subprocess.NORMAL_PRIORITY_CLASS
        self._run(LOAD_S, flags, "--update", str(os.getpid()), *self.arguments)
        self.step = "failed"                                # else it would have ended this dashboard
        self.changed()

    def _run(self, seconds, flags, *arguments):
        """What the EXE printed, or None if it failed."""
        try:
            # files instead of pipes: the new program inherits them, and a pipe would only end together with it
            with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
                code = subprocess.run([self.program, *arguments], stdin=subprocess.DEVNULL, stdout=output, stderr=errors, timeout=seconds,
                                      creationflags=subprocess.CREATE_NO_WINDOW | flags).returncode
                output.seek(0)
                errors.seek(0)
                if code == 0:
                    return output.read().decode("ascii", "replace").strip()
                log.warning("%s: %s", arguments[0], errors.read().decode("utf-8", "replace").strip() or f"exit code {code}")
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("%s: %r", arguments[0], error)
        return None
