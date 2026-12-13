#!/bin/sh

MODE="${1:-tagesmensa}"
if [ "$MODE" != "abendmensa" ]; then
    MODE="tagesmensa"
fi

BASE_DIR="/mnt/us/extensions/mensaplan"
IMG_DIR="$BASE_DIR/images"
LOG_FILE="$BASE_DIR/log.txt"
PID_FILE="/tmp/mensa_display.pid"
NTP_CONF="/tmp/mensa_ntp.conf"
REPO_URL="https://raw.githubusercontent.com/younesszhour/mensaplan/images"
WAKE_BUFFER=10
MAX_RTC_SLEEP=86400

mkdir -p "$IMG_DIR"
echo "$$" > "$PID_FILE"

# --- HELFER-FUNKTIONEN ---

light_off() {
    lipc-set-prop com.lab126.powerd flIntensity 0 >/dev/null 2>&1
}

get_battery_info() {
    batt=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)
    if [ -n "$batt" ]; then
        echo "${batt}%"
    else
        echo "n/a"
    fi
}

log_status() {
    echo "$(date +'%Y-%m-%d %H:%M:%S') [$MODE]: $1"
}

trim_log() {
    if [ -f "$LOG_FILE" ]; then
        lsize=$(wc -c < "$LOG_FILE" 2>/dev/null)
        if [ "${lsize:-0}" -gt 204800 ]; then
            tail -n 600 "$LOG_FILE" > "${LOG_FILE}.tmp" 2>/dev/null && mv -f "${LOG_FILE}.tmp" "$LOG_FILE"
        fi
    fi
}

wifi_ctrl() {
    if [ "$1" = "on" ]; then
        eips 10 10 "WLAN wird aktiviert..."
        lipc-set-prop com.lab126.cmd wirelessEnable 1 >/dev/null 2>&1
        cnt=0
        while [ "$cnt" -lt 60 ]; do
            if ping -c 1 8.8.8.8 >/dev/null 2>&1 || ping -c 1 1.1.1.1 >/dev/null 2>&1; then
                return 0
            fi
            sleep 1
            cnt=$((cnt + 1))
        done
        log_status "WLAN-Verbindung nach 60s fehlgeschlagen."
        lipc-set-prop com.lab126.cmd wirelessEnable 0 >/dev/null 2>&1
        return 1
    else
        lipc-set-prop com.lab126.cmd wirelessEnable 0 >/dev/null 2>&1
        return 0
    fi
}

sync_clock() {
    killall ntpd >/dev/null 2>&1
    cat > "$NTP_CONF" << 'EOF'
server 0.de.pool.ntp.org iburst
server 1.de.pool.ntp.org iburst
server pool.ntp.org iburst
driftfile /tmp/mensa_ntp.drift
EOF
    log_status "Zeitabgleich via NTP..."
    if timeout 20 ntpd -q -g -c "$NTP_CONF"; then
        log_status "Zeitabgleich erfolgreich."
    else
        log_status "Warnung: NTP-Zeitabgleich fehlgeschlagen oder Timeout."
    fi
    rm -f "$NTP_CONF"
}

# Atomarer Download der fuer den aktiven Modus benoetigten PNGs (0 = Erfolg, 1 = Fehler)
download_images() {
    screen_dirty=1
    log_status "Starte Download-Prozess (Akku: $(get_battery_info))..."
    if ! wifi_ctrl on; then
        eips 10 14 "Kein WLAN verfuegbar!"
        sleep 2
        return 1
    fi

    sync_clock

    eips 10 12 "Lade aktuelle Plaene..."
    ts=$(date +%s)
    success_count=0

    if [ "$MODE" = "abendmensa" ]; then
        img_list="abendmensa.png wochenende.png"
        expected_count=2
    else
        img_list="montag.png dienstag.png mittwoch.png donnerstag.png freitag.png samstag.png wochenende.png"
        expected_count=7
    fi

    for img in $img_list; do
        tmp_file="$IMG_DIR/${img}.tmp"
        rm -f "$tmp_file"
        wget --user-agent="Mozilla/5.0" --timeout=30 --tries=3 --no-check-certificate -O "$tmp_file" "${REPO_URL}/${img}?t=${ts}"
        if [ $? -eq 0 ] && [ -s "$tmp_file" ]; then
            fsize=$(wc -c < "$tmp_file" 2>/dev/null)
            if [ "${fsize:-0}" -gt 1024 ]; then
                mv -f "$tmp_file" "$IMG_DIR/$img"
                success_count=$((success_count + 1))
            else
                log_status "Verwerfe beschaedigte Datei $img (${fsize} Bytes)"
                rm -f "$tmp_file"
            fi
        else
            log_status "Fehler beim Download von $img"
            rm -f "$tmp_file"
        fi
    done

    wifi_ctrl off

    if [ "$success_count" -eq "$expected_count" ]; then
        log_status "Alle $expected_count Bilder erfolgreich aktualisiert."
        eips 10 14 "Download erfolgreich."
        sleep 2
        return 0
    else
        log_status "Download unvollstaendig ($success_count/$expected_count erfolgreich)."
        eips 10 14 "Fehler beim Download!"
        sleep 2
        return 1
    fi
}

