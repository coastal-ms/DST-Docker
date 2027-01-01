#!/bin/sh
set -eu
# Arguments remain separate through the user switch. Never print credentials.
saved=/home/dune/server/DuneSandbox/Saved
settings="$saved/UserSettings"
config='/home/dune/.config/Epic/Unreal Engine/Engine/Config'
if [ ! -d "$settings" ] || [ -L "$settings" ]; then
    echo 'The authoritative UserSettings directory is missing or unsupported. No defaults were substituted.' >&2
    exit 1
fi
mkdir -p '/home/dune/.config/Epic/Unreal Engine/Engine'
if [ -e "$config" ] && [ ! -L "$config" ]; then
    echo 'The game configuration directory needs review; existing files were preserved.' >&2
    exit 1
fi
# Per-partition settings are independent snapshots, selected at process start.
# Global edits stay the fallback for files without a map override. Never point
# a running game's INI directory directly at mutable shared settings.
case "${SERVER_INDEX:-}" in ''|*[!0-9]*) echo 'A map partition is required for settings.' >&2; exit 1;; esac
overrides="$settings/.dst-map-settings/$SERVER_INDEX/UserSettings"
effective="$saved/.dst-effective-settings"
for directory in "$settings/.dst-map-settings" "$settings/.dst-map-settings/$SERVER_INDEX" "$overrides" "$effective"; do
    if [ -L "$directory" ] || { [ -e "$directory" ] && [ ! -d "$directory" ]; }; then
        echo 'The map settings directory needs review.' >&2; exit 1
    fi
done
mkdir -p "$effective"
for name in UserGame.ini UserEngine.ini UserServerCustomSettings.ini; do
    source="$settings/$name"
    if [ -L "$overrides/$name" ] || [ -L "$source" ] || [ -L "$effective/$name" ]; then
        echo 'The map settings file needs review.' >&2; exit 1
    fi
    for candidate in "$overrides/$name" "$source" "$effective/$name"; do
        if [ -e "$candidate" ] && [ ! -f "$candidate" ]; then
            echo 'The map settings file is not a regular file.' >&2; exit 1
        fi
    done
    if [ "$name" = UserServerCustomSettings.ini ] && [ -f "$overrides/$name" ]; then
        # Legacy files are complete until the settings service backs them up.
        # New files carry only map assignments. Resolve against Global on every start.
        temporary=$(mktemp "$effective/.dst-settings.XXXXXX")
        cp "$overrides/$name" "$temporary"
        if grep -qxF '; DST-MapOverrides-v1' "$temporary" && [ -f "$source" ]; then
            merged=$(mktemp "$effective/.dst-settings.XXXXXX")
            LC_ALL=C awk '
                function emit(  i) {
                    for (i=1; i<=count; i++) print values[i]
                    emitted=1
                }
                {
                    text=tolower($0)
                    sub(/^\357\273\277/, "", text)
                    gsub(/^[ \t]+|[ \t\r]+$/, "", text)
                    if (text ~ /^\[/) active=(text=="[/script/dunesandbox.userservercustomsettings]")
                    key=""
                    if (active && text ~ /^[a-z_][a-z_0-9]*[ \t]*=/) {
                        key=text
                        sub(/[ \t]*=.*/, "", key)
                    }
                }
                FILENAME==ARGV[1] {
                    if (key!="") { local[key]=1; values[++count]=$0 }
                    if ($0 ~ /^; DST-WorldRules-v1=/) profile=$0
                    next
                }
                FNR==1 && text !~ /^\[/ { active=0; key="" }
                (key in local) || /^; DST-WorldRules-v1=/ { next }
                { print; if (active && !emitted) emit() }
                END {
                    if (!emitted) { print "[/Script/DuneSandbox.UserServerCustomSettings]"; emit() }
                    if (profile!="") print profile
                }
            ' "$temporary" "$source" > "$merged"
            rm -f "$temporary"
            temporary=$merged
        fi
        chmod 600 "$temporary"
        mv -f "$temporary" "$effective/$name"
        continue
    fi
    if [ -f "$source" ]; then
        temporary=$(mktemp "$effective/.dst-settings.XXXXXX")
        cp "$source" "$temporary"; chmod 600 "$temporary"; mv -f "$temporary" "$effective/$name"
    else
        rm -f "$effective/$name"
    fi
done
# Only change the private snapshot. A clock marker holds minutes since
# midnight, or -1 for a natural cycle. Missing markers inherit the shared INI.
case "${1:-}" in
    Survival_*|PolarCap_*|DeepDesert_*) family=${1%%_*} ;;
    *) family= ;;
