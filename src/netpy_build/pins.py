"""pins.json: every input of a NetPy build, by address, exact commit and checksum."""
import hashlib
import json
from pathlib import Path

from .paths import REPO


class PinError(SystemExit):
    pass


def load(path: Path = REPO / 'pins.json') -> dict:
    return json.loads(Path(path).read_text())


def digest(path, algo: str = 'sha256') -> str:
    h = hashlib.new(algo)
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def check(pin: dict, path) -> None:
    """Refuse unless the file matches every checksum the pin gives (SHA-512, SHA-256, SHA-1)."""
    found = False
    for algo in ('sha512', 'sha256', 'sha1'):
        if algo in pin:
            found = True
            if digest(path, algo) != pin[algo]:
                raise PinError('refused: %s does not match its %s in pins.json' % (Path(path).name, algo))
    if not found:
        raise PinError('refused: the pin for %s gives no checksum' % Path(path).name)
