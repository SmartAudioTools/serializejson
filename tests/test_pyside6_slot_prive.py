# Relecture du 29/12/2026 : SEC-7 refusait les slots « _privés » à la relecture,
# alors que l'écrivain les écrit — un document Qt légitime ne se relisait plus.
import os
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")

SCRIPT = r'''
import sys
sys.path.insert(0, "tests")
import conftest
import serializejson
from serializejson.plugins import serializejson_PyQt5_PySide2 as greffon
from PySide6 import QtWidgets
app = QtWidgets.QApplication([])

class W(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.b = QtWidgets.QPushButton(self)
        self.n = 0
        self.b.clicked.connect(self._clic)

    def _clic(self):
        self.n += 1

s = serializejson.dumps(W())
assert "_clic" in s, s
w = serializejson.loads(s, authorized_classes=[W, "QtWidgets.QPushButton"])
w.b.click()
print("OK", w.n)
'''


def test_slot_prive_relu():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True,
                       text=True, env=env, timeout=120,
                       cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert r.returncode == 0 and r.stdout.split()[:1] == ["OK"], r.stdout + r.stderr[-2000:]
    assert int(r.stdout.split()[1]) >= 1
