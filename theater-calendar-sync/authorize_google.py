"""
One-time helper: lets the weekly GitHub Action edit your Google Calendar as you.

Run it on your own computer (it opens a browser to sign in to Google):

    pip install google-auth-oauthlib
    python authorize_google.py client_secret.json

client_secret.json is the file you download for the OAuth client (see "Theater calendar sync" in README.md).
It prints the values for the repository secrets GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN.
Treat them like a password and don't share them.
"""

import sys

from google_auth_oauthlib.flow import InstalledAppFlow

if len(sys.argv) != 2:
    sys.exit(__doc__)

flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], scopes=["https://www.googleapis.com/auth/calendar"])
credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")

print("\nAdd these as repository secrets (Settings -> Secrets and variables -> Actions):\n")
print(f"GOOGLE_CLIENT_ID      {credentials.client_id}")
print(f"GOOGLE_CLIENT_SECRET  {credentials.client_secret}")
print(f"GOOGLE_REFRESH_TOKEN  {credentials.refresh_token}")
print("GOOGLE_CALENDAR_ID    your Gmail address, e.g. name@gmail.com")
