"""Explicit owner gates. Neither environment flags nor preview evidence grant approval."""
import json
import os
from pathlib import Path

PATH=Path(__file__).parent/'config'/'weight_policy.json'


def read():
    try:
        value=json.loads(PATH.read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}


def estimates_enabled():
    return read().get('o5_owner_approved') is True and os.getenv('WEIGHT_ESTIMATES','0')=='1'


def late_edits_approved():
    return read().get('late_edit_owner_approved') is True
