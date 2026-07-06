# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shim for :py:mod:`flask.ctx` — headless service never has a request context."""


def has_request_context():
    return False
