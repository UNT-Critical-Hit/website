import pytest

from conftest import CAMPAIGN, DM, flashes


def text(resp):
    return resp.get_data(as_text=True)


# talking to the bot

def test_api_calls_send_user_token_as_bearer(login, fake_api):
    login("tok-dm").get("/user_dashboard/")
    assert fake_api.calls
    for call in fake_api.calls:
        assert call["headers"].get("Authorization") == "Bearer tok-dm"
        assert "auth=" not in call["path"]


def test_anonymous_calls_send_no_token(login, fake_api):
    login().get("/campaigns/")
    assert fake_api.calls and all("Authorization" not in call["headers"] for call in fake_api.calls)


# access control

def test_admin_requires_login(login):
    resp = login().get("/admin/")
    assert resp.status_code == 302 and resp.location.endswith("/login/")


def test_admin_refuses_non_officers(login):
    assert "only available to officers" in text(login("tok-dm").get("/admin/"))


def test_admin_post_refuses_non_officers(login, fake_api):
    login("tok-dm").post(f"/admin/campaign/{CAMPAIGN}/manage/lock")
    assert not any(call["method"] == "POST" for call in fake_api.calls)


def test_admin_link_only_for_officers(login):
    officer = login("tok-officer")
    officer.get("/admin/")
    assert 'href="/admin/"' in text(officer.get("/about/"))
    assert 'href="/admin/"' not in text(login("tok-dm").get("/about/"))


# dashboard requests

def test_dashboard_shows_dm_and_player_actions(login):
    assert "Request a change" in text(login("tok-dm").get("/user_dashboard/"))
    assert "Leave campaign" in text(login("tok-player").get("/user_dashboard/"))


def test_dashboard_shows_pending_badge(login):
    assert "request-pending" in text(login("tok-dm").get("/user_dashboard/"))


def test_dm_request_sends_action_and_reason(login, fake_api):
    client = login("tok-dm")
    resp = client.post(f"/user_dashboard/request/{CAMPAIGN}", data={"action": "lock", "elaboration": " full "})
    assert resp.status_code == 302
    call = fake_api.last("POST")
    assert call["path"] == f"/campaigns/{CAMPAIGN}/action"
    assert call["json"] == {"action": "Lock a campaign as a Dungeon Master", "elaboration": "full",
                            "new_player_count": None}
    assert any("sent to the officers" in message for message in flashes(client))


def test_update_request_sends_count(login, fake_api):
    login("tok-dm").post(f"/user_dashboard/request/{CAMPAIGN}",
                         data={"action": "update", "new_player_count": "6", "elaboration": ""})
    assert fake_api.last("POST")["json"]["new_player_count"] == 6


def test_request_error_is_shown(login, fake_api):
    fake_api.respond("POST", r"/campaigns/\d+/action", 403, {"error": "Only the campaign's DM can request this"})
    client = login("tok-player")
    client.post(f"/user_dashboard/request/{CAMPAIGN}", data={"action": "lock", "elaboration": ""})
    assert "Only the campaign's DM can request this" in flashes(client)


def test_unknown_request_action_not_sent(login, fake_api):
    client = login("tok-dm")
    client.post(f"/user_dashboard/request/{CAMPAIGN}", data={"action": "delete_everything"})
    assert not any(call["method"] == "POST" for call in fake_api.calls)
    assert "Unknown action." in flashes(client)


# admin pages

def test_admin_lists_campaigns_and_pending(login):
    page = text(login("tok-officer").get("/admin/"))
    assert "Test Campaign" in page and "/admin/requests/7/approve" in page


def test_admin_campaign_page(login):
    page = text(login("tok-officer").get(f"/admin/campaign/{CAMPAIGN}"))
    assert "Add a player by Discord ID" in page and "Player" in page


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_resolve_request(login, fake_api, decision):
    resp = login("tok-officer").post(f"/admin/requests/7/{decision}")
    assert fake_api.last("POST")["path"] == f"/requests/7/{decision}"
    assert resp.location.endswith("/admin/")


def test_resolve_request_returns_to_campaign_page(login):
    resp = login("tok-officer").post("/admin/requests/7/approve", data={"next": f"/admin/campaign/{CAMPAIGN}"})
    assert resp.location.endswith(f"/admin/campaign/{CAMPAIGN}")


def test_resolve_request_blocks_open_redirect(login):
    resp = login("tok-officer").post("/admin/requests/7/approve", data={"next": "https://evil.example/"})
    assert resp.location.endswith("/admin/")


def test_edit_sends_only_changed_fields(login, fake_api):
    client = login("tok-officer")
    client.post(f"/admin/campaign/{CAMPAIGN}/edit",
                data={"name": "Test Campaign", "system": "PF2e", "max_players": "6", "meeting_date": ""})
    call = fake_api.last("PATCH")
    assert call["path"] == f"/campaigns/{CAMPAIGN}"
    assert call["json"] == {"fields": {"system": "PF2e", "max_players": 6}}


def test_edit_rejects_bad_player_count(login, fake_api):
    client = login("tok-officer")
    client.post(f"/admin/campaign/{CAMPAIGN}/edit", data={"max_players": "0"})
    assert not any(call["method"] == "PATCH" for call in fake_api.calls)
    assert any("positive number" in message for message in flashes(client))


def test_edit_with_no_changes(login, fake_api):
    client = login("tok-officer")
    client.post(f"/admin/campaign/{CAMPAIGN}/edit", data={"system": "5e"})
    assert not any(call["method"] == "PATCH" for call in fake_api.calls)
    assert "Nothing changed." in flashes(client)


def test_manage_action(login, fake_api):
    login("tok-officer").post(f"/admin/campaign/{CAMPAIGN}/manage/update", data={"new_player_count": "7"})
    call = fake_api.last("POST")
    assert call["path"] == f"/campaigns/{CAMPAIGN}/manage/update"
    assert call["json"] == {"reason": None, "new_player_count": 7}


def test_manage_end_returns_to_admin(login, fake_api):
    resp = login("tok-officer").post(f"/admin/campaign/{CAMPAIGN}/manage/end", data={"reason": "done"})
    assert fake_api.last("POST")["json"]["reason"] == "done"
    assert resp.location.endswith("/admin/")


def test_manage_unknown_action_not_sent(login, fake_api):
    login("tok-officer").post(f"/admin/campaign/{CAMPAIGN}/manage/leave")
    assert not any(call["method"] == "POST" for call in fake_api.calls)


def test_add_player(login, fake_api):
    client = login("tok-officer")
    client.post(f"/admin/campaign/{CAMPAIGN}/players/add", data={"user_id": "abc"})
    assert not any(call["method"] == "POST" for call in fake_api.calls)
    client.post(f"/admin/campaign/{CAMPAIGN}/players/add", data={"user_id": "999", "force": "on"})
    call = fake_api.last("POST")
    assert call["path"] == f"/campaigns/{CAMPAIGN}/players/999" and call["json"] == {"force": True}


def test_remove_player(login, fake_api):
    login("tok-officer").post(f"/admin/campaign/{CAMPAIGN}/players/{DM}/remove")
    assert fake_api.last("DELETE")["path"] == f"/campaigns/{CAMPAIGN}/players/{DM}"


def test_expired_login_flashes_permission_error(login, fake_api):
    fake_api.respond("POST", r"/campaigns/\d+/manage/\w+", 401, {"error": "Unauthorized"})
    client = login("tok-officer")
    client.post(f"/admin/campaign/{CAMPAIGN}/manage/lock")
    assert any("login has expired" in message for message in flashes(client))
