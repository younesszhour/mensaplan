#!/bin/sh
LOGFILE="/mnt/us/extensions/mensaplan/log.txt"
eips -c
eips 0 0 "SYSTEM-LOG (letzte 20 Zeilen):"
if [ -f "$LOGFILE" ]; then
    tail -n 20 "$LOGFILE" | awk '{ print substr($0, 1, 48) }' > /tmp/mensa_log_snippet
    line=2
    while IFS= read -r l; do
        eips 0 $line "$l"
        line=$((line + 1))
    done < /tmp/mensa_log_snippet
    rm -f /tmp/mensa_log_snippet
else
    eips 0 2 "Kein Log gefunden."
fi
