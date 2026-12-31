// One glance: is everything fine, and if not, what to do.
import React, { useState } from "react";
import { Alert, Pressable, RefreshControl, ScrollView, View } from "react-native";
import { Bar, Button, Shade, C, Card, Icon, List, Note, Pair, Row, Section, Tile, Txt, when } from "./ui";
import { Scene } from "./scene";
import { AskSheet, useAsk } from "./welcome";
import { AppTile, appState, title } from "./manage";
import { place } from "./link";
import { WakeButton, canClip } from "./remote";

const { AWAY } = require("./route");
const gb = (n) => Math.round(n / 1073741824) + " GB";

export function problems(x) {
  const { m, status } = x, list = [];
  if (!m || x.stale) return list;
  for (const s of m.services || [])
    if (s.status !== "Online" && s.status !== "Awaiting check") list.push({ key: "s" + s.name, icon: "alert-circle-outline", title: s.name + " needs you", text: s.status });
  if (m.disk >= 90) list.push({ key: "disk", icon: "database-outline", title: "The disk is almost full", text: gb(m.capacity - m.taken) + " left. Delete or move files on the laptop." });
  for (const [id, v] of Object.entries(status?.incidents || {}))
    if (!v.ack) list.push({ key: id, incident: id, icon: "bell-ring-outline", title: v.text, app: (status.projects || []).find((a) => "app-" + a.name === id) });
  // An app that just stopped has no alert yet. Home must not call that fine.
  for (const a of status?.projects || [])
    if (a.status === "Needs attention" && !list.some((i) => i.app?.name === a.name) && !status.incidents?.["app-" + a.name])
      list.push({ key: "a" + a.name, icon: "alert-circle-outline", title: title(a.name) + " is not running", text: "Your files are not affected.", look: a.name });
  for (const w of status?.autonomy?.pending || [])
    if (w.kind !== "update") list.push({ key: "p" + (w.id || w.kind), pending: w, icon: "hand-back-right-outline", title: w.title, text: w.text });
  return list;
}

