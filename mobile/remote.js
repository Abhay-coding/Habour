// Steering the laptop: sound, slides, clipboard, sleep and power.
import React, { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Alert, Pressable, View } from "react-native";
import { requireOptionalNativeModule } from "expo";
import { request } from "./uploads";
import { home } from "./link";
import { tryWaking, wake } from "./nap";
import { Bar, Button, C, Card, Icon, List, Note, Row, Screen, Sheet, Tile, Txt } from "./ui";

const { line, newest } = require("./steer");
const { clock } = require("./shelf");
const Link = requireOptionalNativeModule("HarborLink");
export const canClip = !!Link?.board;
const ask = (x, body, limit = 6000) => request(x.p, "laptop", body, limit);

// Presses, in order. The volume buttons and the bright screen last as long as this page is open.
function useKeys(x, buttons) {
  const say = useRef(), act = useRef(), send = useRef();
  say.current = x.say;
  act.current = buttons;
  send.current ??= line(async (key) => {
    try { await ask(x, { op: "key", key }); } catch (e) { say.current(e.message); }
  });
  useEffect(() => {
    if (!Link?.buttons) return;
    Link.buttons(true).catch(() => {});
    const sub = Link.addListener("button", ({ name }) => act.current(name));
    return () => { sub.remove(); Link.buttons(false).catch(() => {}); };
  }, []);
  return (key) => { if (!send.current(key)) say.current("One moment, the laptop is slow to answer"); };
}

const Round = ({ icon, label, onPress, size = 66, main, off }) => (
  <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={off} accessibilityState={{ disabled: !!off }} onPress={onPress}
    style={({ pressed }) => ({ width: size, height: size, borderRadius: size / 2, alignItems: "center", justifyContent: "center", backgroundColor: main ? C.mint : C.alt, opacity: off ? 0.45 : pressed ? 0.7 : 1 })}>
    <Icon name={icon} size={size * 0.46} color={main ? C.deep : C.altInk} />
  </Pressable>
);
const Lost = () => <Card style={{ paddingVertical: 4 }}><Row bare icon="sleep" tint={C.sand} title="The laptop is not reachable" sub="This page works again by itself." /></Card>;

