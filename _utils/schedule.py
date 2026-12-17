import re

ONE_SHOT = "Once (one-shot)"
TEXT_BASED = "Play-By-Post (Text-based)"
# same options as the campaign creation form
FREQUENCIES = [ONE_SHOT, "Once every week", "Once every other week", "Once a month"]
WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

_SESSION_LENGTH = re.compile(r"^\s*(?:(\d+)\s*hours?)?\s*(?:and\s*)?(?:(\d+)\s*minutes?)?\s*$", re.IGNORECASE)


def format_session_length(hours, minutes):
    """Builds the session length string the same way send_new_campaign does, e.g. "2 hours and 30 minutes" """
    if hours == 0 and minutes == 0:
        return ""
    if hours == 0:
        return "{0} minutes".format(minutes)
    if minutes == 0:
        return "{0} hours".format(hours)
    return "{0} hours and {1} minutes".format(hours, minutes)


def parse_session_length(value):
    """Returns (hours, minutes) for strings made by format_session_length, or None if it's something custom"""
    if not value:
        return 0, 0
    match = _SESSION_LENGTH.match(value)
    if not match or not any(match.groups()):
        return None
    return int(match.group(1) or 0), int(match.group(2) or 0)


def is_text_based(location):
    return "text-based" in (location or "").lower()
