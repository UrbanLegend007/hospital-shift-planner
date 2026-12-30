# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""The diary of the application. It stays on the disk, so the work can be analysed even after a crash."""
import os
import threading
from datetime import datetime

LAST_RECORD = "application closed correctly"


class RunLog:
    """Every start of the application has its own file, so two running applications do not disturb each other."""

    def __init__(self, folder):
        folder.mkdir(exist_ok=True)
        self.name = f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{os.getpid()}"
        self.file = open(folder / f"{self.name}.log", "a", encoding="utf-8")
        self.lock = threading.Lock()

    def write(self, text):
        """Write one record: time | thread | event."""
        with self.lock:  # two threads write here, their records must not be mixed
            self.file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S.%f} | {threading.current_thread().name} | {text}\n")
            self.file.flush()

    def save_to_disk(self):
        """Force the operating system to really store the records, so they survive even its restart."""
        os.fsync(self.file.fileno())

    def close(self):
        self.write(LAST_RECORD)
        self.save_to_disk()
        self.file.close()


def describe_old_logs(folder, current_name, number_of_logs):
    """Return one line about each of the last runs, the newest first."""
    paths = sorted((path for path in folder.glob("*.log") if path.stem != current_name), reverse=True)
    descriptions = []
    for path in paths[:number_of_logs]:
        records = path.read_text(encoding="utf-8", errors="replace").splitlines() or ["empty file"]
        ending = "ended correctly" if records[-1].endswith(LAST_RECORD) else \
            f"DID NOT END CORRECTLY (or is still running in another window), last record: {records[-1]}"
        descriptions.append(f"{path.name}: {ending}")
    return descriptions
