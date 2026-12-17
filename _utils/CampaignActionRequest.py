import requests
from _utils.bot_api import call, BotAPIError
from _utils.db import submit_report

# action key -> the bot's CampaignAction value
DM_ACTIONS = {
    'end': "End a campaign as a Dungeon Master",
    'pause': "Pause a campaign as a Dungeon Master",
    'resume': "Resume a campaign as a Dungeon Master",
    'lock': "Lock a campaign as a Dungeon Master",
    'unlock': "Unlock a campaign as a Dungeon Master",
    'update': "Update Max Player Count as a Dungeon Master",
}
PLAYER_ACTIONS = {
    'leave': "Leave a campaign as a player",
}
ACTIONS = {**DM_ACTIONS, **PLAYER_ACTIONS}

ACTION_LABELS = {
    'end': "End campaign",
    'pause': "Pause campaign",
    'resume': "Resume campaign",
    'lock': "Lock campaign",
    'unlock': "Unlock campaign",
    'update': "Change max players",
    'leave': "Leave campaign",
}


def submit_action_request(campaign_id, action, elaboration, new_player_count, db, user):
    """
    Asks the officers to approve an action on a campaign. The bot works out who is asking from the login token,
    so only the action details are sent. Returns an error message, or None on success.
    """
    data = {
        'action': ACTIONS[action],
        'elaboration': elaboration,
        'new_player_count': new_player_count,
    }
    try:
        call("POST", "/campaigns/{id}/action".format(id=campaign_id), data)
        return None
    except BotAPIError as ex:
        if ex.status >= 500:
            submit_report(db, "submit_action_request", "Response code: " + str(ex.status), user)
        return ex.message
    except requests.exceptions.RequestException as ex:
        submit_report(db, "submit_action_request", str(ex), user)
        return "Could not reach the bot. Please inform an officer that the bot is down."


def get_user_requests(user_id):
    try:
        return call("GET", "/users/{id}/requests".format(id=user_id))
    except (requests.exceptions.RequestException, BotAPIError):
        return []
