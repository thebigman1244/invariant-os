#!/bin/sh
set -eu
# Only /run holds autologin settings; installed boots have an ordinary login.
exec /usr/bin/python3 /usr/lib/invariant/live_session.py