esac
ini="$effective/UserGame.ini"
zones="$overrides/.dst-security-zones"
if [ -L "$zones" ] || { [ -e "$zones" ] && [ ! -f "$zones" ]; }; then
    echo 'The map Security Zones override needs review.' >&2
    exit 1
fi
if [ -n "$family" ] && [ -f "$zones" ]; then
    value=$(cat "$zones")
    case "$value" in
        True|False) ;;
        *) echo 'The map Security Zones override needs review.' >&2; exit 1 ;;
    esac
    source="$ini"
    [ -f "$source" ] || source=/dev/null
    temporary=$(mktemp "$effective/.dst-zones.XXXXXX")
    LC_ALL=C awk -v value="$value" '
        {
            line=tolower($0)
            sub(/^\357\273\277/, "", line)
            gsub(/^[ \t]+|[ \t\r]+$/, "", line)
            if (line ~ /^\[/) {
                in_scope=(line=="[/script/dunesandbox.securityzonessubsystem]")
                if (in_scope && !written) {
                    print $0
                    print "m_bAreSecurityZonesEnabled=" value
                    written=1
                    next
                }
            }
            if (in_scope && line ~ /^m_baresecurityzonesenabled[[:space:]]*=/) next
            print $0
        }
        END {
            if (!written) {
                print "[/Script/DuneSandbox.SecurityZonesSubsystem]"
                print "m_bAreSecurityZonesEnabled=" value
            }
        }
    ' "$source" > "$temporary"
    chmod 600 "$temporary"
    mv -f "$temporary" "$ini"
fi
if [ -n "$family" ] && [ -f "$ini" ] &&
    { [ "$family" = PolarCap ] || grep -qF ";DST-Clock $family " "$ini"; }; then
    temporary=$(mktemp "$effective/.dst-clock.XXXXXX")
    if LC_ALL=C awk -v family="$family" '
        # Polar ignores the selected start hour but honors the freeze switch.
        # Keep it cycling even with a fixed Global clock or legacy Polar marker.
        BEGIN { if (family=="PolarCap") { minute=-1; count=1 } }
        FNR==NR {
            if (family=="PolarCap") next
            if (FNR==1) sub(/^\357\273\277/, "")
            sub(/\r$/, "")
            if ($1==";DST-Clock" && $2==family) {
                if (NF!=3 || length($3)>4 || $3 !~ /^(-1|[0-9]+)$/ || $3+0>1439) exit 1
                minute=$3+0
                count++
            }
            next
        }
        function emit() {
            if (minute==-1) print "m_bTimeOfDayEnabled=True"
            else {
                printf "m_StartTime=%.8f\n", minute/60
                print "m_bTimeOfDayEnabled=False"
            }
            emitted=1
        }
        {
            if (family=="PolarCap" && $0 ~ /^(\357\273\277)?;DST-Clock[ \t]+PolarCap[ \t]/) next
            text=tolower($0)
            sub(/^\357\273\277/, "", text)
            sub(/^[ \t]+/, "", text)
            sub(/[ \t\r]+$/, "", text)
            if (text ~ /^\[/) {
                clock=(text=="[/script/dunesandbox.timeofdaysettings]")
                print
                if (clock && !emitted) emit()
            } else if (!clock || text !~ /^(m_starttime|m_btimeofdayenabled)[ \t]*=/) print
        }
        END {
            if (count!=1) exit 1
            if (!emitted) { print "[/Script/DuneSandbox.TimeOfDaySettings]"; emit() }
        }
    ' "$ini" "$ini" > "$temporary"; then
        mv -f "$temporary" "$ini"
    else
        rm -f "$temporary"
        echo 'Map clock could not be applied. Check the saved clock entries.' >&2
        exit 1
    fi
fi
ln -sfn "$effective" "$config"
if [ "$family" = PolarCap ]; then
    # Retire only the three DST files left in reused containers by 7b0d6309.
    # Shipping servers reject the unsigned package before loading the world.
    for ext in pak ucas utoc; do
        rm -f "/home/dune/server/DuneSandbox/Content/Paks/pakchunk998-DSTPolarClock-LinuxServer_P.$ext"
    done
fi
# The custom retail INI is a runtime projection of the same authoritative
# file shown in File Browser and Server Settings. Absence clears an old copy.
runtime="$saved/Config/LinuxServer"
mkdir -p "$runtime"
if [ -L "$effective/UserServerCustomSettings.ini" ] || [ -L "$runtime/ServerCustomSettings.ini" ]; then
    echo 'The server settings projection needs review.' >&2
    exit 1
fi
if [ -f "$effective/UserServerCustomSettings.ini" ]; then
    temporary=$(mktemp "$runtime/.dst-server-settings.XXXXXX")
    cp "$effective/UserServerCustomSettings.ini" "$temporary"
    chmod 600 "$temporary"
    mv -f "$temporary" "$runtime/ServerCustomSettings.ini"
else
    rm -f "$runtime/ServerCustomSettings.ini"
fi
# A restored base can still use BuildingSettings' seven-day default. Mirror a
# custom map duration into the private game snapshot unless the operator set
# a seconds override. Leave Funcom's stock 16-hour template alone.
custom="$effective/UserServerCustomSettings.ini"
if [ -n "$family" ] && [ -f "$custom" ]; then
    seconds=$(LC_ALL=C awk '
        {
            line=tolower($0)
            sub(/^\357\273\277/, "", line)
            sub(/[;#].*$/, "", line)
            gsub(/^[ \t]+|[ \t\r]+$/, "", line)
            if (line ~ /^\[/) active=(line=="[/script/dunesandbox.userservercustomsettings]")
            if (!active) next
            if (line ~ /^difficultylevel[ \t]*=/) custom=(line ~ /= *custom$/)
            if (line ~ /^basebackuptooltimerestriction[ \t]*=/) {
                sub(/^[^=]*=[ \t]*/, "", line)
                hours=line
            }
        }
        END {
            if (custom && hours ~ /^([0-9]+([.][0-9]*)?|[.][0-9]+)$/ &&
                hours+0 != 16 && hours*3600 <= 2147483647)
                printf "%.0f", int(hours*3600+0.5)
        }
    ' "$custom")
    if [ -n "$seconds" ] &&
        ! grep -Eiq '^[[:space:]]*m_BaseBackupToolTimeRestrictionInSeconds[[:space:]]*=' "$ini" 2>/dev/null &&
        ! grep -Eiq '^[[:space:]]*dw\.OverrideBaseBackupToolTimeRestrictionInSeconds[[:space:]]*=' "$effective/UserEngine.ini" 2>/dev/null; then
        printf '\n[/Script/DuneSandbox.BuildingSettings]\nm_BaseBackupToolTimeRestrictionInSeconds=%s\n' "$seconds" >> "$ini"
    fi
fi
if [ -L "$settings/.dst-startup-exec-commands" ]; then
    echo 'The startup settings projection needs review.' >&2
    exit 1
fi
commands=
if [ -f "$settings/.dst-startup-exec-commands" ]; then
    IFS= read -r commands < "$settings/.dst-startup-exec-commands" || [ -z "$commands" ]
fi
if { [ "$family" = Survival ] || [ "$family" = DeepDesert ]; } && [ -s /dst-sietch ]; then
    name=$(cat /dst-sietch)
    if [ -f "$effective/UserEngine.ini" ]; then
        sed -i '/^[[:space:]]*Bgd\.ServerDisplayName[[:space:]]*=/Id' "$effective/UserEngine.ini"
    fi
    commands="${commands:+$commands,}Bgd.ServerDisplayName '$name'"
fi
if [ "${1:-}" = Overmap ] && [ -f /dst-direct-deep-desert ] && [ "$(cat /dst-direct-deep-desert)" = 1 ]; then
    commands="${commands:+$commands,}igw.travel.dimensionselection.enabled 0"
fi
if [ -n "$commands" ]; then set -- "$@" "-ExecCmds=$commands"; fi
chown -R dune:nogroup "$saved" /home/dune/.config
update-ca-certificates >/dev/null 2>&1
cd /home/dune/server
# The stock wrapper leaves a waiting shell above the native process. Exec the
# same packaged binary after dropping privileges so shutdown signals reach it.
binary=/home/dune/server/DuneSandbox/Binaries/Linux/DuneSandboxServer-Linux-Shipping
chmod +x "$binary"
# setpriv changes credentials without applying a login user's environment.
# Unreal resolves its per-user INI layer through HOME; retaining /root here
# silently skips the authoritative UserGame.ini/UserEngine.ini directory.
export HOME=/home/dune USER=dune LOGNAME=dune XDG_CONFIG_HOME=/home/dune/.config
exec setpriv --reuid=dune --regid=nogroup --init-groups "$binary" DuneSandbox "$@"
