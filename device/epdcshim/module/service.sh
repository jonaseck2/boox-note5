#!/system/bin/sh
# Boox e-ink glue, run by Magisk at late_start. See docs/runbooks/eink-interface.md.
BR=/sys/class/backlight/onyx_bl_br/brightness     # front light, 0..28

# 1) Force GPU composition. The EPDC reads only one plane, and a narrow plane panics the kernel.
#    SF resets the flag on restart and during display init, so re-apply it every 10 s (idempotent).
( while true; do service call SurfaceFlinger 1008 i32 1 >/dev/null 2>&1; sleep 10; done ) &

until [ "$(getprop sys.boot_completed)" = 1 ]; do sleep 2; done

# Boot guard: this boot is healthy after 60 s of uptime past boot_completed (see post-fs-data.sh).
( sleep 60; echo 0 > /data/adb/boox_boot_count ) &

# 2) Animations off: animation frames leave ghost traces under partial waveforms.
settings put global window_animation_scale 0
settings put global transition_animation_scale 0
settings put global animator_duration_scale 0
# Remove LineageOS apps and phone/SIM apps for user 0, once per package (owner request 2026-12-06: an
# AOSP / Pixel-like set, and the Note5 has no modem or camera).
# `pm uninstall -k --user 0` keeps the APK in /system: `pm install-existing <package>` brings one back,
# and this script never removes it again (it records each package in $DONE).
# Kept on purpose: com.android.phone, the telephony/contacts/calendar providers, MmsService and
# CarrierConfig (the framework binds them even without a modem), Contacts (Google contact sync UI),
# LineageParts/LineageSettingsProvider (Settings pages depend on them), TrebleApp (GSI hardware settings).
DONE=/data/adb/boox_debloat.done
PKGS="
org.lineageos.jelly
org.lineageos.twelve
org.lineageos.recorder
org.lineageos.etar
org.lineageos.glimpse
org.lineageos.aperture
com.google.android.apps.googlecamera.fishfood
org.lineageos.camelot
org.lineageos.audiofx
org.lineageos.profiles
com.android.gallery3d
com.stevesoltys.seedvault
org.calyxos.backup.contacts
com.android.dialer
com.android.messaging
com.android.stk
com.android.simappdialog
com.android.cellbroadcastreceiver
com.android.emergency
com.android.carrierdefaultapp
com.android.calllogbackup
com.android.smspush
org.lineageos.mediatek.incallservice
"
# AOSP app -> Google replacement: the AOSP one goes only once its replacement is installed (Play Store).
REPLACE="
com.android.contacts:com.google.android.contacts
com.android.deskclock:com.google.android.deskclock
com.android.calculator2:com.google.android.calculator
"
debloat() {
  touch $DONE
  for r in $REPLACE; do pm path "${r#*:}" >/dev/null 2>&1 && PKGS="$PKGS ${r%%:*}"; done
  # DocumentsUI stays (it is the system file picker); only its launcher icon goes once Files by Google is in
  pm path com.google.android.apps.nbu.files >/dev/null 2>&1 &&
    pm disable --user 0 com.android.documentsui/.LauncherActivity >/dev/null 2>&1   # disable-user resets a component to default
  for p in $PKGS; do
    grep -qx "$p" $DONE && continue
    if pm path "$p" >/dev/null 2>&1; then
      r=$(pm uninstall -k --user 0 "$p" 2>&1)
      echo "$(date '+%F %T') debloat $p: $r" >> /data/adb/boox_events.log
    fi
    echo "$p" >> $DONE
  done
}
debloat &

# Wi-Fi adb on port 5555, so the tablet can be used and monitored without a cable (booxctl watch).
# This build ships ro.adb.secure=0 (no key check): on Wi-Fi that is a root shell for anyone on the
# network. So Wi-Fi adb starts only with key auth on, and key auth goes on only when
# /data/misc/adb/adb_keys holds a key (else USB adb would lock out too). Authorized hosts: the keys in
# that file (USB "Allow" dialog, or append ~/.android/adbkey.pub). persist.boox.adb.tcp=0 turns Wi-Fi
# adb off. Restarting adbd drops USB adb briefly.
# Retried every 10 s for 10 min: on 2026-12-05 (boot after an empty battery) one check right after
# boot_completed skipped the block, and Wi-Fi adb stayed off until the next reboot.
wifi_adb() {
  [ "$(getprop persist.boox.adb.tcp)" != 0 ] && [ -s /data/misc/adb/adb_keys ] || return 1
  [ "$(getprop ro.adb.secure)" = 1 ] && [ "$(getprop service.adb.tcp.port)" = 5555 ] && return 0
  /data/adb/magisk/magisk resetprop ro.adb.secure 1
  setprop service.adb.tcp.port 5555; stop adbd; start adbd
  echo "$(date "+%F %T") wifi adb on (try $1)" >> /data/adb/boox_events.log
}
( i=1; until wifi_adb $i || [ $i -ge 60 ]; do i=$((i + 1)); sleep 10; done ) &

