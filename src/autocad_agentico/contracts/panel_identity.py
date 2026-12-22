"""Persistent panel identity payload; no CAD or service dependency."""

from uuid import UUID

from autocad_agentico.contracts.errors import CadError, CadErrorCode

APPID = "AGCAD_PANEL_ID"
VERSION = "PANEL-1"


def _fail(message):
    raise CadError(CadErrorCode.VALIDATION_FAILED, message)


def validate_stamp(tags):
    if (
        not isinstance(tags, (tuple, list))
        or len(tags) != 8
        or any(
            c != 1000 or not isinstance(v, str) or not v or len(v.encode("utf8")) > 255
            for c, v in tags
        )
        or tags[0][1] != VERSION
    ):
        _fail("invalid panel identity payload")
    try:
        if str(UUID(tags[1][1])) != tags[1][1]:
            _fail("noncanonical panel UUID")
    except (ValueError, AttributeError, TypeError):
        _fail("invalid panel UUID")
    for _, value in tags[-2:]:
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            _fail("invalid panel revision/link hash")
