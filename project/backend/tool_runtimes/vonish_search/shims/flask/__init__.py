# SPDX-License-Identifier: AGPL-3.0-or-later
"""Headless shim for the :py:mod:`flask` symbols the vendored searx fork touches.

There is no Flask app and no per-request context in the vonish_search service;
``copy_current_request_context`` degrades to identity, and the ``Request``
class exists only so ``isinstance``/type-hint machinery keeps working.
"""


def copy_current_request_context(func):
    return func


def has_request_context():
    return False


class Request:  # minimal stand-in for flask.Request
    remote_addr = "127.0.0.1"
    headers: dict = {}

    def _get_current_object(self):
        return self


request = None
g = None
