#!/usr/bin/env bash
# Przenosi strumienie aplikacji na wejscie lancucha Ally DSP.
# Domyslny sink pozostaje FIZYCZNY, wiec klawisze glosnosci i OSD Steam reguluja
# glosnosc ZA lancuchem - leveler nie kompensuje skrecenia.
#
# Routing dziala tylko wtedy, gdy aktywnym wyjsciem jest glosnik wewnetrzny.
# Po wybraniu HDMI/TV, USB albo BT strumienie zostaja na wybranym wyjsciu,
# a te wczesniej wciagniete do allydsp_in wracaja na nie.
#
# Czego NIE przenosimy: wlasnych wezlow DSP oraz wyjsc innych lancuchow
# (np. systemowego filter-chain "ROG Ally/X" z CachyOS/Bazzite). Przeniesienie
# ich do allydsp_in przetwarzalo by dzwiek dwa razy.
#
# Routing jest zdarzeniowy (pactl subscribe), z fallbackiem co 5 s. Dzieki temu
# nowy strumien trafia do lancucha od razu, a w spoczynku nie ma odpytywania.
set -u
HOME_DIR="${HOME:-/home/deck}"
FIX="$HOME_DIR/ally-dsp-fix"
STATE_JSON="$FIX/state.json"
LEGACY_SETTINGS="$HOME_DIR/homebrew/settings/Ally DSP/settings.json"
IN_NODE=allydsp_in
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
PHYS=${ALLYDSP_TARGET:-alsa_output.pci-0000_64_00.6.analog-stereo}
if command -v pactl >/dev/null 2>&1 && ! pactl list short sinks 2>/dev/null | awk '{print $2}' | grep -qx "$PHYS"; then
  alt=$(pactl list short sinks 2>/dev/null | awk '$2 ~ /^alsa_output\./ && $2 !~ /hdmi|iec958/ {print $2; exit}')
  [ -n "$alt" ] && PHYS="$alt"
fi

state_enabled() {
  local f="$STATE_JSON"
  [ -f "$f" ] || f="$LEGACY_SETTINGS"
  [ -f "$f" ] || return 0
  ! grep -q '"enabled"[[:space:]]*:[[:space:]]*false' "$f"
}

route_once() {
  local in_id phys_id default_sink route_to_dsp evac_target
  state_enabled || return 0

  in_id=$(pactl list short sinks 2>/dev/null | awk -v n="$IN_NODE" '$2==n {print $1; exit}')
  [ -n "$in_id" ] || return 0

  default_sink=$(pactl get-default-sink 2>/dev/null || true)
  [ -n "$default_sink" ] || return 0

  phys_id=$(pactl list short sinks 2>/dev/null | awk -v n="$PHYS" '$2==n {print $1; exit}')
  route_to_dsp=0
  [ -n "$phys_id" ] && [ "$default_sink" = "$PHYS" ] && route_to_dsp=1

  # Gdy wybrane jest wyjscie zewnetrzne (HDMI/USB/BT), strumienie, ktore
  # plugin wczesniej wciagnal do allydsp_in, wracaja na to wyjscie. Nowych
  # strumieni nie ruszamy.
  evac_target=""
  if [ "$route_to_dsp" = 0 ]; then
    case "$default_sink" in
      "$IN_NODE"|allydsp_out|echo-cancel-sink|effect_*|alsa_loopback*) ;;
      *) evac_target="$default_sink" ;;
    esac
  fi

  pactl list sink-inputs 2>/dev/null | awk '
    /^Sink Input #/ {
      idx = $0; sub(/^Sink Input #/, "", idx)
      sink = ""; node = ""; media = ""
    }
    /^\tSink: / {
      sink = $0; sub(/^\tSink: /, "", sink)
    }
    /^\t\tnode\.name = / {
      node = $0; sub(/^\t\tnode\.name = /, "", node); gsub(/"/, "", node)
    }
    /^\t\tmedia\.name = / {
      media = $0; sub(/^\t\tmedia\.name = /, "", media); gsub(/"/, "", media)
    }
    /^$/ {
      if (idx != "") printf "%s\t%s\t%s\t%s\n", idx, sink, node, media
      idx = ""; sink = ""; node = ""; media = ""
    }
    END {
      if (idx != "") printf "%s\t%s\t%s\t%s\n", idx, sink, node, media
    }
  ' | while IFS=$'\t' read -r idx sink node media; do
      [ -n "$idx" ] || continue
      case "$node" in
        allydsp_out|"ROG Ally/X corrected"|echo-cancel-playback|echo-cancel-capture|effect_*|alsa_loopback*)
          continue ;;
      esac
      case "$media" in
        "Ally DSP:"*|"Echo-Cancel"*) continue ;;
      esac
      if [ "$route_to_dsp" = 1 ]; then
        # Tylko strumienie na fizycznym glosniku wewnetrznym (domyslnie tam
        # trafiajace). Reczne przypiecie aplikacji do HDMI/USB zostaje.
        [ "$sink" = "$phys_id" ] || continue
        pactl move-sink-input "$idx" "$IN_NODE" >/dev/null 2>&1
      elif [ -n "$evac_target" ]; then
        [ "$sink" = "$in_id" ] || continue
        pactl move-sink-input "$idx" "$evac_target" >/dev/null 2>&1
      fi
    done
}

while true; do
  route_once
  # Nasluchujemy zdarzen; timeout zapewnia, ze po restarcie PipeWire albo po
  # wlaczeniu DSP istniejace strumienie tez zostana przeciagniete.
  timeout 5 pactl subscribe 2>/dev/null | while IFS= read -r line; do
    case "$line" in
      *sink-input*|*server*)
        route_once
        ;;
    esac
  done
done
