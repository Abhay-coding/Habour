// Apps, the laptop itself and what Harbor does alone. Anything that stops something asks first.
import React, { useState } from "react";
import { Alert, Pressable, ScrollView, View } from "react-native";
import { Button, C, Card, Field, Icon, List, Note, Pair, Row, Screen, Section, Sheet, Tile, Toggle, Txt, when } from "./ui";
import { request } from "./uploads";
import { Locked } from "./welcome";
import { PowerSheet, WakeButton } from "./remote";

const KNOWN = [
  [/jellyfin|plex|emby|kodi/i, "movie-open-outline", C.violet, "Films and shows"],
  [/nextcloud|owncloud|seafile/i, "cloud-outline", C.blue, "Files and calendar"],
  [/immich|photoprism|photo/i, "image-multiple-outline", C.pink, "Photo library"],
  [/navidrome|music|airsonic/i, "music-note-outline", C.coral, "Music"],
  [/postgres|mysql|maria|redis|mongo|sql/i, "database-outline", C.sea, "Database"],
  [/nginx|caddy|traefik|web/i, "web", C.sea, "Web"],
];
const known = (name) => KNOWN.find(([test]) => test.test(name)) || [null, "application-outline", C.sea, "App"];
export const title = (name) => name.charAt(0).toUpperCase() + name.slice(1).replace(/[-_]/g, " ");
export const appState = (a) => (a.status === "Running" ? "Running" : a.containers.some((c) => c.state === "paused") ? "Paused" : a.status);
export const AppTile = ({ name }) => <Tile icon={known(name)[1]} tint={known(name)[2]} />;
const allowed = (state) => (state === "running" ? ["restart", "stop"] : state === "paused" ? ["unpause"] : ["start"]);

export function AppSheet({ x, name, close }) {
  const app = (x.status?.projects || []).find((a) => a.name === name), [log, setLog] = useState(null), [parts, show] = useState(false);
  if (!app) return <Sheet title={title(name)} close={close}><Note>This app is no longer on the laptop.</Note></Sheet>;
  const up = app.containers.some((c) => c.state === "running"), label = title(name), why = x.status.incidents?.["app-" + name];
  // One app can have several parts. Each is changed on its own, and the first failure stops.
  async function all(op, done) {
    const list = app.containers.filter((c) => allowed(c.state).includes(op) || (op === "start" && c.state === "paused"));
    for (const c of list) if (!(await x.send(c.state === "paused" && op === "start" ? "unpause" : op, c, {}, ""))) return;
    x.say(done);
  }
  const stop = (op, text, act) => Alert.alert(text, "Nobody can use it until you start it again. Nothing is deleted.", [{ text: "Keep it running", style: "cancel" }, { text: op, style: "destructive", onPress: act }]);
  const read = async (c) => { const r = await x.send("logs", c, {}, ""); if (r) setLog({ name: c.name, text: r.output || "The log is empty." }); };
  if (log)
    return (
      <Sheet title={"Log · " + log.name} close={() => setLog(null)}>
        <ScrollView horizontal style={{ backgroundColor: C.bar, borderRadius: 14 }} contentContainerStyle={{ padding: 12 }}><Txt selectable size={12.5} style={{ fontFamily: "monospace" }}>{log.text.slice(-12000)}</Txt></ScrollView>
        <Button label="Back" kind="alt" onPress={() => setLog(null)} />
      </Sheet>
    );
  return (
    <Sheet close={close}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
        <AppTile name={name} />
        <View style={{ flex: 1 }}><Txt b size={22} accessibilityRole="header">{label}</Txt><Txt color={app.status === "Running" ? C.mint : C.sand}>{app.status === "Running" ? "Running well" : appState(app)}</Txt></View>
      </View>
      {why && app.status !== "Running" && <Card style={{ backgroundColor: C.bar }}><Txt b>What happened</Txt><Note>{why.text}</Note></Card>}
      {!app.containers.length ? <Note>Open Apps on the laptop to set this one up again.</Note> : up ? (
        <>
          <Pair>
            <Button kind="alt" icon="restart" label="Restart" busy={x.busy} onPress={() => all("restart", label + " restarted")} />
            <Button kind="bad" icon="stop" label="Stop" busy={x.busy} onPress={() => stop("Stop", "Stop " + label + "?", () => all("stop", label + " stopped"))} />
          </Pair>
          {app.status !== "Running" && app.containers.some((c) => c.state !== "running") && <Button icon="play" label="Start the stopped parts" busy={x.busy} onPress={() => all("start", label + " is starting")} />}
        </>
      ) : <Button icon="play" label="Start again" busy={x.busy} onPress={() => all("start", label + " is starting")} />}
      {app.containers.length > 0 && <Button kind="alt" icon="tune-variant" label={parts ? "Hide details" : "Details and logs"} onPress={() => show(!parts)} />}
      {parts && app.containers.map((c) => (
        <Card key={c.id} style={{ backgroundColor: C.bar, gap: 10 }}>
          <View><Txt b>{c.name}</Txt><Note>{c.status || c.state}</Note></View>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {x.trusted && <Small label="Log" onPress={() => read(c)} busy={x.busy} />}
            {(c.state === "running" ? ["restart", "pause", "stop"] : allowed(c.state)).map((op) => (
              <Small key={op} label={{ unpause: "Resume" }[op] || title(op)} busy={x.busy}
                onPress={() => (["stop", "pause"].includes(op) ? stop(title(op), title(op) + " " + c.name + "?", () => x.send(op, c, {}, "Done")) : x.send(op, c, {}, "Done"))} />
            ))}
          </View>
        </Card>
      ))}
    </Sheet>
  );
}
const Small = ({ label, onPress, busy }) => <Button label={label} kind="alt" disabled={busy} onPress={onPress} style={{ minHeight: 44, paddingHorizontal: 16 }} />;

