-- Starts Household Budgeter (or just opens its page if it is already running).
-- If it can't start, shows what went wrong instead of silently doing nothing.
set appPath to POSIX path of (path to me)
set repoFolder to do shell script "dirname " & quoted form of appPath
try
	do shell script "cd " & quoted form of repoFolder & " && /bin/zsh app/launcher/start.sh"
on error errText
	display dialog "Household Budgeter couldn't start." & return & return & errText & return & return & "Details are in Documents/Household Budgeter/App Data/app.log." buttons {"OK"} default button "OK" with icon caution with title "Household Budgeter"
end try
