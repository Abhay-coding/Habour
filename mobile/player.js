// Videos and music from the laptop. The phone reads only the part it is about to play.
import React, { useEffect, useRef, useState } from "react";
import { Modal, Platform, Pressable, View } from "react-native";
import { requireNativeView, requireOptionalNativeModule } from "expo";
import { base, place } from "./link";
import { headers } from "./uploads";
import { Button, C, Icon, Note, Tile, Txt } from "./ui";

const { clock } = require("./shelf");
export const Link = requireOptionalNativeModule("HarborLink");
export const canPlay = Platform.OS === "android" && !!Link?.frame;
const Native = canPlay ? requireNativeView("HarborLink") : null;
export const MOVIE = /\.(mp4|m4v|mov|mkv|webm|3gp)$/i, SONG = /\.(mp3|m4a|aac|flac|ogg|opus|wav)$/i;
const FIRST = { playing: false, waiting: true, ended: false, problem: "", at: 0, length: 0 };
const WHY = {
  format: "This phone cannot play this kind of file here. Another app might.",
  lost: "The connection to your laptop was lost.", gone: "This file is no longer available.",
  old: "Update Harbor on the laptop to play this here.",
};

// Pictures load through the same trusted connection as everything else.
export function useSource(p, stale) {
  const [source, set] = useState(null);
  useEffect(() => {
    let live = true;
    if (!stale) Promise.all([base(p), headers(p)]).then(([url, h]) => live && set({ url, headers: { Authorization: h.Authorization }, away: place(p) === "Away from home" })).catch(() => {});
    return () => { live = false; };
  }, [p.id, stale]);
  return source;
}

export function usePlayer(ended) {
  const ref = useRef(null), [state, set] = useState(FIRST), done = useRef(false), last = useRef(ended);
  last.current = ended;
  const act = (name, ...rest) => ref.current?.[name]?.(...rest)?.catch?.(() => {});
  return {
    ref, state, reset: () => { done.current = false; set(FIRST); },
    onState: ({ nativeEvent: next }) => {
      set(next);
      if (next.ended && !done.current) last.current?.();
      done.current = next.ended;
    },
    toggle: () => act(state.playing ? "pause" : "play"),
    seek: (to) => { const at = Math.max(0, Math.min(state.length, to)); set((s) => ({ ...s, at })); act("seek", at); },
  };
}
export function Picture({ player, url, headers, style }) {
  useEffect(() => player.reset, [url]);
  return Native && <Native ref={player.ref} url={url} headers={headers} onState={player.onState} style={style} />;
}

