from __future__ import annotations

import argparse

type Commands = argparse._SubParsersAction[argparse.ArgumentParser]


def positive(text: str) -> int:
    """Argument type for counts."""
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be a whole number, 1 or more, not '{text}'")
    return value


def port(text: str) -> int:
    """Argument type for a TCP port; 0 asks the system for a free one."""
    try:
        value = int(text)
    except ValueError:
        value = -1
    if not 0 <= value <= 65535:
        raise argparse.ArgumentTypeError(f"must be a whole number from 0 to 65535, not '{text}'")
    return value
