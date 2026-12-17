
import json
import os
from datetime import datetime, timezone
from urllib import parse

import zenora.exceptions
from firebase_admin import credentials, firestore, initialize_app
import requests
from flask import Flask, render_template, request, session, redirect, flash, url_for
from markupsafe import Markup
from zenora import APIClient

from _utils.bot_api import call, BotAPIError
from _utils.CampaignActionRequest import (DM_ACTIONS, PLAYER_ACTIONS, ACTION_LABELS, submit_action_request,
                                          get_user_requests)
from _utils.db import logged_in, submit_report
from _utils.discord import get_campaigns, get_campaign, get_user, get_campaigns_by_id, update_user
from _utils.form import submit_player, submit_dm, send_new_campaign, send_new_application
from _utils.messages import get_apply_message, get_create_message
from _utils.officers import parse_data
from _utils.schedule import (ONE_SHOT, FREQUENCIES, WEEKDAYS, format_session_length, parse_session_length,
                             is_text_based)

if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '..', 'testing.env'))

# env variables
# For testing purposes, you can set these variables in a testing.env file or directly in your environment

DEBUG = int(os.environ.get("DEBUG", 0))
FLASK_SECRET_KEY = os.environ.get('FLASK_SECRET_KEY')

TOKEN = os.environ.get('TOKEN')
CLIENT_SECRET = os.environ.get('CLIENT_SECRET')
DISCORD_CLIENT_ID = os.environ.get('DISCORD_CLIENT_ID')

# Initialize Flask app
app = Flask(__name__)
app.config["SECRET_KEY"] = FLASK_SECRET_KEY
# the session carries the user's Discord token, which the bot API trusts for officer actions. Lax keeps the cookie off
# cross-site form posts, so another site can't submit the admin forms on an officer's behalf.
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = not DEBUG
client = APIClient(TOKEN, client_secret=CLIENT_SECRET)

if not DEBUG:
    # Initialize Firestore DB
    FIREBASE_CRED = {}
    for key in ["type", "project_id", "private_key_id", "private_key", "client_email", "client_id",
                "auth_uri", "token_uri", "auth_provider_x509_cert_url", "client_x509_cert_url",
                "universe_domain"]:
        value = os.environ.get("FIREBASE_" + key.upper())
        if key == "private_key" and value is not None:
            # Replace literal \n with actual newlines
            value = value.replace('\\n', '\n')
        FIREBASE_CRED[key] = value

    cred = credentials.Certificate(FIREBASE_CRED)
    fs_app = initialize_app(cred)
    db = firestore.client()
else:
    db = None


def get_current_user():
    if 'token' in session:
        try:
            bearer_client = APIClient(session.get('token'), bearer=True)
        except zenora.exceptions.BadTokenError:
            submit_report(db, "get_current_user", "zenora.exceptions.BadTokenError: Invalid token has been passed")
            return False, render_template('message.html', current_user=None, header="Oh no!", message="Your token has expired. Please log in again.")
        except Exception as ex:
            submit_report(db, "get_current_user", "zenora: {0}".format(str(ex)))
            return False, render_template('message.html', current_user=None, header="Oh no!", message="An unknown error occured on login.")
        current_user = bearer_client.users.get_current_user()
        logged_in(current_user.id, db)
        return True, current_user
    else:
        return True, None

# PAGES
def page(template, kargs = {}): # used to not have to include all of the default parameters
    res, current_user = get_current_user()
    if not res:
        return current_user
    return render_template(template, current_user=current_user, **kargs)

@app.route('/')
def page_index():
    return page('home.html')

@app.route('/user_profile/')
def page_user_profile():
    if 'username' in session:
        res, current_user = get_current_user()
        if not res:
            session['url'] = '/user_profile/'
            redirect('/login/')
        user, error = get_user(current_user.id, db, current_user)
        if error:
            return page_message(error)
        return page('user_profile.html', {'user': user})
    else:
        session['url'] = '/user_profile/'
        return redirect('/login/')

