// This phone's own choices, and the list of connected laptops.
import React, { useState } from "react";
import { Alert, View } from "react-native";
import * as Store from "expo-secure-store";
import { place } from "./link";
import { pauseEverywhere, pushToken } from "./controls";
import { enableOutages } from "./outages";
import { Button, C, Card, Field, List, Note, Row, Screen, Section, Sheet, Toggle, Txt } from "./ui";

const { current, ordered } = require("./status");
const version = require("expo-constants").default.expoConfig?.version;

export function Settings({ x, back }) {
  const { p, m, status } = x, [sheet, open] = useState(""), [observer, setObserver] = useState(p.observer || "");
  async function outages() {
    try {
      if (!p.outages) await enableOutages();
      await Store.deleteItemAsync("reach." + p.id);
      await x.change({ outages: !p.outages });
      x.say(p.outages ? "Offline alerts are off" : "You will hear if the laptop goes offline");
    } catch (e) { Alert.alert("Offline alerts", e.message); }
  }
  async function alerts(push, quiet) {
    try {
      if (await x.send("alerts", null, { push: push ? await pushToken() : "", profile: p.id, quiet }, push ? (quiet ? "Quiet from 22:00 to 07:00" : "Alerts are on") : "Alerts are off")) await x.change({ alerts: push, quiet: push && quiet });
    } catch (e) { Alert.alert("Laptop alerts", e.message); }
  }
  const choice = (op, title, sub) => typeof status?.[op + "Enabled"] === "boolean" && <Toggle title={title} sub={sub} on={status[op + "Enabled"]} disabled={x.busy} onPress={() => x.send(op, null, { enabled: !status[op + "Enabled"] }, status[op + "Enabled"] ? "Turned off" : "Turned on")} />;
  const away = p.pin && place(p) === "Away from home", url = observer.trim();
  return (
    <Screen title="Settings" edge={x.edge} back={back}>
      <List>
        <Row icon="laptop" title={x.name} sub="Rename it, or connect another one" onPress={() => x.open("servers")} />
        <Row icon="earth" tint={C.blue} title="Use away from home" sub={!p.pin ? "On, through Tailscale" : m?.away ? (away ? "In use right now" : "Ready") : "Off. Turn it on once on the laptop, in Devices"} onPress={() => open("away")} />
        <Row icon="fingerprint" tint={C.violet} title="App lock" sub="Always on. Uses your fingerprint or phone PIN" />
      </List>
      <Section>Tell me when</Section>
      <List>
        <Toggle title="The laptop goes offline" sub="Can take 45 minutes when this app is closed" on={!!p.outages} onPress={outages} />
        {p.outages && <Row bare icon="eye-outline" title="Second check" sub={p.observer ? "On" : "Optional, for a status page on another device"} onPress={() => open("observer")} />}
        {status && <Toggle title="Something needs me" sub="Alerts from the laptop as they happen" on={!!p.alerts} disabled={x.busy} onPress={() => alerts(!p.alerts, false)} />}
        {status && p.alerts && <Toggle title="Quiet at night" sub="No alerts from 22:00 to 07:00, laptop time" on={!!p.quiet} disabled={x.busy} onPress={() => alerts(true, !p.quiet)} />}
        {p.alerts && p.quiet && choice("critical", "Except when it is urgent", "Heat, disk and backup problems still come through")}
        {choice("digest", "Morning summary", p.alerts ? "Once a day after 08:00, laptop time" : "Turn on alerts to get it as a message")}
        {choice("weekly", "Weekly summary", p.alerts ? "Mondays after 08:00" : "Turn on alerts to get it as a message")}
      </List>
      {status?.digest && <Card><Txt b>Today so far</Txt><Note>{status.digest.waiting} jobs waiting · {status.digest.risks} open alerts</Note>{status.digest.days.slice(0, 2).map((d) => <Note key={d.date}>{d.date}: {d.recovered || 0} fixed, {d.manual || 0} by you, {d.deferred || 0} moved to later{d.overdue ? ", backup overdue" : ""}</Note>)}</Card>}
      <Button kind="bad" icon="link-variant-off" label="Disconnect this phone" onPress={() => Alert.alert("Disconnect from " + x.name + "?", "Photo backup and controls stop on this phone. Everything already saved stays on the laptop.", [{ text: "Cancel", style: "cancel" }, { text: "Disconnect", style: "destructive", onPress: () => x.forget(p) }])} />
      <Note style={{ textAlign: "center" }}>Harbor {version}</Note>
      {sheet === "away" && <Sheet title="Use away from home" close={() => open("")}><Txt color="#cfdedb">{!p.pin || m?.away ? "Harbor switches between home Wi-Fi and the internet by itself. Nothing to do here." : "On the laptop, open Devices and choose Use it away from home. It needs a free Tailscale account on the laptop, nothing on this phone. This phone learns it by itself the next time it is at home."}</Txt><Note>Now: {place(p)}</Note><Button label="Done" onPress={() => open("")} /></Sheet>}
      {sheet === "observer" && (
        <Sheet title="Second check" close={() => open("")}>
          <Txt color="#cfdedb">A status file on another device tells apart “the laptop is off” and “my phone has no connection”. Leave it empty to turn it off.</Txt>
          <Field value={observer} onChangeText={setObserver} accessibilityLabel="Status file address" autoCapitalize="none" autoCorrect={false} keyboardType="url" placeholder="https://monitor.example/home.json" maxLength={256} />
          <Button label="Save" onPress={async () => {
            if (url && !/^https:\/\/[a-z0-9.-]+(:[0-9]+)?\/[a-z0-9._/-]+\.json$/i.test(url)) return Alert.alert("Enter an https address ending in .json");
            await x.change({ observer: url }); open(""); x.say(url ? "Second check is on" : "Second check is off");
          }} />
        </Sheet>
      )}
    </Screen>
  );
}