show_image() {
    if [ -f "$IMG_DIR/$1" ]; then
        eips -f -g "$IMG_DIR/$1"
    else
        eips -c
        eips 10 10 "Bild nicht gefunden:"
        eips 10 12 "$1"
    fi
    light_off
}

get_current_target_image() {
    day=$(date +%u)
    hour=$(date +%H)
    hour=${hour#0}

    if [ "$MODE" = "abendmensa" ]; then
        # Abendmensa (Moritz): Sonntag ab 06:00 bis Freitag 20:59 -> abendmensa.png, sonst wochenende.png
        if [ "$day" -eq 7 ]; then
            if [ "$hour" -ge 6 ]; then echo "abendmensa.png"; else echo "wochenende.png"; fi
        elif [ "$day" -eq 6 ]; then
            echo "wochenende.png"
        elif [ "$day" -eq 5 ] && [ "$hour" -ge 21 ]; then
            echo "wochenende.png"
        else
            echo "abendmensa.png"
        fi
        return
    fi

    # Tagesmensa (Zentralmensa)
    if [ "$day" -eq 7 ]; then
        if [ "$hour" -ge 6 ]; then echo "montag.png"; else echo "wochenende.png"; fi
    elif [ "$day" -eq 6 ]; then
        if [ "$hour" -ge 15 ]; then echo "wochenende.png"; else echo "samstag.png"; fi
    else
        if [ "$hour" -ge 15 ]; then
            next_day=$((day + 1))
            case $next_day in
                2) echo "dienstag.png" ;;
                3) echo "mittwoch.png" ;;
                4) echo "donnerstag.png" ;;
                5) echo "freitag.png" ;;
                6) echo "samstag.png" ;;
            esac
        else
            case $day in
                1) echo "montag.png" ;;
                2) echo "dienstag.png" ;;
                3) echo "mittwoch.png" ;;
                4) echo "donnerstag.png" ;;
                5) echo "freitag.png" ;;
            esac
        fi
    fi
}

