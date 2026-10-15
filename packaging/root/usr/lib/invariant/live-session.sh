#!/bin/sh
set -eu
# Only /run holds autologin settings; installed boots have an ordinary login.
install -d -m 0755 /run/invariant
cat > /run/invariant/sddm-live.conf <<'EOF'
[Autologin]
User=live
Session=plasmax11.desktop
Relogin=false
EOF