export function RemoteScreen({ x, back }) {
  const [sound, set] = useState(undefined), now = useRef(null), touched = useRef(0), put = useRef();
  const show = (s) => { now.current = s; set(s); };
  put.current ??= newest(async (body, last) => {
    try {
      const { sound: s } = await ask(x, body);
      if (last()) { show(s); touched.current = 0; }
    } catch (e) { touched.current = 0; x.say(e.message); }
  });
  useEffect(() => {
    let live = true;
    // The sound can also be changed on the laptop.
    const look = () => touched.current || ask(x).then((d) => live && !touched.current && show(d.sound)).catch(() => {});
    if (x.stale) return;
    look();
    const timer = setInterval(look, 4000);
    return () => { live = false; clearInterval(timer); };
  }, [x.p.id, x.stale]);
  const change = (by) => {
    const s = now.current;
    if (!s) return;
    const volume = Math.max(0, Math.min(100, s.volume + by));
    touched.current = 1;
    show({ volume, muted: false });
    put.current({ op: "volume", value: volume });
  };
  const mute = () => {
    touched.current = 1;
    show({ ...sound, muted: !sound.muted });
    put.current({ op: "mute", value: !sound.muted });
  };
  const press = useKeys(x, (name) => change(name === "up" ? 4 : -4)), off = x.stale || !sound;
  return (
    <Screen title="Films and music" edge={x.edge} back={back}>
      {x.stale && <Lost />}
      <Card style={{ alignItems: "center", gap: 14, paddingVertical: 34 }}>
        <Tile icon="television-play" tint={C.pink} size={104} />
        <Txt b size={21} style={{ alignSelf: "stretch", textAlign: "center" }}>Your laptop’s player</Txt>
        <Txt color={C.mute} style={{ alignSelf: "stretch", textAlign: "center" }}>Works with most players and websites. Start something on the laptop first.</Txt>
      </Card>
      <View style={{ flexDirection: "row", justifyContent: "space-evenly", alignItems: "center", paddingVertical: 14 }}>
        <Round icon="skip-previous" label="Previous" off={x.stale} onPress={() => press("previous")} />
        <Round icon="play-pause" label="Play or pause" size={92} main off={x.stale} onPress={() => press("play")} />
        <Round icon="skip-next" label="Next" off={x.stale} onPress={() => press("next")} />
      </View>
      {sound === null ? <Note style={{ textAlign: "center" }}>This laptop has no speaker or headphones right now.</Note> : (
        <Card style={{ gap: 14 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <Round icon="minus" label="Quieter" size={52} off={off} onPress={() => change(-5)} />
            <View style={{ flex: 1, gap: 9 }} accessible accessibilityLiveRegion="polite" accessibilityLabel={sound ? (sound.muted ? "Muted" : "Volume " + sound.volume + " percent") : "Volume"}>
              <Txt b style={{ textAlign: "center" }}>{!sound ? "Volume" : sound.muted ? "Muted" : "Volume " + sound.volume + "%"}</Txt>
              <Bar part={sound && !sound.muted ? sound.volume : 0} />
            </View>
            <Round icon="plus" label="Louder" size={52} off={off} onPress={() => change(5)} />
          </View>
          <Button kind="alt" icon={sound?.muted ? "volume-high" : "volume-off"} label={sound?.muted ? "Turn the sound on" : "Mute"} disabled={off} onPress={mute} />
        </Card>
      )}
      {!!Link?.buttons && sound !== null && <Note style={{ textAlign: "center" }}>Your phone’s volume buttons change the laptop’s sound here.</Note>}
    </Screen>
  );
}

export function SlidesScreen({ x, back }) {
  const [since, start] = useState(0), [, tick] = useState(0);
  useEffect(() => {
    if (!since) return;
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [since]);
  const press = useKeys(x, (name) => go(name === "down" ? "forward" : "back"));
  const go = (key) => {
    if (x.stale) return;
    // The clock starts with the first slide, not while you are still setting up.
    if (key === "forward") start((at) => at || Date.now());
    press(key);
  };
  return (
    <Screen title="Slides" edge={x.edge} back={back}>
      {x.stale && <Lost />}
      <Card style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
        <View style={{ flex: 1 }}>
          <Note>{since ? "Time so far" : "Starts with your first slide"}</Note>
          <Txt b size={44} accessibilityLabel={"Time so far, " + clock(since ? Date.now() - since : 0)}>{clock(since ? Date.now() - since : 0)}</Txt>
        </View>
        {!!since && <Button kind="alt" label="Reset" onPress={() => start(0)} style={{ minHeight: 48, paddingHorizontal: 18 }} />}
      </Card>
      <Pressable accessibilityRole="button" accessibilityLabel="Next slide" disabled={x.stale} onPress={() => go("forward")}
        style={({ pressed }) => ({ minHeight: 270, borderRadius: 30, backgroundColor: C.mint, alignItems: "center", justifyContent: "center", opacity: x.stale ? 0.45 : pressed ? 0.75 : 1 })}>
        <Icon name="chevron-right" size={92} color={C.deep} /><Txt b size={26} color={C.deep}>Next</Txt>
      </Pressable>
      <View style={{ flexDirection: "row", gap: 10 }}>
        <Button kind="alt" icon="chevron-left" label="Back" disabled={x.stale} onPress={() => go("back")} style={{ flex: 1, minHeight: 64 }} />
        <Button kind="alt" icon="eye-off-outline" label="Black screen" hint="Press again to show the slide" disabled={x.stale} onPress={() => go("black")} style={{ flex: 1, minHeight: 64 }} />
      </View>
      <Note>Open your slides on the laptop and start the slideshow first. Works with PowerPoint, Google Slides and PDFs.{Link?.buttons ? " Volume down goes to the next slide, volume up goes back." : ""}</Note>
    </Screen>
  );
}

export function ClipSheet({ x, close }) {
  const [text] = useState(() => { try { return Link.board(); } catch { return ""; } }), [busy, work] = useState(""), [got, take] = useState(null);
  const run = async (op, job) => { work(op); try { await job(); } catch (e) { x.say(e.message); } work(""); };
  const put = () => run("copy", async () => { await ask(x, { op: "copy", text }, 10000); x.say("Ready to paste on the laptop"); close(); });
  const get = () => run("paste", async () => {
    const { text: found } = await ask(x, { op: "paste" }, 10000);
    if (!found) return x.say("There is no text on the laptop’s clipboard");
    Link.clip(found);
    take(found);
    x.say("Copied. Paste it anywhere");
  });
  return (
    <Sheet title="Clipboard" close={close}>
      <Card style={{ backgroundColor: C.bar }}>
        <Note>{got !== null ? "From your laptop, now copied here" : "Copied on your phone"}</Note>
        <Txt b={!!(got ?? text)} numberOfLines={6} color={(got ?? text) ? C.ink : C.mute}>{(got ?? text) || "No text yet"}</Txt>
      </Card>
      {got === null && <Button icon="laptop" label="Put it on the laptop" busy={busy === "copy"} disabled={!text || text.length > 20000 || !!busy || x.stale} onPress={put} />}
      {got === null ? <Button kind="alt" icon="cellphone" label="Get what the laptop copied" busy={busy === "paste"} disabled={!!busy || x.stale} onPress={get} /> : <Button label="Done" onPress={close} />}
      <Note>{text.length > 20000 ? "That is too much text for the laptop. Copy a shorter part." : "Harbor reads the clipboard only when you tap. Nothing is saved."}</Note>
    </Sheet>
  );
}

// Shown only after a test proved that this laptop wakes up.
export function WakeButton({ x }) {
  const [busy, work] = useState(false), live = useRef(true);
  useEffect(() => () => { live.current = false; }, []);
  if (!x.nap.ok || !x.nap.cards?.length || x.nap.how === "off") return null;
  async function go() {
    work(true);
    try {
      const woke = await wake(x.p, x.nap.cards, () => live.current);
      if (woke) { x.say("Your laptop is awake"); x.refresh(); } else if (woke === false) x.say("It did not wake up. Press its power button");
    } catch (e) { x.say(e.message); }
    if (live.current) work(false);
  }
  return <Button icon="white-balance-sunny" label={busy ? "Waking it up…" : "Wake it up"} busy={busy} onPress={go} />;
}

const STEPS = { falling: ["Going to sleep…", "Please don’t touch the laptop."], calling: ["Trying to wake it…", "This can take a minute. Don’t touch the laptop."] };
export function PowerSheet({ x, close }) {
  const { tools } = x.m, [ends, plan] = useState(null), [left, tick] = useState(60), [busy, work] = useState(""), [step, setStep] = useState(""), [near, setNear] = useState(false), live = useRef(true);
  const cards = x.nap.cards || [];
  useEffect(() => {
    home(x.p).then((is) => live.current && setNear(is)).catch(() => {});
    ask(x).then((d) => {
      if (!live.current) return;
      if (d.off !== null) { tick(d.off); plan(Date.now() + d.off * 1000); }
      // Another network card means the old test no longer counts.
      if (d.wake.join() !== cards.join()) x.setNap({ cards: d.wake, ok: undefined });
    }).catch(() => {});
    return () => { live.current = false; Link?.awake?.(false).catch(() => {}); };
  }, []);
  // Someone at the laptop can call it off too, so keep asking.
  useEffect(() => {
    if (!ends) return;
    let on = true;
    const second = setInterval(() => tick(Math.max(0, Math.round((ends - Date.now()) / 1000))), 500);
    const look = setInterval(() => {
      if (Date.now() < ends - 1500) ask(x, undefined, 3000).then((d) => { if (on && d.off === null) { plan(null); x.setNap({ at: 0 }); x.say("Someone at the laptop kept it on"); } }).catch(() => {});
    }, 3000);
    return () => { on = false; clearInterval(second); clearInterval(look); };
  }, [ends]);
  const run = async (op, job) => { work(op); try { await job(); } catch (e) { x.say(e.message); } if (live.current) work(""); };
  const sleep = () => run("sleep", async () => { await ask(x, { op: "sleep" }, 8000); await x.setNap({ at: Date.now(), how: "sleep" }); x.say("Good night. The laptop is going to sleep"); close(); });
  const off = () => run("off", async () => { const d = await ask(x, { op: "off" }, 8000); await x.setNap({ at: Date.now(), how: "off" }); tick(d.off); plan(Date.now() + d.off * 1000); });
  const keep = () => run("keep", async () => { await ask(x, { op: "keep" }, 8000); await x.setNap({ at: 0 }); plan(null); x.say("The laptop stays on"); });
  const test = () => run("test", async () => {
    Link?.awake?.(true).catch(() => {});
    try {
      await x.setNap({ at: Date.now(), how: "sleep" });
      const found = await tryWaking(x.p, cards, () => live.current, (s) => live.current && setStep(s));
      if (!found) return;
      await x.setNap({ ...(found !== "silent" && { at: 0 }), ...(found !== "awake" && { ok: found === "woke" }) });
      x.say(found === "woke" ? "It works. You can wake this laptop from your phone" : found === "awake" ? "The laptop did not fall asleep, so this could not be tested" : "This laptop cannot be woken from here. Press its power button");
      x.refresh();
      if (found === "silent" && live.current) close();
    } finally {
      Link?.awake?.(false).catch(() => {});
      if (live.current) setStep("");
    }
  });
  const sure = (title, text, yes, act) => Alert.alert(title, text, [{ text: "Cancel", style: "cancel" }, { text: yes, onPress: act }]);
  if (step)
    return (
      <Sheet title={STEPS[step][0]} close={close}>
        <Txt color="#cfdedb">{STEPS[step][1]}</Txt><ActivityIndicator color={C.mint} size="large" style={{ margin: 12 }} /><Button kind="alt" label="Stop the test" onPress={close} />
      </Sheet>
    );
  if (ends)
    return (
      <Sheet title={left > 0 ? "Shutting down in " + left + " seconds" : "The laptop is shutting down"} close={close}>
        <Txt color="#cfdedb">{left > 0 ? "Open programs get the chance to close first. If one has unsaved work, Windows waits for you at the laptop." : "Harbor is back when you turn the laptop on again."}</Txt>
        {left > 0 ? <Button icon="close" label="Cancel, keep it on" busy={busy === "keep"} onPress={keep} /> : <Button label="Done" onPress={close} />}
      </Sheet>
    );
  const known = x.nap.ok, call = near && cards.length > 0 && tools.includes("sleep");
  return (
    <Sheet title="Laptop power" close={close}>
      <List style={{ backgroundColor: C.bar }}>
        {tools.includes("sleep") && <Row icon="weather-night" tint={C.violet} title="Sleep" sub={known ? "You can wake it from this phone at home" : "Files are out of reach until someone wakes it"} onPress={busy ? undefined : () => sure("Put the laptop to sleep?", known ? "Harbor is out of reach until you wake it." : "Harbor is out of reach until someone wakes the laptop with a key or its power button.", "Sleep", sleep)} />}
        <Row icon="power" tint={C.coral} title="Shut down" sub="You have 60 seconds to cancel" onPress={busy ? undefined : () => sure("Shut the laptop down?", "Harbor and your apps go offline until someone turns the laptop on by hand.", "Shut down", off)} />
        {call && !known && <Row bare icon="white-balance-sunny" tint={C.sand} title={known === false ? "Waking from here did not work" : "Can this phone wake it?"} sub={known === false ? "Tap to test again, for example while it is plugged in" : "Test it once. Takes about two minutes"}
          onPress={busy ? undefined : () => sure("Test waking the laptop?", "It goes to sleep, then your phone tries to wake it. Save open work and don’t touch it meanwhile. If nothing happens after two minutes, press its power button.", "Start", test)} />}
      </List>
      <Note>Save open work on the laptop first.</Note>
      <Button kind="alt" label="Cancel" onPress={close} />
    </Sheet>
  );
}