export function Servers({ x, back }) {
  const [name, rename] = useState(x.p.name || ""), many = x.profiles.length > 1, fresh = x.profiles.filter((p) => current(x.results[p.id]));
  const running = fresh.filter((p) => { const a = x.results[p.id].m.attention; return a && !a.paused; });
  return (
    <Screen title={many ? "Your laptops" : "Your laptop"} edge={x.edge} back={back} refresh={x.pull}>
      <List>
        {ordered(x.profiles, x.results).map(({ profile: p, rank, label }) => (
          <Row key={p.id} icon="laptop" tint={rank === 4 ? C.sea : C.coral} title={p.name || x.results[p.id]?.m?.host || p.url} sub={(label === "Online" ? "Everything is fine" : label) + (p.id === x.p.id && many ? " · showing now" : "")} onPress={many ? () => { x.choose(p.id); back(); } : undefined} />
        ))}
      </List>
      {many && running.length > 0 && (
        <Button kind="alt" icon="pause" label="Pause automation everywhere" onPress={() => Alert.alert("Pause all automation?", running.map((p) => p.name || p.url).join("\n") + "\n\nAlerts keep working.", [{ text: "Cancel", style: "cancel" }, { text: "Pause", style: "destructive", onPress: async () => {
          const failed = await pauseEverywhere(running);
          if (failed.length) Alert.alert("Not paused everywhere", "Could not confirm:\n" + failed.join("\n")); else x.say("Automation is paused everywhere");
          x.refresh();
        } }])} />
      )}
      <Section>Name</Section>
      <Field value={name} onChangeText={rename} maxLength={40} placeholder={x.m?.host || "My laptop"} accessibilityLabel="Laptop name" />
      <Button kind="alt" label="Save name" disabled={name.trim() === (x.p.name || "")} onPress={async () => { await x.change({ name: name.trim() }); x.say("Saved"); }} />
      <View style={{ height: 6 }} />
      <Button icon="qrcode-scan" label="Connect another laptop" onPress={x.scan} />
    </Screen>
  );
}
