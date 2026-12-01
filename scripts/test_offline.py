#!/usr/bin/env python3
"""Run the entire Finance contract suite with network sockets disabled."""
from contextlib import ExitStack
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch


def forbidden_network(*args, **kwargs):
    raise AssertionError('Offline test attempted an unmocked network connection')


def main():
    root = Path(__file__).resolve().parents[1]
    for entry in (str(root / 'scripts'), str(root)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    with ExitStack() as stack:
        for target in ('connect', 'connect_ex'):
            stack.enter_context(patch.object(socket.socket, target, forbidden_network))
        stack.enter_context(patch.object(socket, 'create_connection', forbidden_network))
        suite = unittest.defaultTestLoader.discover(str(root / 'tests'))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
