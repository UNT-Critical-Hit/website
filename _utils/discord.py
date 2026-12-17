import requests
from _utils.Campaign import Campaign
from _utils.User import User
from _utils.bot_api import call, BotAPIError
from _utils.db import submit_report
from zenora import OwnUser
from firebase_admin import firestore

BOT_DOWN = "Connection to the bot timed out. Please inform an officer that the bot is down."
LOGIN_EXPIRED = "Your login has expired. Please <a href=\"/login/\">log in again</a>."


def get_campaigns_by_id(db: firestore.client, user: OwnUser, ids: list):
    try:
        data = call("GET", "/campaigns/getmany/" + str(ids))
    except (requests.exceptions.RequestException, BotAPIError) as ex:
        submit_report(db, "get_campaigns_by_id", str(ex), user)
        return None, BOT_DOWN
    if not data:  # the bot returns {} for an empty id list
        return [], None
    return [generate_struct(campaign, Campaign) for campaign in data], None


def get_campaigns(db: firestore.client, user: OwnUser):
    try:
        data = call("GET", "/campaigns")
    except (requests.exceptions.RequestException, BotAPIError) as ex:
        submit_report(db, "get_campaigns", str(ex), user)
        return None, BOT_DOWN
    campaigns = [generate_struct(campaign, Campaign) for campaign in data]
    campaigns.reverse()
    return campaigns, None


def generate_struct(dict_: dict, cls: type):
    """
    Generates a struct from a dict
    Usage: generate_struct({"name": "test"}, CampaignInfo) --> CampaignInfo(name="test")
    Usage: generate_struct({"name": "test"}, UserInfo) --> UserInfo(name="test")
    :param dict_: The dict to generate from
    :param cls: The class to generate
    :return: The generated struct
    """
    obj = cls()
    for key, value in dict_.items():
        setattr(obj, key, value)
    return obj


def get_campaign(id: int, db: firestore.client, user: OwnUser = None):
    try:
        data = call("GET", "/campaigns/" + str(id))
    except requests.exceptions.RequestException as ex:
        submit_report(db, "get_campaign", str(ex), user)
        return None, BOT_DOWN
    except BotAPIError as ex:
        submit_report(db, "get_campaign", "Bot returned {0} for campaign {1}".format(ex.status, id), user)
        return None, "Campaign not found. Please ensure that you are applying for a valid campaign."
    return generate_struct(data, Campaign), None


def get_user(id: int, db: firestore.client, current_user: OwnUser):
    try:
        return generate_struct(call("GET", "/users/" + str(id)), User), None
    except requests.exceptions.RequestException as ex:
        submit_report(db, "get_user", str(ex), current_user)
        return None, BOT_DOWN
    except BotAPIError as ex:
        submit_report(db, "get_user", "Response code: {0}".format(ex.status), current_user)
        if ex.status == 401:
            return None, LOGIN_EXPIRED
        return None, "An unknown error occured. Please reach out to an officer for help."
    except Exception as ex:
        submit_report(db, "get_user", "Unknown error: {0}".format(str(ex)))
        return None, "An unknown error occured. Please reach out to an officer for help."


def update_user(id: int, db: firestore.client, user: User):
    data = {
        'first_name': user.first_name,
        'last_name': user.last_name,
        'id': user.id,
        'unt_email': user.unt_email,
        'unt_student': user.unt_student
    }
    try:
        call("POST", "/users/{id}/update".format(id=id), data)
        return True
    except (requests.exceptions.RequestException, BotAPIError) as ex:
        submit_report(db, "update_user", str(ex), user)
        return False


# creating a profile is the same call as updating one
create_user = update_user
