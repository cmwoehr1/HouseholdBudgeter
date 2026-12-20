#!/bin/zsh
# Starts Household Budgeter from the repo folder (the current directory) and waits until it answers.
# Tries each Python 3.9+ it can find, so a Homebrew upgrade or removal doesn't stop the app.
# Exit 0 = running (the browser opens); otherwise writes what went wrong to stderr for the launcher's message.
DATA="${BUDGET_HOME:-$HOME/Documents/Household Budgeter}/App Data"
LOG="$DATA/app.log"
PORT="${BUDGET_PORT:-8766}"
mkdir -p "$DATA"

if curl -s -m 2 "http://127.0.0.1:$PORT/api/ping" | grep -q household-budgeter; then
  open "http://127.0.0.1:$PORT/"
  exit 0
fi

for py in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  [[ -x "$py" ]] || continue
  "$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null || continue
  print "Starting with $py at $(date)" > "$LOG"
  ("$py" app/main.py >> "$LOG" 2>&1 &)
  for i in {1..20}; do
    sleep 0.5
    curl -s -m 1 "http://127.0.0.1:$PORT/api/ping" | grep -q household-budgeter && exit 0
  done
  print -u2 "The app didn't start with $py:"
  tail -n 6 "$LOG" >&2
  exit 1
done
print -u2 "No Python 3 was found on this Mac."
exit 1