# 3) Front light follows Android's display brightness. Android drives panel0-backlight (0..255,
#    through the composer), which has no light behind it on this panel. Mirror it to onyx_bl_br:
#    slider, screen off (0), dim, doze and adaptive brightness all arrive there. `read` is a shell
#    builtin, so the 0.25 s poll forks nothing. Measured: on 100, asleep 0, slider 30 -> 30.
#    Warmth: onyx_bl_ct 0 = cold .. 24 = warm (camera: R/B 1.037 -> 1.174), from
#    persist.boox.light.warmth (E-ink settings slider, Quick Settings tile). While Night Light is on,
#    its temperature (2596..4082 K, lower = warmer, mapped onto 24..0) raises it, never lowers it.
PANEL=/sys/class/backlight/panel0-backlight/brightness
CT=/sys/class/backlight/onyx_bl_ct/brightness
max=$(cat /sys/class/backlight/onyx_bl_br/max_brightness 2>/dev/null || echo 28)
pmax=$(cat /sys/class/backlight/panel0-backlight/max_brightness 2>/dev/null || echo 255)
ctmax=$(cat /sys/class/backlight/onyx_bl_ct/max_brightness 2>/dev/null || echo 24)
last=; lastct=; n=0
# 4) Deep sleep, touch and pen. See docs/runbooks/device-facts.md "Deep sleep" and "Touchscreen lost".
#    The kernel can only deep-sleep with the pen driver unbound: wacom_ts raises wacom_irq_wakelock
#    on its own way into suspend (0 pen IRQs), which aborted every attempt (success 0 in 2 days,
#    battery 1.0-1.2 %/h screen off). Unbound: suspend succeeds (2026-11-28: 12 of 12 after Wi-Fi
#    wakes). The touch driver's PM notifier powers its controller off on suspend and may never power
#    it on again, so touch is unbound too. Screen off -> unbind both; screen on -> bind both (touch
#    probe ~1.3 s, in the background so the light reacts at once). Waking by pen is lost, the power
#    key and the cover still wake. persist.boox.deepsleep=0 keeps both bound and holds a wakelock
#    instead (the 2026-11-22 behaviour).
#    Safety net: while the screen is on, check the touch driver every 2 s; after 2 bad reads unbind
#    and bind it, at most once per 20 s. Logged to /data/adb/boox_touch.log and logcat boox-touch.
TP=/sys/bus/i2c/devices/2-0024
TPD=/sys/bus/i2c/drivers/cyttsp5_i2c_adapter
WPD=/sys/bus/i2c/drivers/wacom_ts
DEEP=1; [ "$(getprop persist.boox.deepsleep)" = 0 ] && { DEEP=0; echo boox_nosuspend > /sys/power/wake_lock; }
inputs() {   # bind|unbind both input drivers; the touch reader (section 4b) then reopens the new node
  echo 2-0024 > $TPD/$1 2>/dev/null; echo 0-0009 > $WPD/$1 2>/dev/null
  pkill -f "getevent -c 1" 2>/dev/null
}
bad=0; t=0; tfix=-100
touch_recover() {
  { echo "== $(date) touch dead (drv_irq: $1, sleep_status: $2): rebinding driver"
    for f in /sys/power/suspend_stats/*; do echo "${f##*/}: $(cat $f)"; done
    dmesg | grep -E "ONYX_TP|PM: (suspend|late)" | tail -20
    echo 2-0024 > $TPD/unbind; sleep 1; echo 2-0024 > $TPD/bind; sleep 3
    echo "after: $(head -n1 $TP/drv_irq) / $(cat $TP/sleep_status)"; } >> /data/adb/boox_touch.log 2>&1
  r="$(head -n1 $TP/drv_irq) / $(cat $TP/sleep_status)"
  log -t boox-touch "touch dead ($1 / $2), driver rebound: $r"; ev "touch dead ($1 / $2), rebound: $r"
}
# Dead touch with a healthy-looking driver (2026-12-06, after a night of deep sleep): every tap raised
# controller interrupts (~25/s), drv_irq and sleep_status read ENABLED / on, and no input event came
# out. A rebind, a controller reset (hw_reset) and a TTDL restart changed nothing; a reboot fixed it.
# Detector: a reader stamps $TEV at each touch event. A 2-s check with >= 10 touch IRQs is "busy" (the
# idle controller interrupts 1-2 times per second, a finger ~25). 5 busy checks since the last event and
# no event for 15 s = dead. Then dump the state to /data/adb/boox_touch/<stamp>/ (for the cause),
# rebind both drivers, and reboot if it is dead again within 10 min (persist.boox.touch.autoreboot=0
# turns the reboot off).
TEV=/dev/.boox_tev
( while true; do
    node=$(awk '/Name="cyttsp5_mt"/{f=1} f&&/Handlers=/{if (match($0,/event[0-9]+/)) print substr($0,RSTART,RLENGTH); exit}' /proc/bus/input/devices)
    # timeout: getevent keeps waiting on a removed node, so look the node up again at least every 30 s
    if [ -n "$node" ] && timeout 30 getevent -c 1 /dev/input/$node >/dev/null 2>&1; then date +%s > $TEV; sleep 1; else sleep 2; fi
  done ) &
