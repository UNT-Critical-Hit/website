import pytest

from conftest import CAMPAIGN, campaign_json, flashes
from _utils.schedule import format_session_length, parse_session_length


def text(resp):
    return resp.get_data(as_text=True)


def edit(client, **form):
    return client.post(f"/admin/campaign/{CAMPAIGN}/edit", data=form)


def patched_fields(fake_api):
    patches = [call for call in fake_api.calls if call["method"] == "PATCH"]
    return patches[-1]["json"]["fields"] if patches else None


# session length

@pytest.mark.parametrize("hours, minutes, expected", [
    (3, 0, "3 hours"), (0, 45, "45 minutes"), (2, 30, "2 hours and 30 minutes"), (0, 0, ""),
])
def test_format_session_length_matches_creation_form(hours, minutes, expected):
    assert format_session_length(hours, minutes) == expected


@pytest.mark.parametrize("value, expected", [
    ("3 hours", (3, 0)), ("45 minutes", (0, 45)), ("2 hours and 30 minutes", (2, 30)), ("1 hour", (1, 0)),
    ("", (0, 0)), (None, (0, 0)), ("3-4 hours, depends", None), ("all evening", None),
])
def test_parse_session_length(value, expected):
    assert parse_session_length(value) == expected


def test_session_length_built_from_numbers(login, fake_api):
    edit(login("tok-officer"), session_hours="2", session_minutes="30")
    assert patched_fields(fake_api) == {"session_length": "2 hours and 30 minutes"}


def test_unchanged_session_length_not_sent(login, fake_api):
    client = login("tok-officer")
    edit(client, session_hours="3", session_minutes="0")  # fixture campaign is "3 hours"
    assert patched_fields(fake_api) is None


def test_blank_session_length_keeps_custom_value(login, fake_api):
    fake_api.respond("GET", rf"/campaigns/{CAMPAIGN}", 200, campaign_json(session_length="3-4 hours, depends"))
    client = login("tok-officer")
    page = text(client.get(f"/admin/campaign/{CAMPAIGN}"))
    assert 'Currently "3-4 hours, depends"' in page
    edit(client, session_hours="", session_minutes="")
    assert patched_fields(fake_api) is None


@pytest.mark.parametrize("hours, minutes, message", [
    ("0", "0", "required unless the campaign is play-by-post"),
    ("2", "75", "0-59 minutes"),
    ("x", "0", "must be numbers"),
])
def test_session_length_validation(login, fake_api, hours, minutes, message):
    client = login("tok-officer")
    edit(client, session_hours=hours, session_minutes=minutes)
    assert patched_fields(fake_api) is None
    assert any(message in m for m in flashes(client))


def test_zero_session_length_allowed_for_play_by_post(login, fake_api):
    edit(login("tok-officer"), location="Play-By-Post (Text-based)", session_hours="0", session_minutes="0",
         meeting_frequency="")
    fields = patched_fields(fake_api)
    assert fields["session_length"] == "" and fields["location"] == "Play-By-Post (Text-based)"


def test_session_inputs_prefilled(login):
    page = text(login("tok-officer").get(f"/admin/campaign/{CAMPAIGN}"))
    assert 'name="session_hours"' in page and 'value="3"' in page
    assert 'name="session_length"' not in page


# one-shot vs recurring

def test_switch_to_one_shot_clears_day(login, fake_api):
    edit(login("tok-officer"), meeting_frequency="Once (one-shot)", meeting_day="Friday", meeting_date="2027-01-08")
    assert patched_fields(fake_api) == {"meeting_frequency": "Once (one-shot)", "meeting_date": "2027-01-08",
                                        "meeting_day": ""}


def test_switch_to_recurring_clears_date(login, fake_api):
    fake_api.respond("GET", rf"/campaigns/{CAMPAIGN}", 200,
                     campaign_json(meeting_frequency="Once (one-shot)", meeting_day="", meeting_date="2027-01-08"))
    edit(login("tok-officer"), meeting_frequency="Once every week", meeting_day="Monday", meeting_date="2027-01-08")
    assert patched_fields(fake_api) == {"meeting_frequency": "Once every week", "meeting_day": "Monday",
                                        "meeting_date": ""}


def test_hidden_date_ignored_for_recurring(login, fake_api):
    edit(login("tok-officer"), meeting_frequency="Once every week", meeting_day="Friday", meeting_date="2027-01-08")
    assert patched_fields(fake_api) is None


def test_bot_schedule_error_shown(login, fake_api):
    fake_api.respond("PATCH", rf"/campaigns/{CAMPAIGN}", 400, {"error": "One-shots need a meeting date"})
    client = login("tok-officer")
    edit(client, meeting_frequency="Once (one-shot)", meeting_date="")
    assert "One-shots need a meeting date" in flashes(client)


def test_frequency_options_match_creation_form(login):
    page = text(login("tok-officer").get(f"/admin/campaign/{CAMPAIGN}"))
    for option in ("Once (one-shot)", "Once every week", "Once every other week", "Once a month"):
        assert f'value="{option}"' in page
    assert "<option selected>Friday</option>" in page


def test_creation_form_thursday_value():
    with open("api/templates/create.html") as f:
        page = f.read()
    assert '<option value="Thursday">Thursday</option>' in page
    assert '<option value="Wednesday">Thursday</option>' not in page


# history and approving officer

def test_campaign_page_shows_edit_history(login):
    page = text(login("tok-officer").get(f"/admin/campaign/{CAMPAIGN}"))
    assert "Edit history" in page and "Officer Olivia" in page and "Edited details" in page
    assert "2026-01-01 00:00 UTC" in page
    assert "meeting date:" in page and "(blank)" in page and "PF2e" in page


def test_admin_shows_recent_activity_including_ended(login):
    page = text(login("tok-officer").get("/admin/"))
    assert "Recent activity" in page
    assert "Old Campaign" in page and "(ended)" in page and "wrapped up" in page and "API token" in page


def test_request_history_shows_handling_officer(login, fake_api):
    fake_api.pending = [{"id": 8, "campaign": CAMPAIGN, "requester": 100, "requester_name": "The DM",
                         "action": "pause", "elaboration": "", "new_player_count": None, "status": "approved",
                         "resolved_by": 500, "resolved_by_name": "Officer Olivia"}]
    page = text(login("tok-officer").get(f"/admin/campaign/{CAMPAIGN}"))
    assert "Handled by" in page and "Officer Olivia" in page and "The DM" in page


def test_officer_who_left_shown_by_id(login, fake_api):
    fake_api.pending = [{"id": 8, "campaign": CAMPAIGN, "requester": 100, "requester_name": None,
                         "action": "pause", "elaboration": "", "new_player_count": None, "status": "denied",
                         "resolved_by": 123456, "resolved_by_name": None}]
    page = text(login("tok-officer").get(f"/admin/campaign/{CAMPAIGN}"))
    assert "<code>123456</code>" in page


def test_names_are_escaped(login, fake_api):
    fake_api.history[0]["actor_name"] = "<script>alert(1)</script>"
    page = text(login("tok-officer").get(f"/admin/campaign/{CAMPAIGN}"))
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