# Berechnet Sekunden bis zum naechsten Anzeige-/Download-Wechsel (+ WAKE_BUFFER)
calc_standard_sleep() {
    day=$(date +%u)
    hour=$(date +%H)
    min=$(date +%M)
    sec=$(date +%S)

    hour=${hour#0}
    min=${min#0}
    sec=${sec#0}

    curr_sec=$((hour * 3600 + min * 60 + sec))

    if [ "$MODE" = "abendmensa" ]; then
        if [ "$day" -eq 7 ] && [ "$hour" -lt 6 ]; then
            echo $((6 * 3600 - curr_sec + WAKE_BUFFER))
        elif [ "$day" -eq 6 ]; then
            echo $((86400 - curr_sec + 6 * 3600 + WAKE_BUFFER))
        elif [ "$day" -eq 5 ] && [ "$hour" -ge 21 ]; then
            echo $((86400 - curr_sec + 86400 + 6 * 3600 + WAKE_BUFFER))
        elif [ "$day" -eq 7 ]; then
            # Sonntag >= 06:00 -> bis Freitag 21:00 Uhr
            echo $((86400 - curr_sec + 4 * 86400 + 21 * 3600 + WAKE_BUFFER))
        elif [ "$day" -eq 5 ]; then
            # Freitag < 21:00 -> bis Freitag 21:00 Uhr
            echo $((21 * 3600 - curr_sec + WAKE_BUFFER))
        else
            # Montag (1) bis Donnerstag (4) -> bis Freitag 21:00 Uhr
            rem_days=$((4 - day))
            echo $((86400 - curr_sec + rem_days * 86400 + 21 * 3600 + WAKE_BUFFER))
        fi
        return
    fi

    # Tagesmensa
    if [ "$day" -eq 6 ] && [ "$hour" -ge 15 ]; then
        rem_sat=$((86400 - curr_sec))
        echo $((rem_sat + 6 * 3600 + WAKE_BUFFER))
    elif [ "$day" -eq 7 ] && [ "$hour" -lt 6 ]; then
        echo $((6 * 3600 - curr_sec + WAKE_BUFFER))
    else
        target=$((15 * 3600))
        if [ "$curr_sec" -lt "$target" ]; then
            echo $((target - curr_sec + WAKE_BUFFER))
        else
            echo $((86400 - curr_sec + target + WAKE_BUFFER))
        fi
    fi
}

# --- HAUPTPROGRAMM ---

cleanup() {
    log_status "Bereinigung: Reaktiviere Kindle-GUI..."
    rm -f "$NTP_CONF"
    lipc-set-prop com.lab126.powerd preventScreenSaver 0 >/dev/null 2>&1
    lipc-set-prop com.lab126.pmond start cvm >/dev/null 2>&1
    lipc-set-prop com.lab126.pmond start blanket >/dev/null 2>&1
    rm -f "$PID_FILE"
}
trap cleanup EXIT INT TERM

lipc-set-prop com.lab126.powerd preventScreenSaver 1 >/dev/null 2>&1
lipc-set-prop com.lab126.pmond stop cvm >/dev/null 2>&1
lipc-set-prop com.lab126.pmond stop blanket >/dev/null 2>&1

light_off
wifi_ctrl off
eips -c
if [ "$MODE" = "abendmensa" ]; then
    eips 10 10 "MENSA DISPLAY V3.1 (MORITZ)"
else
    eips 10 10 "MENSA DISPLAY V3.1 (TAG)"
fi

screen_dirty=1
last_shown_img=""
had_overlay=0

log_status "Initialer Download bei App-Start..."
eips 10 12 "Lade aktuelle Plaene..."
last_attempt_epoch=$(date +%s)
if download_images; then
    sync_pending=0
    last_sync_epoch=$(date +%s)
else
    sync_pending=1
    last_sync_epoch=0
fi

while true; do
    trim_log

    now=$(date +%s)
    day=$(date +%u)
    hour=$(date +%H)
    hour=${hour#0}

    log_status "Zyklus-Start (Tag: $day, Stunde: $hour, Akku: $(get_battery_info), Sync-Offen: $sync_pending)"

    # Sonntags ab 06:00 Uhr woechentlichen Download vormerken (falls nicht schon in den letzten 12h geladen)
    if [ "$day" -eq 7 ] && [ "$hour" -ge 6 ]; then
        since_last=$((now - last_sync_epoch))
        if [ "$since_last" -gt 43200 ]; then
            sync_pending=1
        fi
    fi

    # Offenen Download ausfuehren (mindestens 5 Min. Abstand zum letzten Versuch)
    if [ "$sync_pending" -eq 1 ] && [ $((now - last_attempt_epoch)) -ge 300 ]; then
        last_attempt_epoch=$(date +%s)
        if download_images; then
            sync_pending=0
            last_sync_epoch=$(date +%s)
        fi
    fi

    current_img=$(get_current_target_image)
    if [ "$screen_dirty" -eq 1 ] || [ "$had_overlay" -eq 1 ] || [ "$current_img" != "$last_shown_img" ]; then
        show_image "$current_img"
        last_shown_img="$current_img"
        screen_dirty=0
        had_overlay=0
    else
        log_status "Anzeige unveraendert ($current_img), ueberspringe E-Ink-Refresh."
        light_off
    fi

    # Schlafdauer bestimmen
    day=$(date +%u)
    hour=$(date +%H)
    min=$(date +%M)
    sec=$(date +%S)
    hour=${hour#0}
    min=${min#0}
    sec=${sec#0}
    curr_sec=$((hour * 3600 + min * 60 + sec))

    if [ "$sync_pending" -eq 1 ] && [ "$day" -eq 7 ] && [ "$hour" -ge 6 ] && [ "$hour" -lt 15 ]; then
        log_status "Wochen-Download noch offen. Retry in 1h."
        eips 2 0 "Offline - Retry in 1h"
        light_off
        had_overlay=1
        sleep_seconds=3600
    elif [ "$MODE" = "tagesmensa" ] && [ "$sync_pending" -eq 0 ] && [ "$day" -eq 7 ] && [ "$hour" -ge 6 ]; then
        # Tagesmensa: Sonntags nach Sync Ziel Montag 15:00 Uhr
        sleep_seconds=$((86400 - curr_sec + 15 * 3600 + WAKE_BUFFER))
    else
        sleep_seconds=$(calc_standard_sleep)
    fi

    # RTC-Sicherheitsobergrenze: maximal 24h am Stueck schlafen (Zwischen-Wakeup ohne E-Ink-Flash/WLAN)
    if [ -n "$sleep_seconds" ] && [ "$sleep_seconds" -gt "$MAX_RTC_SLEEP" ]; then
        log_status "Begrenze RTC-Schlaf von ${sleep_seconds}s auf ${MAX_RTC_SLEEP}s (24h-Intervall)."
        sleep_seconds=$MAX_RTC_SLEEP
    fi

    if [ -z "$sleep_seconds" ] || [ "$sleep_seconds" -lt 60 ]; then
        log_status "Warnung: Berechnete Schlafzeit zu kurz ($sleep_seconds), setze 60s."
        sleep_seconds=60
    fi

    log_status "Gehe in Tiefschlaf fuer $sleep_seconds Sek. (Bild: $current_img)..."
    sleep 3
    time_before_sleep=$(date +%s)
    rtcwake -d /dev/rtc0 -m mem -s "$sleep_seconds"
    time_after_sleep=$(date +%s)

    elapsed=$((time_after_sleep - time_before_sleep))
    log_status "Aufgewacht. Erwartet: $sleep_seconds Sek., Tatsaechlich: $elapsed Sek."

    if [ "$sleep_seconds" -gt 120 ]; then
        threshold=$((sleep_seconds - 120))
    else
        threshold=$((sleep_seconds - 5))
    fi

    if [ "$elapsed" -lt "$threshold" ]; then
        log_status "Vorzeitiges Aufwachen (Power-Button oder USB) erkannt. Beende Anzeige."
        eips -c
        eips -c
        eips 10 10 "Anzeige beendet."
        exit 0
    fi

    log_status "Regulaerer Timer-Wakeup."
    sleep 2
done