tirq() { awk '/ 2-0024$/{s=0; for (i=2; i<=9; i++) s+=$i; print s}' /proc/interrupts; }
ev_t=$(date +%s); last_irq=$(tirq); busy=0; tdead_at=0   # baseline now, not at boot
tdead() {   # tdead IRQ_COUNT NOW (every 2 s) -> true when touched for 5 checks with no event for 15 s
  read tev < $TEV 2>/dev/null; case "$tev" in ''|*[!0-9]*) tev=0 ;; esac
  if [ "$tev" -gt "$ev_t" ]; then ev_t=$tev; busy=0; fi
  [ $(( $1 - last_irq )) -ge 10 ] && busy=$((busy + 1)); last_irq=$1
  [ $busy -ge 5 ] && [ $(( $2 - ev_t )) -ge 15 ]
}
touch_dump() {
  d=/data/adb/boox_touch/$(date +%Y%m%d-%H%M%S); mkdir -p $d
  dmesg > $d/dmesg.txt 2>&1; cat /proc/interrupts > $d/interrupts.txt; cat /proc/bus/input/devices > $d/input.txt
  { head -n1 $TP/drv_irq; cat $TP/sleep_status $TP/hw_irq_stat
    for f in /sys/onyx_misc/cytp_lo_filter /sys/onyx_misc/wacom_pm /sys/power/suspend_stats/*; do echo "$f: $(cat $f)"; done
    for p in /proc/[0-9]*; do ls -l $p/fd 2>/dev/null | grep -q input/event && echo "open: $p $(tr '\0' ' ' < $p/cmdline)"; done
  } > $d/state.txt 2>&1
  dumpsys input > $d/dumpsys_input.txt 2>&1
  while [ $(ls /data/adb/boox_touch | wc -l) -gt 10 ]; do rm -rf /data/adb/boox_touch/$(ls /data/adb/boox_touch | head -n1); done
  echo $d
}

# 5) Event log on the tablet, so periods away from the Mac's Wi-Fi are not lost:
#    /data/adb/boox_events.log (boot reason, screen on/off with battery, composer restarts, touch
#    recoveries, hourly battery + suspend counts; rotated at 256 KB). Full logcat (main, system,
#    crash, kernel) persists to /data/misc/logd through logd's logpersist. booxctl watch pulls both.
EV=/data/adb/boox_events.log
ev() {
  read bat < /sys/class/power_supply/battery/capacity 2>/dev/null
  echo "$(date '+%F %T') bat=$bat% $*" >> $EV
  log -t boox-event "bat=$bat% $*"
}
[ -f $EV ] && [ $(stat -c %s $EV) -gt 262144 ] && mv -f $EV $EV.1
setprop persist.logd.logpersistd.buffer main,system,crash,kernel
setprop persist.logd.logpersistd.size 40
setprop persist.logd.logpersistd logcatd
ev "boot reason=$(getprop sys.boot.reason) uptime=$(cut -d' ' -f1 /proc/uptime)s deepsleep=$DEEP"
cpid=$(pidof vendor.qti.hardware.display.composer-service)
while true; do
  read p < "$PANEL" 2>/dev/null || p=0
  case "$p" in ''|*[!0-9]*) p=0 ;; esac
  if [ "$p" != "$last" ]; then
    echo $(( p * max / pmax )) > "$BR"
    if [ "$p" = 0 ]; then                  # screen off
      ev "screen off suspends=$(cat /sys/power/suspend_stats/success)/$(cat /sys/power/suspend_stats/fail)"
      [ $DEEP = 1 ] && inputs unbind
      off_at=$(date +%s)
    elif [ "$last" = 0 ]; then             # screen on
      [ $DEEP = 1 ] && inputs bind &
      off_at=; ev_t=$(date +%s); last_irq=$(tirq); busy=0
      ev "screen on suspends=$(cat /sys/power/suspend_stats/success)/$(cat /sys/power/suspend_stats/fail)"
    fi
    last=$p
  fi
  n=$(( (n + 1) % 8 ))
  if [ $n = 0 ]; then                      # Night Light every 2 s (settings is a binder call)
    ct=$(getprop persist.boox.light.warmth)
    case "$ct" in ''|*[!0-9]*) ct=0 ;; esac
    if [ "$(settings get secure night_display_activated 2>/dev/null)" = 1 ]; then
      k=$(settings get secure night_display_color_temperature 2>/dev/null)
      case "$k" in ''|*[!0-9]*) k=2850 ;; esac
      nl=$(( (4082 - k) * ctmax / (4082 - 2596) ))
      [ "$nl" -gt "$ct" ] && ct=$nl
    fi
    [ "$ct" -lt 0 ] && ct=0
    [ "$ct" -gt "$ctmax" ] && ct=$ctmax
    if [ "$ct" != "$lastct" ]; then echo "$ct" > "$CT"; lastct=$ct; fi
    t=$((t + 1))                           # touch check (builtins only)
    [ -d /proc/$cpid ] || { n2=$(pidof vendor.qti.hardware.display.composer-service); ev "composer restarted: pid $cpid -> $n2"; cpid=$n2; }
    [ $((t % 1800)) = 0 ] && ev "hourly uptime=$(cut -d' ' -f1 /proc/uptime)s suspends=$(cat /sys/power/suspend_stats/success)/$(cat /sys/power/suspend_stats/fail)"
    if [ "$p" != 0 ]; then
      irq=; ss=; read irq < $TP/drv_irq 2>/dev/null; read ss < $TP/sleep_status 2>/dev/null
      case "$irq/$ss" in *DISABLED*|*/off) bad=$((bad + 1)) ;; *) bad=0 ;; esac
      if [ $bad -ge 2 ] && [ $((t - tfix)) -ge 10 ]; then touch_recover "$irq" "$ss"; tfix=$t; bad=0; fi
      ti=$(tirq); now=$(date +%s)
      if [ -n "$ti" ] && tdead "$ti" "$now"; then
        d=$(touch_dump)
        if [ $((now - tdead_at)) -lt 600 ] && [ "$(getprop persist.boox.touch.autoreboot)" != 0 ]; then
          ev "touch dead again (IRQs, no events), state in $d: rebooting"; svc power reboot
        else
          ev "touch dead (IRQs, no events), state in $d: rebinding"; inputs unbind; sleep 1; inputs bind
        fi
        tdead_at=$now; ev_t=$(date +%s); last_irq=$(tirq); busy=0
      fi
    else
      bad=0
      # Auto power off, as the stock firmware does: after persist.boox.autooff_h hours (default 24,
      # 0 = never) with the screen off and no charger. Wall clock, because sleep stops in suspend.
      # Runs on the first wake (Wi-Fi, alarm) after the limit.
      h=$(getprop persist.boox.autooff_h); case "$h" in ''|*[!0-9]*) h=24 ;; esac
      if [ "$h" -gt 0 ] && [ -n "$off_at" ] && [ $(( $(date +%s) - off_at )) -ge $(( h * 3600 )) ] &&
         [ "$(cat /sys/class/power_supply/usb/online 2>/dev/null)" != 1 ]; then
        ev "auto power off after ${h} h screen off"; svc power shutdown
      fi
    fi
  fi
  sleep 0.25
done
