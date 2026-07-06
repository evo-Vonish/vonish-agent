# SPDX-License-Identifier: AGPL-3.0-or-later
"""Headless shim for :py:mod:`flask_babel`.

The vendored searx fork runs without a Flask app, so translation is a no-op:
``gettext`` returns the msgid (interpolated with any variables) and the locale
is a fixed ``en``. Placed on ``sys.path`` ahead of site-packages by the
vonish_search service entrypoint so the vendored searx sources stay unpatched.
"""

import babel


def gettext(string, **variables):
    return string % variables if variables else string


def get_locale():
    return babel.Locale("en")


def format_date(date=None, format="medium"):  # noqa: A002 - mirrors flask_babel API
    return babel.dates.format_date(date, format, locale=get_locale())


def format_datetime(datetime=None, format="medium"):  # noqa: A002
    return babel.dates.format_datetime(datetime, format, locale=get_locale())


def format_decimal(number, format=None):  # noqa: A002
    return babel.numbers.format_decimal(number, format=format, locale=get_locale())
