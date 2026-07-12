"""Multi-hub patched Insteon frontend (based on 0.4.0)."""
from .constants import FILE_HASH

def locate_dir():
    return __path__[0]

def get_build_id(is_dev):
    if is_dev:
        return "dev"
    return FILE_HASH
