"""
Test fixtures for the website. The bot API is replaced by FakeBotAPI, which answers requests from canned handlers
and records every call. Discord login (zenora) and Firestore aren't used: DEBUG=1 skips Firestore and
get_current_user is replaced with one that reads the user from the session token.
"""
import json
import os
import re
import sys
import types

import pytest

os.environ.update(DEBUG="1", FLASK_SECRET_KEY="test")

# zenora and firebase_admin are only needed against real Discord/Firestore, stub the imports
zenora = types.ModuleType("zenora")
zenora.APIClient = lambda *args, **kwargs: None
zenora.OwnUser = object
zenora.exceptions = types.SimpleNamespace(BadTokenError=Exception)
sys.modules["zenora"] = zenora
sys.modules["zenora.exceptions"] = zenora.exceptions
firebase_admin = types.ModuleType("firebase_admin")
firebase_admin.credentials = firebase_admin.firestore = types.SimpleNamespace(client=None)
firebase_admin.initialize_app = lambda *args: None
sys.modules["firebase_admin"] = firebase_admin

from flask import session  # noqa: E402

from _utils import bot_api  # noqa: E402
from api import index  # noqa: E402

CAMPAIGN = 10
DM, PLAYER, OFFICER = 100, 200, 500
TOKENS = {"tok-dm": DM, "tok-player": PLAYER, "tok-officer": OFFICER}


def campaign_json(**overrides):
    campaign = {"id": CAMPAIGN, "name": "Test Campaign", "dm": DM, "dm_username": "dm", "dm_nickname": "The DM",
                "min_players": 3, "max_players": 5, "current_players": 1, "locked": 0, "paused": 0,
                "info_message": "desc", "location": "Online", "playstyle": "", "session_length": "3 hours",
                "meeting_frequency": "Once every week", "meeting_day": "Friday", "meeting_time": "18:00",
                "meeting_date": "", "system": "5e", "new_player_friendly": "Yes", "date_created": 0,
                "players": [PLAYER], "waitlist": []}
    campaign.update(overrides)
    return campaign


def user_json(user_id):
    return {"id": user_id, "name": f"user{user_id}", "first_name": "First", "last_name": "Last",
            "officer": user_id == OFFICER, "developer": False, "verified": True, "joined": "2024-01-01",
            "campaigns_dm": [CAMPAIGN] if user_id == DM else [],
            "campaigns_player": [CAMPAIGN] if user_id == PLAYER else []}


class FakeResponse:
    def __init__(self, status, data):
        self.status_code = status
        # the bot double-encodes most responses, mimic that
        self._data = json.dumps(data)

    def json(self):
        return self._data


class FakeBotAPI:
    """Stands in for requests.request inside _utils.bot_api"""

    def __init__(self):
        self.calls = []
        self.overrides = {}
        self.pending = [{"id": 7, "campaign": CAMPAIGN, "requester": DM, "requester_name": "The DM",
                         "action": "lock", "elaboration": "full", "new_player_count": None, "status": "pending",
                         "resolved_by": None, "resolved_by_name": None}]
        self.history = [
            {"id": 2, "campaign": CAMPAIGN, "campaign_name": "Test Campaign", "actor": OFFICER,
             "actor_name": "Officer Olivia", "action": "edit", "created": 1767225600,
             "details": json.dumps({"system": ["5e", "PF2e"], "meeting_date": ["", "2027-01-08"]})},
            {"id": 1, "campaign": 99, "campaign_name": "Old Campaign", "actor": 0, "actor_name": None,
             "action": "end", "created": 1767225000, "details": json.dumps({"reason": "wrapped up"})},
        ]

    def respond(self, method, path_regex, status, data):
        """Makes the next matching call return this instead of the default"""
        self.overrides[(method, path_regex)] = (status, data)

    def __call__(self, method, url, json=None, headers=None, timeout=None):
        path = url.removeprefix(bot_api.API_URL)
        self.calls.append({"method": method, "path": path, "json": json, "headers": headers or {}})
        for (override_method, regex), result in self.overrides.items():
            if override_method == method and re.fullmatch(regex, path):
                return FakeResponse(*result)
        return FakeResponse(*self.default(method, path, json))

    def default(self, method, path, body):
        if method == "GET":
            if path == "/campaigns" or path.startswith("/campaigns/getmany/"):
                return 200, [campaign_json()]
            if re.fullmatch(r"/campaigns/\d+", path):
                return 200, campaign_json()
            if re.fullmatch(r"/campaigns/\d+/roster", path):
                return 200, {"players": [{"id": PLAYER, "username": "player", "nickname": "Player",
                                          "in_discord": True}], "waitlist": []}
            if path == "/requests" or re.fullmatch(r"/campaigns/\d+/requests", path):
                return 200, self.pending
            if path.startswith("/history") or re.fullmatch(r"/campaigns/\d+/history", path):
                return 200, self.history
            if m := re.fullmatch(r"/users/(\d+)/requests", path):
                return 200, [r for r in self.pending if r["requester"] == int(m.group(1))]
            if m := re.fullmatch(r"/users/(\d+)", path):
                return 200, user_json(int(m.group(1)))
        return 200, {"success": True}

    def last(self, method=None):
        return [c for c in self.calls if method is None or c["method"] == method][-1]


@pytest.fixture
def fake_api(monkeypatch):
    fake = FakeBotAPI()
    monkeypatch.setattr(bot_api.requests, "request", fake)
    return fake


@pytest.fixture
def app(monkeypatch, fake_api):
    def current_user():
        if "token" not in session:
            return True, None
        user_id = TOKENS[session["token"]]
        return True, types.SimpleNamespace(id=user_id, username=f"user{user_id}", name=f"user{user_id}",
                                           avatar_url="")

    monkeypatch.setattr(index, "get_current_user", current_user)
    index.app.config["TESTING"] = True
    return index.app


@pytest.fixture
def login(app):
    def as_user(token=None):
        client = app.test_client()
        if token:
            with client.session_transaction() as s:
                s["token"] = token
                s["username"] = "user"
        return client
    return as_user


def flashes(client):
    with client.session_transaction() as s:
        return [message for _, message in s.get("_flashes", [])]