@app.route('/user_dashboard/')
def page_user_dashboard():
    if 'username' in session:
        res, current_user = get_current_user()
        if not res:
            session['url'] = '/user_dashboard/'
            redirect('/login/')
        user, error = get_user(current_user.id, db, current_user)
        if not user:
            return page_message(error)
        campaigns_player, error = get_campaigns_by_id(db, current_user, user.campaigns_player)
        if error:
            return page_message(error)
        campaigns_dm, error = get_campaigns_by_id(db, current_user, user.campaigns_dm)
        if error:
            return page_message(error)
        # newest first, so the first match per campaign/action is the most recent request
        action_requests = get_user_requests(current_user.id)
        return page('user_dashboard.html', {'user_campaigns': campaigns_player, 'dm_campaigns': campaigns_dm,
                                            'action_requests': action_requests, 'action_labels': ACTION_LABELS})
    else:
        session['url'] = '/user_dashboard/'
        return redirect('/login/')

@app.route("/login/")
def page_login():
    redirect_uri = request.base_url.replace('login/','oauth/callback')
    oauth_url = f"https://discord.com/api/oauth2/authorize?client_id={DISCORD_CLIENT_ID}&redirect_uri={parse.quote(redirect_uri)}&response_type=code&scope=identify%20guilds%20guilds.members.read"
    return redirect(oauth_url)

@app.route("/logout/")
def page_logout():
    session.clear()
    return page_index()
    
@app.route("/message/")
def page_message(message = "", header = "Oh no!"):
    return page('message.html', {'header': header, 'message': Markup(message)})

@app.route("/oauth/callback")
def callback():
    code = request.args['code']
    redirect_uri = request.base_url
    access_token = client.oauth.get_access_token(code, redirect_uri).access_token
    
    session['token'] = access_token
    print(get_current_user())
    res, current_user = get_current_user()
    if res:
        session['username'] = current_user.username
        # only decides whether the Admin link is shown, the bot checks roles on every officer action
        user, _ = get_user(current_user.id, db, current_user)
        session['officer'] = bool(user and (user.officer or user.developer))
    if 'url' in session:
        return redirect(session['url'])

    return redirect("/")

@app.route("/campaigns/")
def page_campaigns():
    current_user = None
    if 'username' in session:
        res, current_user = get_current_user()
        if not res:
            session['url'] = '/user_profile/'
            redirect('/login/')
        user, error = get_user(current_user.id, db, current_user)
        if error:
            return page_message(error)
    else:
        user = None
    campaigns, error = get_campaigns(db, current_user)
    if not campaigns:
        return page_message(error)

    return page('campaigns.html', {'campaigns':campaigns, 'user': user})

@app.route("/apply/<campaign_id>")
def page_apply(campaign_id):
    res, current_user = get_current_user()
    if not res:
        return current_user
    if not current_user:
        session['url'] = "/apply/" + str(campaign_id)
        return redirect('/login/')
    user, error = get_user(current_user.id, db, current_user)
    if not user:
        return page_message(error)
    
    # check if profile is filled out
    if not user.first_name:
        return page('user_profile.html', {'user': user, 'message': 'Please fill out your user profile before applying for a campaign.'})

    reason = user.can_join()
    if not reason:
        campaign, error = get_campaign(campaign_id, db, current_user)
        if not campaign:
            return page_message(error)
        return page('apply.html', {'campaign':campaign, 'user': user})
    else:
        return page_message(message = "You don't have permission to perform this action. " + reason)
    
@app.route("/apply/<campaign_id>", methods=["POST"])
def post_apply(campaign_id):
    res, current_user = get_current_user()
    if not res:
        return current_user
    if not current_user:
        session['url'] = "/apply/" + str(campaign_id)
        return redirect('/login/')
    user, error = get_user(current_user.id, db, current_user)
    if not user:
        return page_message(error)
    reason = user.can_join()
    if not reason:
        campaign, error = get_campaign(campaign_id, db, current_user)
        if not campaign:
            return page_message(error)
        if not send_new_application(request.form, user, campaign, db):
            return page_message(message = "An unknown error occurred while submitting your application.")
        submit_player(request.form, user, campaign, db)
        header, message = get_apply_message(campaign)
        return page_message(message = message, header = header)
    else:
        return page_message(message = "You don't have permission to perform this action. " + reason)
    
