#!/bin/zsh
# Install (or with --uninstall, remove) brightness-sync as a per-user LaunchAgent, plus a
# "Toggle External Display" app. Extra arguments are passed to the script, e.g. ./install.sh --min 0.2
set -e
label=local.brightness-sync
script=$HOME/.local/bin/brightness-sync.py
plist=$HOME/Library/LaunchAgents/$label.plist
app="$HOME/Applications/Toggle External Display.app"

launchctl bootout gui/$(id -u)/$label 2>/dev/null || true
if [[ $1 == --uninstall ]]; then
  rm -rf $script $plist $app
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

# A minimal app bundle so the toggle appears in Spotlight, the Apps list and the Dock.
# LSUIElement stops it bouncing in the Dock while it runs.
rm -rf $app
mkdir -p $app/Contents/MacOS $app/Contents/Resources
cp /System/Library/CoreServices/CoreTypes.bundle/Contents/Resources/com.apple.cinema-display.icns \
  $app/Contents/Resources/AppIcon.icns
# Inside an app bundle the /usr/bin/python3 stub can't spawn Python.app, so run that directly.
python=$(/usr/bin/python3 -c 'import sys; print(sys.prefix)')/Resources/Python.app/Contents/MacOS/Python
cat > $app/Contents/MacOS/toggle <<SH
#!/bin/sh
python="$python"
[ -x "\$python" ] || python=/usr/bin/python3  # moved by a Command Line Tools update: re-run install.sh
exec "\$python" -I "$script" --toggle 2>>"$HOME/Library/Logs/brightness-sync.log"
SH
chmod +x $app/Contents/MacOS/toggle
cat > $app/Contents/Info.plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>toggle</string>
  <key>CFBundleIdentifier</key><string>$label.toggle</string>
  <key>CFBundleName</key><string>Toggle External Display</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f $app
echo "Installed and running."
