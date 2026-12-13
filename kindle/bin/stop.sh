#!/bin/sh

PID_FILE="/tmp/mensa_display.pid"

if [ -f "$PID_FILE" ]; then
    old_pid=$(cat "$PID_FILE" 2>/dev/null)
    if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
        kill "$old_pid" >/dev/null 2>&1
    fi
fi

killall mensa.sh mensa_sim.sh wget ntpd rtcwake >/dev/null 2>&1

i=0
while [ $i -lt 5 ]; do
    if [ ! -f "$PID_FILE" ]; then
        break
    fi
    if [ -n "$old_pid" ] && ! kill -0 "$old_pid" 2>/dev/null; then
        rm -f "$PID_FILE"
        break
    fi
    sleep 1
    i=$((i + 1))
done

# Falls kein Prozess lief, GUI sicherheitshalber reaktivieren
lipc-set-prop com.lab126.powerd preventScreenSaver 0 >/dev/null 2>&1
lipc-set-prop com.lab126.pmond start cvm >/dev/null 2>&1
lipc-set-prop com.lab126.pmond start blanket >/dev/null 2>&1
