#!/bin/sh

MODE="${1:-tagesmensa}"
if [ "$MODE" != "abendmensa" ]; then
    MODE="tagesmensa"
fi

BASE_DIR="/mnt/us/extensions/mensaplan"
IMG_DIR="$BASE_DIR/images"
PID_FILE="/tmp/mensa_display.pid"
NTP_CONF="/tmp/mensa_ntp.conf"
REPO_URL="https://raw.githubusercontent.com/younesszhour/mensaplan/images"
WAKE_BUFFER=10
MAX_RTC_SLEEP=86400

mkdir -p "$IMG_DIR"
echo "$$" > "$PID_FILE"

# --- SIMULATOR-INITIALISIERUNG ---
sim_time=518400
last_sim_sync=-999999
sync_pending=0

get_sim_date() {
    t_week=$((sim_time % 604800))
    sim_day=$((t_week / 86400 + 1))
    t_day=$((t_week % 86400))
    sim_hour=$((t_day / 3600))
    t_hour=$((t_day % 3600))
    sim_min=$((t_hour / 60))
    sim_sec=$((t_hour % 60))
}

log_status() {
    echo "$(date +'%Y-%m-%d %H:%M:%S') [$MODE]: $1"
}

log_sim_status() {
    get_sim_date
    case $sim_day in
        1) dname="Montag" ;;
        2) dname="Dienstag" ;;
        3) dname="Mittwoch" ;;
        4) dname="Donnerstag" ;;
        5) dname="Freitag" ;;
        6) dname="Samstag" ;;
        7) dname="Sonntag" ;;
    esac
    pad_hour=$(printf "%02d" "$sim_hour")
    pad_min=$(printf "%02d" "$sim_min")
    log_status "[SIM $dname $pad_hour:$pad_min] $1"
}

light_off() {
    lipc-set-prop com.lab126.powerd flIntensity 0 >/dev/null 2>&1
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
    timeout 20 ntpd -q -g -c "$NTP_CONF"
    rm -f "$NTP_CONF"
}

download_images() {
    screen_dirty=1
    log_status "Starte Download-Prozess..."
    if ! wifi_ctrl on; then
        eips 10 14 "Kein WLAN!"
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
                rm -f "$tmp_file"
            fi
        else
            rm -f "$tmp_file"
        fi
    done

    wifi_ctrl off

    if [ "$success_count" -eq "$expected_count" ]; then
        eips 10 14 "Download erfolgreich."
        sleep 2
        return 0
    else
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
    day=$sim_day
    hour=$sim_hour

    if [ "$MODE" = "abendmensa" ]; then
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

calc_standard_sleep() {
    curr_sec=$((sim_hour * 3600 + sim_min * 60 + sim_sec))

    if [ "$MODE" = "abendmensa" ]; then
        if [ "$sim_day" -eq 7 ] && [ "$sim_hour" -lt 6 ]; then
            echo $((6 * 3600 - curr_sec + WAKE_BUFFER))
        elif [ "$sim_day" -eq 6 ]; then
            echo $((86400 - curr_sec + 6 * 3600 + WAKE_BUFFER))
        elif [ "$sim_day" -eq 5 ] && [ "$sim_hour" -ge 21 ]; then
            echo $((86400 - curr_sec + 86400 + 6 * 3600 + WAKE_BUFFER))
        elif [ "$sim_day" -eq 7 ]; then
            echo $((86400 - curr_sec + 4 * 86400 + 21 * 3600 + WAKE_BUFFER))
        elif [ "$sim_day" -eq 5 ]; then
            echo $((21 * 3600 - curr_sec + WAKE_BUFFER))
        else
            rem_days=$((4 - sim_day))
            echo $((86400 - curr_sec + rem_days * 86400 + 21 * 3600 + WAKE_BUFFER))
        fi
        return
    fi

    if [ "$sim_day" -eq 6 ] && [ "$sim_hour" -ge 15 ]; then
        rem_sat=$((86400 - curr_sec))
        echo $((rem_sat + 6 * 3600 + WAKE_BUFFER))
    elif [ "$sim_day" -eq 7 ] && [ "$sim_hour" -lt 6 ]; then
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
eips 10 10 "MENSA SIMULATOR V3.1"

screen_dirty=1
last_shown_img=""

log_status "Initialer Download bei Simulator-Start..."
download_images

while true; do
    get_sim_date
    log_sim_status "Schleifenstart"

    if [ "$sim_day" -eq 7 ] && [ "$sim_hour" -ge 6 ] && [ $((sim_time - last_sim_sync)) -gt 43200 ]; then
        sync_pending=1
    fi

    if [ "$sync_pending" -eq 1 ]; then
        log_sim_status "Simuliere Sonntags-Download..."
        if download_images; then
            sync_pending=0
            last_sim_sync=$sim_time
        fi
    fi

    current_img=$(get_current_target_image)
    if [ "$screen_dirty" -eq 1 ] || [ "$current_img" != "$last_shown_img" ]; then
        log_sim_status "Zeige Bild: $current_img"
        show_image "$current_img"
        last_shown_img="$current_img"
        screen_dirty=0
    else
        log_sim_status "Bild unveraendert ($current_img), kein Refresh"
    fi

    curr_sec=$((sim_hour * 3600 + sim_min * 60 + sim_sec))
    if [ "$sync_pending" -eq 1 ] && [ "$sim_day" -eq 7 ] && [ "$sim_hour" -ge 6 ] && [ "$sim_hour" -lt 15 ]; then
        sleep_seconds=3600
    elif [ "$MODE" = "tagesmensa" ] && [ "$sync_pending" -eq 0 ] && [ "$sim_day" -eq 7 ] && [ "$sim_hour" -ge 6 ]; then
        sleep_seconds=$((86400 - curr_sec + 15 * 3600 + WAKE_BUFFER))
    else
        sleep_seconds=$(calc_standard_sleep)
    fi

    if [ -n "$sleep_seconds" ] && [ "$sleep_seconds" -gt "$MAX_RTC_SLEEP" ]; then
        sleep_seconds=$MAX_RTC_SLEEP
    fi

    if [ -z "$sleep_seconds" ] || [ "$sleep_seconds" -lt 60 ]; then
        sleep_seconds=60
    fi

    real_sleep=8
    log_sim_status "Simulierter Schlaf: ${sleep_seconds}s (real: ${real_sleep}s via rtcwake)..."
    sleep 2

    time_before_sleep=$(date +%s)
    rtcwake -d /dev/rtc0 -m mem -s "$real_sleep"
    time_after_sleep=$(date +%s)
    elapsed=$((time_after_sleep - time_before_sleep))

    sim_time=$((sim_time + sleep_seconds))

    threshold=$((real_sleep - 2))
    if [ "$elapsed" -lt "$threshold" ]; then
        log_status "Manuelles Aufwachen erkannt. Beende Simulator."
        eips -c
        eips -c
        eips 10 10 "Simulator beendet."
        exit 0
    fi

    sleep 2
done