@app.route("/create/")
def page_create():
    res, current_user = get_current_user()
    if not res:
        return current_user
    if not current_user:
        session['url'] = "/create/"
        return redirect('/login/')
    user, error = get_user(current_user.id, db, current_user)
    if not user:
        return page_message(error)
    
    # check if profile is filled out
    if not user.first_name:
        return page('user_profile.html', {'user': user, 'message': 'Please fill out your user profile before creating a campaign.'})

    reason = user.can_create(db)
    if not reason:
        print(user)
        return page('create.html', {'user': user})
    else:
        return page_message(message = "You don't have permission to perform this action. " + reason)
    
@app.route("/create/", methods=["POST"])
def post_create():
    res, current_user = get_current_user()
    if not res:
        return current_user
    if not current_user:
        session['url'] = "/create/"
        return redirect('/login/')
    user, error = get_user(current_user.id, db, current_user)
    if not user:
        return page_message(error)
    reason = user.can_create(db)
    if not reason:
        if not send_new_campaign(request.form, user, db):
            return page_message(message = "An error has occurred while submitting your application.")
        submit_dm(request.form, user, db)
        header, message = get_create_message()
        return page_message(header = header, message = message)
    else:
        return page_message(message = "You don't have permission to perform this action. " + reason)

@app.route("/user_profile/", methods=["POST"])
def post_user_profile():
    if 'username' in session:
        res, current_user = get_current_user()
        if not res:
            session['url'] = '/user_profile/'
            redirect('/login/')
        user, error = get_user(current_user.id, db, current_user)
        if error:
            return page_message(error)
        
        # get info from submission
        submission = request.form
        user.id = current_user.id
        user.first_name = submission['name_first']
        user.last_name = submission['name_last']
        if submission['unt_student'] == "Yes":
            user.unt_student = True
            user.unt_email = submission['unt_email']
        else:
            user.unt_student = False
            user.unt_email = ""

        if update_user(user.id, db, user): # if successfully posted
            return page('user_profile.html', {'user': user, 'message': 'Your user profile has been updated.'})
        else:
            return page_message(message = "Something went wrong while trying to update your user profile.")
    else:
        session['url'] = '/user_profile/'
        return redirect('/login/')

# CAMPAIGN MANAGEMENT

def require_login(return_url):
    """Returns (early_response, None) if the user has to log in first, otherwise (None, current_user)"""
    if 'token' not in session:
        session['url'] = return_url
        return redirect('/login/'), None
    res, current_user = get_current_user()
    if not res:
        return current_user, None
    if not current_user:
        session['url'] = return_url
        return redirect('/login/'), None
    return None, current_user

def require_officer(return_url):
    """Like require_login, but also requires an officer. The bot enforces this too, this just avoids a broken page."""
    early, current_user = require_login(return_url)
    if early:
        return early, None
    user, error = get_user(current_user.id, db, current_user)
    if not user:
        return page_message(error), None
    session['officer'] = bool(user.officer or user.developer)
    if not session['officer']:
        return page_message("This page is only available to officers."), None
    return None, current_user

def api_action(method, path, body, success_message):
    """Runs a bot API call from a form post and flashes the result. Returns True on success."""
    try:
        call(method, path, body)
        flash(success_message, 'success')
        return True
    except BotAPIError as ex:
        if ex.status == 401:
            flash("You don't have permission to do that, or your login has expired.", 'danger')
        else:
            flash(ex.message, 'danger')
    except requests.exceptions.RequestException as ex:
        submit_report(db, "api_action " + path, str(ex))
        flash("Could not reach the bot. Please inform an officer that the bot is down.", 'danger')
    return False

def campaign_value(campaign, field):
    return getattr(campaign, field, '') or ''