function Restart({ x, close }) {
  const [password, set] = useState("");
  return (
    <Sheet title="Restart the laptop?" close={close}>
      <Txt color="#cfdedb">Everything goes offline for a few minutes. Save open work on the laptop first.</Txt>
      <Field secureTextEntry autoCapitalize="none" autoCorrect={false} value={password} onChangeText={set} placeholder="Owner password" accessibilityLabel="Owner password" />
      <Button kind="bad" label="Restart laptop" busy={x.busy} disabled={!password} onPress={async () => { const ok = await x.send("reboot", null, { password }, "The laptop is restarting"); set(""); if (ok) close(); }} />
      <Button kind="alt" label="Cancel" onPress={close} />
    </Sheet>
  );
}

export function ControlTab({ x }) {
  const { status, m, stale } = x, [restart, ask] = useState(false), [busy, work] = useState(""), [power, setPower] = useState(false);
  const apps = status?.projects || [], a = status?.autonomy, repair = a?.switches.find((s) => s.key === "care"), tools = m?.tools || [];
  if (m && !m.control) return <Screen title="Control" edge={x.edge}><Locked x={x} what="Starting and stopping apps needs a yes on the laptop first." /></Screen>;
  async function laptop(op, done) {
    work(op);
    try { await request(x.p, "laptop", { op }, 15000); x.say(done); } catch (e) { x.say(e.message); }
    work("");
  }
  const jobs = (status?.compute?.jobs || []).filter((j) => j.approved && !["Failed", "Cancelled", "Ready"].includes(j.state));
  const hold = (scope, paused, name, note) => (
    <Toggle title={name} sub={note} on={!paused} disabled={x.busy} onPress={() => paused ? x.send("hold", null, { scope, enabled: false }, name + " resumed")
      : Alert.alert("Pause " + name.toLowerCase() + "?", note, [{ text: "Cancel", style: "cancel" }, { text: "Pause", onPress: () => x.send("hold", null, { scope, enabled: true }, name + " paused") }])} />
  );
  return (
    <Screen title="Control" edge={x.edge} refresh={x.pull}>
      {stale && <Card style={{ paddingVertical: 4 }}><Row bare icon="sleep" tint={C.sand} title="The laptop is not reachable" sub="These come back by themselves." /></Card>}
      {stale && !!x.nap.at && <WakeButton x={x} />}
      {!stale && !status && <Note>{x.trouble || "Loading…"}</Note>}
      {!stale && x.own && tools.includes("media") && (
        <>
          <Section>Remotes</Section>
          <Pair>
            {[["Films and music", "play-pause", C.pink, "remote"], ["Slides", "presentation", C.blue, "slides"]].map(([label, icon, tint, name]) => (
              <Card key={name} label={label} onPress={() => x.open(name)} style={{ minHeight: 112, backgroundColor: tint, justifyContent: "space-between" }}>
                <Icon name={icon} size={34} color="#fff" /><Txt b color="#fff">{label}</Txt>
              </Card>
            ))}
          </Pair>
        </>
      )}
      {status && !stale && (
        <>
          {(x.trusted || status.power) && <Section>Laptop</Section>}
          {(x.trusted || status.power) && (
            <List>
              {x.own && tools.includes("off") && <Row icon="power" tint={C.coral} title={tools.includes("sleep") ? "Sleep, shut down or wake" : "Shut down"} sub="On now" onPress={() => setPower(true)} />}
              {x.own && tools.includes("ring") && <Row icon="volume-high" tint={C.blue} title="Find my laptop" sub={busy === "ring" ? "Asking it to play a sound…" : "Plays a sound, even when it is locked"} onPress={() => !busy && laptop("ring", "The laptop is playing a sound")} />}
              {x.own && tools.includes("lock") && <Row icon="lock" tint={C.violet} title="Lock my laptop" sub="Harbor keeps running" onPress={() => Alert.alert("Lock the laptop’s screen?", "Open apps and Harbor keep running. Unlock it with your Windows PIN or password.", [{ text: "Cancel", style: "cancel" }, { text: "Lock", onPress: () => laptop("lock", "The laptop is locked") }])} />}
              {status.power && <Row icon="restart" tint={C.coral} title="Restart laptop" sub="Asks for the owner password" onPress={() => ask(true)} />}
              {x.trusted && hold("sharing", status.sharingPaused, "File sharing", "Links, transfers and photo backup through Harbor")}
              {x.trusted && hold("compute", status.focus, "Background jobs", "Pause them when you need the laptop’s full speed")}
            </List>
          )}
          <Section>Apps</Section>
          {apps.length ? (
            <List>
              {apps.map((app) => (
                <Row key={app.name} icon={known(app.name)[1]} tint={known(app.name)[2]} title={title(app.name)} sub={app.status === "Running" ? known(app.name)[3] : appState(app)} subColor={app.status === "Running" ? C.mute : C.sand} onPress={() => x.openApp(app.name)}
                  right={<View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}><Icon name={app.status === "Running" ? "check-circle" : "alert-circle-outline"} size={20} color={app.status === "Running" ? C.mint : C.sand} /><Icon name="chevron-right" color={C.mute} /></View>} />
              ))}
            </List>
          ) : <Card style={{ paddingVertical: 4 }}><Row bare icon="application-outline" title={status.online ? "No apps yet" : "Docker is not running"} sub={status.online ? "Add one on the laptop, in Apps." : "Apps need Docker on the laptop. Everything else works without it."} /></Card>}
          {(x.own || a) && <Section>Looking after itself</Section>}
          {a && (
            <List>
              {repair && <Toggle title="Fix problems by itself" sub={a.paused ? "Paused with the rest of automation" : "Restarts apps and work that got stuck"} on={repair.on && !a.paused} disabled={x.busy || !!a.paused} onPress={() => x.send("autonomy", null, { action: "switch", key: "care", enabled: !repair.on }, repair.on ? "Harbor only tells you about problems now" : "Harbor fixes problems again")} />}
              <Row bare icon="robot-outline" title="All automation" sub={a.paused ? "Paused" : "On watch · " + a.resolved + " fixed for you"} onPress={() => x.open("auto")} />
              <Row bare icon="history" title="What Harbor did" sub="Repairs, backups and summaries" onPress={() => x.open("activity")} />
            </List>
          )}
          {jobs.length > 0 && <Section>Working on</Section>}
          {jobs.map((j) => (
            <Card key={j.id} style={{ gap: 10 }}>
              <View><Txt b>{title(j.kind)}</Txt><Note>{[j.state, j.reason].filter(Boolean).join(" · ")}</Note></View>
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                {[j.state === "Paused" ? "resume" : "pause", "prioritize", "cancel"].map((action) => (
                  <Small key={action} label={{ prioritize: "Do first" }[action] || title(action)} busy={x.busy} onPress={() => action === "cancel" ? Alert.alert("Cancel this job?", title(j.kind), [{ text: "Keep it", style: "cancel" }, { text: "Cancel job", style: "destructive", onPress: () => x.send("job", j, { action }, "Cancelled") }]) : x.send("job", j, { action }, "Done")} />
                ))}
              </View>
            </Card>
          ))}
        </>
      )}
      {power && !!m && <PowerSheet x={x} close={() => setPower(false)} />}
      {restart && <Restart x={x} close={() => ask(false)} />}
    </Screen>
  );
}