function Problem({ item, x }) {
  const confirm = (text, extra) => Alert.alert(text, x.name, [{ text: "Cancel", style: "cancel" }, { text: "Yes", onPress: () => x.send("autonomy", null, extra, "Done") }]);
  return (
    <Card style={{ gap: 14 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
        <Tile icon={item.icon} tint={C.coral} />
        <View style={{ flex: 1 }}><Txt b>{item.title}</Txt>{!!item.text && <Note>{item.text}</Note>}</View>
      </View>
      {item.incident && (
        <Pair>
          {item.app ? <Button kind="warn" label="Look at the app" onPress={() => x.openApp(item.app.name)} /> : <Button kind="alt" label="Not useful" busy={x.busy} onPress={() => x.send("ack", null, { incident: item.incident, unnecessary: true }, "Thanks, noted")} />}
          <Button kind="alt" label="Got it" busy={x.busy} onPress={() => x.send("ack", null, { incident: item.incident }, "Marked as seen")} />
        </Pair>
      )}
      {item.look && <Button kind="warn" label="Look at the app" onPress={() => x.openApp(item.look)} />}
      {item.pending && (
        <Button kind="warn" busy={x.busy} label={item.pending.kind === "guard" ? "These changes are mine" : "Allow"}
          onPress={() => item.pending.kind === "guard" ? confirm("Were these file changes yours?", { action: "reviewed" }) : confirm(item.pending.title + "?", { action: "allow", id: item.pending.id })} />
      )}
    </Card>
  );
}

export function PhotoCard({ x, press = () => x.go("photos") }) {
  const { backup: b } = x, done = b.saved ?? (b.now.count || 0), all = b.mine;
  const complete = b.now.done || (all && done >= all);
  const line = !b.on ? "Photo backup is off" : b.problem ? "Photo backup needs a look" : b.waiting || (complete ? "Photos are saved" : "Backing up photos");
  return (
    <Card onPress={press} style={{ gap: 11 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
        <Tile icon="image-multiple" tint={C.coral} />
        <View style={{ flex: 1 }}><Txt b>{line}</Txt><Note>{!b.on ? "Tap to keep them safe on your laptop" : done.toLocaleString() + " on the laptop"}</Note></View>
        <Icon name="chevron-right" color={C.mute} />
      </View>
      {b.on && !!all && <Bar part={complete ? 100 : (100 * done) / all} />}
    </Card>
  );
}

function Trouble({ x }) {
  const { error } = x.result || {};
  if (error === "Pair again")
    return (<><Card><Txt>This laptop no longer knows this phone. Scan a new code from Devices, then Pair phone. Your saved photos are still there.</Txt></Card><Button label="Scan a new code" icon="qrcode-scan" onPress={x.scan} /></>);
  if (x.nap.at)
    return (
      <>
        <Card><Txt>{x.nap.how === "off" ? "You shut the laptop down from this phone. Turn it on by hand to use Harbor again." : "You put the laptop to sleep from this phone. " + (x.nap.ok ? "At home you can wake it from here." : "Press a key or its power button to wake it.")}</Txt></Card>
        <WakeButton x={x} />
        <Button label="Try again" icon="refresh" kind="alt" busy={x.loading} onPress={x.refresh} />
      </>
    );
  const steps = error === AWAY
    ? [["wifi", "Your phone is not on your home Wi-Fi"], ["earth", "To use Harbor anywhere, open Devices on the laptop once and choose Use it away from home"]]
    : [["power", "Check that the laptop is on and awake"], ["wifi", "Check that both are on your home Wi-Fi"], ["play", "On the laptop, open Harbor and press Start my server"]];
  return (
    <>
      <Card><Txt b>What to try</Txt><View style={{ marginTop: 6 }}>{steps.map(([icon, text]) => <Row key={text} bare icon={icon} tint={C.ink} title={text} />)}</View></Card>
      <Button label="Try again" icon="refresh" busy={x.loading} onPress={async () => { await x.refresh(); }} />
      <Note style={{ textAlign: "center" }}>Your photos stay on this phone. Backup continues when the laptop is back.</Note>
    </>
  );
}

export function Home({ x }) {
  const { m, stale, result, status, edge } = x, asking = useAsk(x), [low, setLow] = useState(false);
  const error = result?.error, down = !!error || (m && stale), list = problems(x), quiet = !m && !error;
  const alerts = !list.length && !stale && m?.attention?.alerts, apps = status?.projects || [];
  const line = quiet ? "Looking for your laptop" : error === "Pair again" ? "This phone was disconnected" : error === AWAY ? "You are away from home"
    : down && x.nap.at ? (x.nap.how === "off" ? "You turned your laptop off" : "Your laptop is resting") : down ? "Can’t reach your laptop" : list.length ? (list.length === 1 ? (list[0].title.length < 34 ? list[0].title : "One thing needs you") : list.length + " things need you")
      : alerts ? (alerts === 1 ? "One thing needs a look" : alerts + " things need a look") : "Everything is fine";
  const how = quiet ? "One moment" : error === "Pair again" ? "Scan a new code to connect again" : down ? (result?.time ? "Last seen " + when(result.time / 1000).replace("Today", "today") : "Harbor keeps checking") : place(x.p) + (m.attention?.paused ? " · automation paused" : " · updated just now");
  const battery = m?.battery;
  return (
    <>
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingBottom: 28 }} scrollEventThrottle={64} onScroll={(e) => setLow(e.nativeEvent.contentOffset.y > 24)}
      refreshControl={<RefreshControl refreshing={x.loading && !!m} onRefresh={x.refresh} tintColor={C.mint} progressViewOffset={edge.top} />}>
      <Scene mood={quiet || down ? "off" : list.length || alerts ? "need" : "fine"} full={m?.disk} top={edge.top}>
        <View style={{ position: "absolute", left: 20, right: 12, top: edge.top + 4 }}>
          <View style={{ flexDirection: "row", alignItems: "center" }}>
            <Pressable accessibilityRole="button" accessibilityHint="Switch or rename laptops" onPress={() => x.open("servers")} style={{ flex: 1, flexDirection: "row", alignItems: "center", gap: 8, minHeight: 44 }}>
              <Icon name="laptop" size={20} /><Txt b numberOfLines={1} style={{ flexShrink: 1 }}>{x.name}</Txt>
              {x.profiles.length > 1 && <Icon name="chevron-down" size={18} />}
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel="Settings" onPress={() => x.open("settings")} style={{ width: 48, height: 48, alignItems: "center", justifyContent: "center" }}><Icon name="cog-outline" /></Pressable>
          </View>
          <Txt b size={29} accessibilityRole="header" accessibilityLiveRegion="polite" style={{ marginRight: 8 }}>{line}</Txt>
          <Txt size={14}>{how}</Txt>
        </View>
      </Scene>
      <View style={{ paddingHorizontal: 16, gap: 14, marginTop: -34 }}>
        {down ? <Trouble x={x} /> : m && (
          <>
            {list.map((item) => <Problem key={item.key} item={item} x={x} />)}
            {!x.trusted || (!x.own && m.own === false) ? (
              <Card onPress={asking.ask} style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
                <Tile icon="lock" /><View style={{ flex: 1 }}><Txt b>Is this your own phone?</Txt><Note>{x.family ? "Then it can also back up photos and use files." : "Ask for access to photos, files and controls."}</Note></View><Icon name="chevron-right" color={C.mute} />
              </Card>
            ) : null}
            {x.trusted && <PhotoCard x={x} />}
            {!x.trusted && x.family && <Card style={{ paddingVertical: 4 }}><Row icon="account-group" tint={C.pink} title="Family album" sub="Photos everyone in the family can see" onPress={() => x.go("photos")} /></Card>}
            {x.own && (
              <>
                <Pair><Button kind="alt" icon="upload" label="Send a file" onPress={() => x.go("share", "send")} /><Button kind="alt" icon="message-text-outline" label="Send text" onPress={() => x.go("share", "text")} /></Pair>
                {m.tools?.includes("media") && <Pair><Button kind="alt" icon="play-pause" label="Remote" onPress={() => x.open("remote")} />{canClip && <Button kind="alt" icon="clipboard-text-outline" label="Clipboard" onPress={x.openClip} />}</Pair>}
                <Button kind="alt" icon="folder-outline" label="Open my laptop’s files" onPress={() => x.open("files")} />
              </>
            )}
            {apps.length > 0 && (
              <>
                <Section>Your apps</Section>
                <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
                  {apps.map((a) => (
                    <Card key={a.name} onPress={() => x.openApp(a.name)} label={title(a.name) + ", " + appState(a)} style={{ width: "31%", flexGrow: 1, maxWidth: "48%", alignItems: "center", paddingHorizontal: 6, gap: 6 }}>
                      <AppTile name={a.name} /><Txt b size={13.5} numberOfLines={1}>{title(a.name)}</Txt>
                      <Txt size={12.5} color={a.status === "Running" ? C.mint : C.sand}>{appState(a)}</Txt>
                    </Card>
                  ))}
                </View>
              </>
            )}
            <Section>Laptop</Section>
            <List>
              <Meter name="Storage" value={gb(m.capacity - m.taken) + " free"} part={m.disk} />
              <Meter name="Memory" value={Math.round(m.ram) + "% used"} part={m.ram} />
              <Meter name="Processor" value={(m.cpu < 20 ? "Resting, " : m.cpu < 70 ? "Working, " : "Busy, ") + Math.round(m.cpu) + "%"} part={m.cpu} />
              {m.gpu != null && <Meter name="Graphics" value={Math.round(m.gpu) + "%" + (m.gpu_status === "stale" ? " · Last reading" : "")} part={m.gpu} />}
              {battery && <Row bare icon={battery.plugged ? "battery-charging" : battery.percent < 25 ? "battery-low" : "battery"} tint={!battery.plugged && battery.percent < 25 ? C.sand : C.mint} title={"Battery " + Math.round(battery.percent) + "%"} sub={battery.plugged ? "Plugged in" : "Running on battery"} />}
              <Row bare icon="clock-outline" title={"On for " + (m.uptime < 172800 ? Math.floor(m.uptime / 3600) + " hours" : Math.floor(m.uptime / 86400) + " days")} sub={m.temp ? Math.round(m.temp) + "°C" : null} />
              <Row bare icon="shield-check-outline" title="Laptop backup" sub={(m.backup?.status || "Not configured") + (m.backup?.verified ? " · checked " + when(m.backup.verified) : "")} />
            </List>
            {status?.autonomy?.timeline?.length > 0 && (
              <>
                <Section>Lately</Section>
                <List>
                  {status.autonomy.timeline.slice(0, 3).map((t, i) => <Row key={i} bare icon="wrench-outline" title={t.title} sub={when(t.at)} />)}
                  <Row bare icon="history" title="See everything Harbor did" onPress={() => x.open("activity")} />
                </List>
              </>
            )}
          </>
        )}
      </View>
      <AskSheet x={x} asking={asking} />
    </ScrollView>
    {low && <Shade edge={edge} />}
    </>
  );
}
const Meter = ({ name, value, part }) => (
  <View accessible accessibilityLabel={name + ", " + value} style={{ paddingVertical: 12, gap: 9 }}>
    <View style={{ flexDirection: "row", justifyContent: "space-between" }}><Txt b>{name}</Txt><Note>{value}</Note></View>
    <Bar part={part} high={part >= 90} />
  </View>
);