@app.template_filter('timestamp')
def format_timestamp(value):
    if not value:
        return ''
    return datetime.fromtimestamp(value, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')

@app.template_filter('from_json')
def from_json(value):
    try:
        return json.loads(value or '{}')
    except ValueError:
        return {}

def form_int(name):
    try:
        return int(request.form.get(name, ''))
    except ValueError:
        return None

@app.route("/user_dashboard/request/<int:campaign_id>", methods=["POST"])
def post_dashboard_request(campaign_id):
    early, current_user = require_login('/user_dashboard/')
    if early:
        return early
    action = request.form.get('action', '')
    if action not in DM_ACTIONS and action not in PLAYER_ACTIONS:
        flash("Unknown action.", 'danger')
        return redirect(url_for('page_user_dashboard'))
    new_player_count = form_int('new_player_count') if action == 'update' else None
    error = submit_action_request(campaign_id, action, request.form.get('elaboration', '').strip(),
                                  new_player_count, db, current_user)
    if error:
        flash(error, 'danger')
    else:
        flash("Your request to {0} has been sent to the officers. You'll get a message on Discord once it's "
              "been handled.".format(ACTION_LABELS[action].lower()), 'success')
    return redirect(url_for('page_user_dashboard'))

@app.route("/admin/")
def page_admin():
    early, _ = require_officer('/admin/')
    if early:
        return early
    campaigns, error = get_campaigns(db, None)
    if campaigns is None:
        return page_message(error)
    try:
        pending = call("GET", "/requests")
    except (BotAPIError, requests.exceptions.RequestException):
        pending = []
        flash("Could not load pending requests.", 'danger')
    try:
        history = call("GET", "/history?limit=25")
    except (BotAPIError, requests.exceptions.RequestException):
        history = []
    names = {campaign.id: campaign.name for campaign in campaigns}
    return page('admin.html', {'campaigns': campaigns, 'pending': pending, 'campaign_names': names,
                               'action_labels': ACTION_LABELS, 'history': history})

@app.route("/admin/campaign/<int:campaign_id>")
def page_admin_campaign(campaign_id):
    early, _ = require_officer('/admin/campaign/{0}'.format(campaign_id))
    if early:
        return early
    campaign, error = get_campaign(campaign_id, db)
    if campaign is None:
        return page_message(error)
    try:
        roster = call("GET", "/campaigns/{0}/roster".format(campaign_id))
        campaign_requests = call("GET", "/campaigns/{0}/requests".format(campaign_id))
        history = call("GET", "/campaigns/{0}/history".format(campaign_id))
    except (BotAPIError, requests.exceptions.RequestException) as ex:
        return page_message("Could not load this campaign's players: {0}".format(ex))
    return page('admin_campaign.html', {'campaign': campaign, 'roster': roster, 'requests': campaign_requests,
                                        'history': history, 'action_labels': ACTION_LABELS,
                                        'session_length': parse_session_length(campaign.session_length),
                                        'frequencies': FREQUENCIES, 'weekdays': WEEKDAYS, 'one_shot': ONE_SHOT})

EDITABLE_FIELDS = ["name", "system", "location", "playstyle", "meeting_frequency", "meeting_day",
                   "meeting_date", "meeting_time", "min_players", "max_players", "new_player_friendly",
                   "info_message"]

def session_length_from_form(campaign):
    """
    Builds session_length from the hours/minutes inputs. Returns (value, error); value is None when the inputs were
    left blank, which keeps whatever is stored (used for custom strings the form can't represent).
    """
    hours_raw = request.form.get('session_hours', '').strip()
    minutes_raw = request.form.get('session_minutes', '').strip()
    if not hours_raw and not minutes_raw:
        return None, None
    hours, minutes = form_int('session_hours') or 0, form_int('session_minutes') or 0
    if (hours_raw and form_int('session_hours') is None) or (minutes_raw and form_int('session_minutes') is None):
        return None, "Session length must be numbers."
    if not 0 <= hours <= 24 or not 0 <= minutes <= 59:
        return None, "Session length must be 0-24 hours and 0-59 minutes."
    location = request.form.get('location', campaign.location)
    if hours == 0 and minutes == 0 and not is_text_based(location):
        return None, "Session length is required unless the campaign is play-by-post."
    return format_session_length(hours, minutes), None

@app.route("/admin/campaign/<int:campaign_id>/edit", methods=["POST"])
def post_admin_campaign_edit(campaign_id):
    early, _ = require_officer('/admin/campaign/{0}'.format(campaign_id))
    if early:
        return early
    campaign, error = get_campaign(campaign_id, db)
    if campaign is None:
        return page_message(error)
    fields = {}
    for field in EDITABLE_FIELDS:
        if field not in request.form:
            continue
        value = request.form[field].strip()
        if field in ("min_players", "max_players"):
            value = form_int(field)
            if value is None or value < 1:
                flash("{0} must be a positive number.".format(field.replace('_', ' ').capitalize()), 'danger')
                return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))
        if value != (getattr(campaign, field, '') or ''):
            fields[field] = value

    session_length, error = session_length_from_form(campaign)
    if error:
        flash(error, 'danger')
        return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))
    if session_length is not None and session_length != (campaign.session_length or ''):
        fields['session_length'] = session_length

    # one-shots have a date and no day, recurring campaigns a day and no date (same as campaign creation). The page
    # hides whichever doesn't apply, clear it here too so a stale value can't be submitted; the bot also checks this.
    if 'meeting_frequency' in request.form and not is_text_based(request.form.get('location', campaign.location)):
        cleared = 'meeting_day' if request.form['meeting_frequency'] == ONE_SHOT else 'meeting_date'
        if campaign_value(campaign, cleared):
            fields[cleared] = ''
        else:
            fields.pop(cleared, None)

    if not fields:
        flash("Nothing changed.", 'info')
    else:
        api_action("PATCH", "/campaigns/{0}".format(campaign_id), {'fields': fields},
                   "Updated " + ", ".join(sorted(fields)).replace('_', ' ') + ".")
    return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))

