#!/bin/zsh
# Install (or with --uninstall, remove) brightness-sync as a per-user LaunchAgent.
# Extra arguments are passed to the script, e.g. ./install.sh --min 0.2
set -e
label=local.brightness-sync
script=$HOME/.local/bin/brightness-sync.py
plist=$HOME/Library/LaunchAgents/$label.plist

launchctl bootout gui/$(id -u)/$label 2>/dev/null || true
if [[ $1 == --uninstall ]]; then
  rm -f $script $plist
  echo "Removed."
  exit
fi

mkdir -p ${script:h} ${plist:h}
cp ${0:A:h}/brightness-sync.py $script
chmod +x $script
args=""
for a in "$@"; do args+="    <string>$a</string>"$'\n'; done
cat > $plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string><string>-I</string><string>$script</string>
$args  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/brightness-sync.log</string>
</dict></plist>
PLIST
launchctl bootstrap gui/$(id -u) $plist
echo "Installed and running."
