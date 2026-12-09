#!/usr/bin/env python3
"""Run the entire Finance contract suite with external network connections disabled."""
from contextlib import ExitStack
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch


def forbidden_network(*args, **kwargs):
    raise AssertionError('Offline test attempted an unmocked network connection')


def local_only(original, *, socket_method=False):
    """Permit literal loopback for in-process mock servers, never external hosts."""
    def guarded(*args, **kwargs):
        index = 1 if socket_method else 0
        address = args[index] if len(args) > index else kwargs.get('address')
        if isinstance(address, tuple) and address[0] in ('127.0.0.1', '::1'):
            return original(*args, **kwargs)
        return forbidden_network(*args, **kwargs)
    return guarded


def main():
    root = Path(__file__).resolve().parents[1]
    for entry in (str(root / 'scripts'), str(root)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    with ExitStack() as stack:
        for target in ('connect', 'connect_ex'):
            stack.enter_context(patch.object(socket.socket, target, local_only(getattr(socket.socket, target), socket_method=True)))
        stack.enter_context(patch.object(socket, 'create_connection', local_only(socket.create_connection)))
        suite = unittest.defaultTestLoader.discover(str(root / 'tests'))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