@app.route("/admin/campaign/<int:campaign_id>/manage/<action>", methods=["POST"])
def post_admin_campaign_manage(campaign_id, action):
    early, _ = require_officer('/admin/campaign/{0}'.format(campaign_id))
    if early:
        return early
    if action not in DM_ACTIONS:
        flash("Unknown action.", 'danger')
        return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))
    body = {'reason': request.form.get('reason', '').strip() or None,
            'new_player_count': form_int('new_player_count') if action == 'update' else None}
    ok = api_action("POST", "/campaigns/{0}/manage/{1}".format(campaign_id, action), body,
                    "{0}: done.".format(ACTION_LABELS[action]))
    if ok and action == 'end':
        return redirect(url_for('page_admin'))
    return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))

@app.route("/admin/campaign/<int:campaign_id>/players/add", methods=["POST"])
def post_admin_player_add(campaign_id):
    early, _ = require_officer('/admin/campaign/{0}'.format(campaign_id))
    if early:
        return early
    user_id = form_int('user_id')
    if user_id is None:
        flash("Enter the player's Discord ID (a number).", 'danger')
    else:
        api_action("POST", "/campaigns/{0}/players/{1}".format(campaign_id, user_id),
                   {'force': request.form.get('force') == 'on'},
                   "Player added (or waitlisted if the campaign is full).")
    return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))

@app.route("/admin/campaign/<int:campaign_id>/players/<int:user_id>/remove", methods=["POST"])
def post_admin_player_remove(campaign_id, user_id):
    early, _ = require_officer('/admin/campaign/{0}'.format(campaign_id))
    if early:
        return early
    api_action("DELETE", "/campaigns/{0}/players/{1}".format(campaign_id, user_id), None, "Player removed.")
    return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))

@app.route("/admin/campaign/<int:campaign_id>/players/<int:user_id>/promote", methods=["POST"])
def post_admin_player_promote(campaign_id, user_id):
    early, _ = require_officer('/admin/campaign/{0}'.format(campaign_id))
    if early:
        return early
    api_action("POST", "/campaigns/{0}/players/{1}".format(campaign_id, user_id), {'force': True},
               "Player moved off the waitlist.")
    return redirect(url_for('page_admin_campaign', campaign_id=campaign_id))

@app.route("/admin/requests/<int:request_id>/<any(approve, deny):decision>", methods=["POST"])
def post_admin_request(request_id, decision):
    early, _ = require_officer('/admin/')
    if early:
        return early
    api_action("POST", "/requests/{0}/{1}".format(request_id, decision), None,
               "Request #{0} {1}.".format(request_id, "approved" if decision == "approve" else "denied"))
    # only redirect back to our own pages
    back = request.form.get('next', '')
    return redirect(back if back.startswith('/admin/') else url_for('page_admin'))

@app.route('/about/')
def page_about():
    return page('about.html')

@app.route('/officers/')
def page_officers():
    f = open('officers.txt')
    data = f.read()
    f.close()
    officers = parse_data(data)
    return page('officers.html', {'officers': officers})

# TESTING
#'''
if __name__ == '__main__':
    import os
    port = int(os.environ.get('PORT', 2020))
    app.run(debug=True, threaded=False, host='0.0.0.0', port=port)
#'''
