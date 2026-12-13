"""coachkit: a coach for any skill, given a domain that knows the skill.

The domain (a :class:`coachkit.domain.Domain`) says what the learner did and what went wrong;
coachkit decides what to practise, when each item comes back, what today holds, and whether a
block of training worked. It knows nothing about any one domain: chess is the first, through
chess's ``ChessDomain``.

=====================  ==========================================================================
Module                 For
=====================  ==========================================================================
``domain``             The protocol a domain implements, and the shapes it returns
``spacing``            When a practice item comes back (the ladder), from the attempt log alone
``store``              ``CoachStore(connect)``, ``SCHEMA[dialect]``, ``TABLES``, ``sqlite_connect``
``plan``               Today's plan, proposals, training blocks: start, advance, verdict
``evidence``           What one performance did for a block, the trend, rates in words
``day``                Steps toward a daily goal, and a streak that forgives a day a week
``habits``             In-the-moment questions the domain names, kept as answers
``lessons``            Finished lesson levels and their best result
``push``, ``reminder``  The daily Web Push reminder (needs pyjwt[crypto], httpx, anyio)
=====================  ==========================================================================

Everything but ``push`` and ``reminder`` is standard library only. See README.md.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

try:
    __version__: str | None = _version("montymi-coachkit")
except PackageNotFoundError:
    __version__ = None