function Line({ player }) {
  const { state } = player, [width, setWidth] = useState(1), [held, hold] = useState(null);
  const part = held ?? (state.length ? state.at / state.length : 0);
  const to = (e) => Math.max(0, Math.min(1, e.nativeEvent.locationX / width));
  return (
    <View>
      <View accessible accessibilityRole="adjustable" accessibilityLabel="Position" accessibilityValue={{ text: clock(state.at) + " of " + clock(state.length) }}
        accessibilityActions={[{ name: "increment" }, { name: "decrement" }]} onAccessibilityAction={(e) => player.seek(state.at + (e.nativeEvent.actionName === "increment" ? 10000 : -10000))}
        onLayout={(e) => setWidth(e.nativeEvent.layout.width || 1)} onStartShouldSetResponder={() => state.length > 0} onResponderTerminationRequest={() => false}
        onResponderGrant={(e) => { hold(to(e)); return true; }} onResponderMove={(e) => hold(to(e))} onResponderTerminate={() => hold(null)}
        onResponderRelease={(e) => { player.seek(to(e) * state.length); hold(null); }} style={{ height: 40, justifyContent: "center" }}>
        <View pointerEvents="none" style={{ height: 6, borderRadius: 3, backgroundColor: C.track }}><View style={{ height: 6, borderRadius: 3, backgroundColor: C.mint, width: part * 100 + "%" }} /></View>
        <View pointerEvents="none" style={{ position: "absolute", left: part * (width - 16), width: 16, height: 16, borderRadius: 8, backgroundColor: C.mint }} />
      </View>
      <View style={{ flexDirection: "row", justifyContent: "space-between", marginTop: -6 }}><Note>{clock(held === null ? state.at : held * state.length)}</Note><Note>{clock(state.length)}</Note></View>
    </View>
  );
}
const Round = ({ icon, label, onPress, big, off }) => (
  <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled: !!off }} disabled={off} onPress={onPress}
    style={({ pressed }) => ({ width: big ? 72 : 54, height: big ? 72 : 54, borderRadius: 36, alignItems: "center", justifyContent: "center", backgroundColor: big ? C.mint : C.alt, opacity: off ? 0.35 : pressed ? 0.75 : 1 })}>
    <Icon name={icon} size={big ? 38 : 26} color={big ? C.deep : C.ink} />
  </Pressable>
);
export function Controls({ player, open, prev, next, note = " " }) {
  const { state } = player;
  if (state.problem)
    return (
      <View style={{ gap: 12 }}>
        <Txt style={{ textAlign: "center" }}>{WHY[state.problem] || WHY.format}</Txt>
        {state.problem !== "format" && state.problem !== "old" && <Button label="Try again" icon="refresh" kind="alt" onPress={player.toggle} />}
        {open && (state.problem === "format" || state.problem === "old") && <Button label="Open in another app" icon="open-in-new" onPress={open} />}
      </View>
    );
  return (
    <View style={{ gap: 8 }}>
      <Line player={player} />
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 18 }}>
        {prev !== undefined && <Round icon="skip-previous" label="Previous" off={!prev} onPress={prev} />}
        <Round icon="rewind-10" label="Back 10 seconds" onPress={() => player.seek(state.at - 10000)} />
        <Round big icon={state.playing ? "pause" : "play"} label={state.playing ? "Pause" : "Play"} onPress={player.toggle} />
        <Round icon="fast-forward-10" label="Forward 10 seconds" onPress={() => player.seek(state.at + 10000)} />
        {next !== undefined && <Round icon="skip-next" label="Next" off={!next} onPress={next} />}
      </View>
      <Note style={{ textAlign: "center" }}>{state.waiting ? "Loading…" : note}</Note>
    </View>
  );
}

// One film, or the songs of a folder one after another.
export function PlayerScreen({ x, source, files, first, open, close }) {
  const [at, go] = useState(first), file = files[at], song = SONG.test(file.name);
  const step = (n) => (files[at + n] ? () => go(at + n) : null);
  const player = usePlayer(() => song && step(1)?.());
  return (
    <Modal onRequestClose={close} animationType="slide" statusBarTranslucent navigationBarTranslucent>
      <View style={{ flex: 1, backgroundColor: "#061012", paddingTop: x.edge.top + 8, paddingBottom: x.edge.bottom + 16 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 6, paddingHorizontal: 8 }}>
          <Pressable accessibilityRole="button" accessibilityLabel="Close" onPress={close} style={{ width: 48, height: 48, alignItems: "center", justifyContent: "center" }}><Icon name="arrow-left" size={26} /></Pressable>
          <Txt b size={17} numberOfLines={1} style={{ flex: 1 }}>{file.name}</Txt>
        </View>
        <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}>
          <Picture player={player} url={source.url + "/api/v1/library/file?path=" + encodeURIComponent(file.path)} headers={source.headers} style={{ position: "absolute", left: 0, right: 0, top: 0, bottom: 0 }} />
          {song && <Tile icon="music" tint={C.violet} size={180} />}
        </View>
        <View style={{ paddingHorizontal: 18, paddingTop: 10 }}>
          <Controls player={player} open={() => { close(); open(file); }} note="Plays from your laptop while Harbor is open." {...(files.length > 1 && { prev: step(-1), next: step(1) })} />
        </View>
      </View>
    </Modal>
  );
}
