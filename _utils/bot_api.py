import json
import os

import requests
from flask import session

API_URL = os.environ.get("BOT_API_URL", "https://api.midnight.wtf")
TIMEOUT = 15


class BotAPIError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def call(method, path, body=None):
    """
    Calls the bot API as the logged-in user. The user's Discord OAuth token is sent as a bearer token and the bot
    decides what they're allowed to do from their Discord roles, so no API secret is needed here.
    Returns the decoded response, raises BotAPIError on an error status and requests exceptions if the bot is down.
    """
    headers = {}
    if session.get('token'):
        headers['Authorization'] = 'Bearer ' + session['token']
    resp = requests.request(method, API_URL + path, json=body, headers=headers, timeout=TIMEOUT)
    data = decode(resp)
    if resp.status_code >= 400:
        message = "Unknown error"
        if isinstance(data, dict):
            message = data.get('error') or data.get('detail') or data.get('message') or message
        raise BotAPIError(resp.status_code, str(message))
    return data


def decode(resp):
    # most bot endpoints return a JSON-encoded string, so the body is decoded twice
    try:
        data = resp.json()
    except requests.exceptions.JSONDecodeError:
        return None
    if isinstance(data, str):
        try:
            return json.loads(data)
        except ValueError:
            return data
    return data