export function Automation({ x, back }) {
  const a = x.status?.autonomy;
  if (!a) return <Screen title="Automation" edge={x.edge} back={back}><Note>{x.stale ? "The laptop is not reachable right now." : "This phone cannot change automation."}</Note></Screen>;
  const go = (extra, done) => x.send("autonomy", null, extra, done);
  const ask = (text, note, extra, done) => Alert.alert(text, note, [{ text: "Cancel", style: "cancel" }, { text: "Yes", onPress: () => go(extra, done) }]);
  const next = a.schedule.filter((i) => i.on).slice(0, 4), u = a.update, ready = u.available && !u.blocked && !u.support && u.available;
  return (
    <Screen title="Automation" edge={x.edge} back={back} refresh={x.pull}>
      <Card style={{ gap: 12 }}>
        <Row bare icon={a.paused ? "pause" : "shield-check-outline"} tint={a.paused ? C.sand : C.mint} title={a.paused ? "Automation is paused" : "Harbor is on watch"} sub={a.resolved + " fixed for you · " + a.prevented + " avoided"} />
        <Button kind={a.paused ? "main" : "alt"} busy={x.busy} label={a.paused ? "Resume automation" : "Pause all automation"} onPress={() => a.paused ? ask("Resume automation?", x.name, { action: "pause", enabled: false }, "Automation resumed") : go({ action: "pause", enabled: true }, "Automation paused. Alerts keep working")} />
      </Card>
      {ready && <Card style={{ gap: 12 }}><Row bare icon="autorenew" title={"Harbor " + ready.version + " is ready"} sub="Installs when the laptop is idle. Needs the scheduled or automatic update setting." /><Button label="Install when idle" busy={x.busy} onPress={() => ask("Install Harbor " + ready.version + "?", x.name, { action: "approve", sha256: ready.sha256 }, "It installs when the laptop is idle")} /></Card>}
      <Section>What it may do</Section>
      <List>{a.switches.map((s) => <Toggle key={s.key} title={s.label} sub={s.text} on={s.on} disabled={x.busy} onPress={() => go({ action: "switch", key: s.key, enabled: !s.on }, s.label + (s.on ? " is off" : " is on"))} />)}
        {a.profiles && <Toggle title="Learn my routine" sub="Stays on the laptop" on={!a.learningPaused} disabled={x.busy} onPress={() => go({ action: "learning", enabled: !!a.learningPaused }, a.learningPaused ? "Learning resumed" : "Learning paused")} />}</List>
      {a.profiles && (<><Section>Power</Section><List>{a.profiles.map((i) => <Row key={i.key} title={i.label} onPress={() => i.key !== a.profile && ask("Use " + i.label + "?", x.name, { action: "profile", value: i.key }, i.label + " is on")} right={<Icon name={i.key === a.profile ? "check-circle" : "chevron-right"} color={i.key === a.profile ? C.mint : C.mute} />} />)}</List></>)}
      {next.length > 0 && (<><Section>Coming up</Section><List>{next.map((i) => <Row key={i.name} bare icon="clock-outline" title={i.name} sub={i.due ? new Date(i.due * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" }) : i.status} />)}</List></>)}
    </Screen>
  );
}

const energy = (wh) => (wh == null ? "Not enough data" : wh >= 1000 ? (wh / 1000).toFixed(1) + " kWh" : Math.round(wh) + " Wh");
export function Activity({ x, back }) {
  const { status } = x, a = status?.autonomy, [days, choose] = useState(7);
  const rows = status?.summaries || [], r = rows.find((i) => i.days === days), seen = Object.entries(status?.incidents || {});
  const score = (v) => (v == null ? "Learning" : v + " of 100");
  return (
    <Screen title="What Harbor did" edge={x.edge} back={back} refresh={x.pull}>
      {!status && <Note>{x.stale ? "The laptop is not reachable right now." : "Nothing to show for this phone."}</Note>}
      {r && (
        <Card style={{ gap: 6 }}>
          <View style={{ flexDirection: "row", gap: 6, marginBottom: 6 }}>
            {rows.map((i) => (
              <Pressable key={i.days} accessibilityRole="button" accessibilityState={{ selected: i.days === days }} onPress={() => choose(i.days)} style={{ flex: 1, minHeight: 44, alignItems: "center", justifyContent: "center", borderRadius: 14, backgroundColor: i.days === days ? C.mint : C.alt }}>
                <Txt b color={i.days === days ? C.deep : C.altInk}>{{ 1: "Day", 7: "Week", 30: "Month" }[i.days]}</Txt>
              </Pressable>
            ))}
          </View>
          <Line name="Online" value={r.online == null ? "Not enough data" : r.online + "%"} /><Line name="Done by itself" value={r.auto} /><Line name="Done by you" value={r.manual} /><Line name="App failures" value={r.failures + ", " + r.recovered + " recovered"} />
          {r.cpu != null && <Line name="Typical use" value={"Processor " + Math.round(r.cpu) + "%, memory " + Math.round(r.ram) + "%"} />}{r.temp != null && <Line name="Hottest" value={Math.round(r.temp) + "°C"} />}
        </Card>
      )}
      {a && (
        <Card style={{ gap: 6 }}>
          <Line name="Reliability" value={score(a.reliability.score)} /><Line name="Works alone" value={score(a.autonomy.score)} />{status.health && <Line name="Health" value={score(status.health.score)} />}{a.confidence && <Line name="Predictions" value={a.confidence.level} />}
          {a.energyWeek && <Line name="Energy, 7 days" value={energy(a.energyWeek.wh) + (a.energyWeek.cost == null ? "" : " · " + a.currency + a.energyWeek.cost.toFixed(2)) + (a.energyWeek.wh == null ? "" : " (estimate)")} />}
        </Card>
      )}
      {seen.length > 0 && (<><Section>Alerts</Section><List>{seen.map(([id, v]) => <Row key={id} bare icon="bell-outline" tint={v.ack ? C.mute : C.sand} title={v.text} sub={v.ack ? "Seen" : "Tap to mark as seen"} onPress={v.ack ? undefined : () => x.send("ack", null, { incident: id }, "Marked as seen")} />)}</List></>)}
      {(a?.causes || []).map((c) => <Card key={c.title}><Txt b color={C.sand}>{c.title}</Txt><Note>{c.confidence}</Note><Txt style={{ marginTop: 6 }}>{c.why}</Txt><Txt>{c.action}</Txt></Card>)}
      {a?.hardware?.length > 0 && (<><Section>Hardware</Section><List>{a.hardware.map((h) => <Row key={h.key} bare icon="wrench-outline" title={h.name} sub={h.text} />)}</List></>)}
      {a?.timeline?.length > 0 && (<><Section>Latest</Section><List>{a.timeline.map((t, i) => <Row key={i} bare icon="check" title={t.title} sub={when(t.at) + (t.why ? "\n" + t.why : "")} />)}</List></>)}
      {a && <Note>The full history is on the laptop, in Automation.</Note>}
    </Screen>
  );
}
const Line = ({ name, value }) => <View accessible style={{ flexDirection: "row", justifyContent: "space-between", gap: 14 }}><Note>{name}</Note><Txt b size={14} style={{ flexShrink: 1, textAlign: "right" }}>{value}</Txt></View>;
