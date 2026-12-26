import React, { useState, useEffect } from "react";
import {
  AppState,
  TextInput,
  View,
  Alert,
  Text,
  Pressable,
  Platform,
} from "react-native";
import * as Store from "expo-secure-store";
import * as Auth from "expo-local-authentication";
import * as N from "expo-notifications";
import Constants from "expo-constants";
import { base, lost, place } from "./link";

N.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});
function Button({ label, action }) {
  return (
    <Pressable
      onPress={action}
      style={{
        padding: 12,
        minHeight: 44,
        margin: 3,
        backgroundColor: "#203a34",
        borderRadius: 10,
      }}
    >
      <Text style={{ color: "#85f4c7" }}>{label}</Text>
    </Pressable>
  );
}
const text = { color: "#d5dfe0", paddingVertical: 6 };
const input = {
  ...text,
  borderWidth: 1,
  borderColor: "#436056",
  borderRadius: 8,
  padding: 12,
  minHeight: 46,
};
const panel = {
  padding: 12,
  backgroundColor: "#152b28",
  borderRadius: 14,
  marginVertical: 8,
};
const heading = { color: "#85f4c7", fontWeight: "600", fontSize: 17 };
const energy = (wh) =>
  wh == null ? "Not enough data" : wh >= 1000 ? (wh / 1000).toFixed(1) + " kWh" : Math.round(wh) + " Wh";

// Reads each server again right before acting. Nothing is stored or retried later.
export async function pauseEverywhere(profiles) {
  const failed = [];
  await Promise.all(
    profiles.map(async (p) => {
      try {
        const fresh = await control(p);
        await control(p, {
          op: "autonomy",
          action: "pause",
          enabled: true,
          host: fresh.host,
          ticket: fresh.ticket,
        });
      } catch {
        failed.push(p.name || p.url);
      }
    }),
  );
  return failed;
}

function Summaries({ rows }) {
  const [days, choose] = useState(1);
  const r = rows.find((item) => item.days === days);
  const names = { 1: "Day", 7: "Week", 30: "Month" };
  return (
    <View style={panel}>
      <Text style={heading}>Summary</Text>
      <View style={{ flexDirection: "row" }}>
        {rows.map((item) => (
          <Pressable
            key={item.days}
            accessibilityRole="button"
            accessibilityState={{ selected: item.days === days }}
            onPress={() => choose(item.days)}
            style={{
              flex: 1,
              minHeight: 44,
              alignItems: "center",
              justifyContent: "center",
              borderRadius: 10,
              backgroundColor: item.days === days ? "#2b5248" : "transparent",
            }}
          >
            <Text style={{ color: "#d5f7ea" }}>{names[item.days]}</Text>
          </Pressable>
        ))}
      </View>
      <Text style={text}>
        Online · {r.online == null ? "Not enough data" : r.online + "%"}
        {"\n"}Handled automatically · {r.auto} · By you · {r.manual}
        {"\n"}App failures · {r.failures} · Recovered · {r.recovered}
        {r.cpu == null ? "" : "\nTypical CPU " + Math.round(r.cpu) + "% · Memory " + Math.round(r.ram) + "%"}
        {r.temp == null ? "" : " · Highest " + Math.round(r.temp) + "°C"}
      </Text>
    </View>
  );
}

function Autonomy({ data: a, server, send }) {
  const [open, show] = useState(false);
  const ask = (title, body, extra) =>
    Alert.alert(title, body, [
      { text: "Cancel", style: "cancel" },
      { text: "Confirm", onPress: () => send(extra) },
    ]);
  const score = (value) => (value == null ? "Learning" : value + "/100");
  const next = a.schedule.filter((item) => item.on).slice(0, 3);
  const update = a.update.available && !a.update.blocked && a.update.available;
  // Older servers do not send these fields.
  const pending = (a.pending || []).filter((item) => item.kind !== "update");
  return (
    <View style={panel}>
      <Text style={heading}>
        {a.paused ? "Automation is paused" : "Harbor is on watch"}
      </Text>
      <Text style={text}>
        Reliability · {score(a.reliability.score)}
        {"\n"}Autonomy · {score(a.autonomy.score)}
        {"\n"}Problems avoided · {a.prevented} · Fixed for you · {a.resolved}
        {a.confidence ? "\nPredictions · " + a.confidence.level : ""}
        {a.energyWeek
          ? "\nEnergy in 7 days · " +
            energy(a.energyWeek.wh) +
            (a.energyWeek.cost == null ? "" : " · " + a.currency + a.energyWeek.cost.toFixed(2)) +
            (a.energyWeek.wh == null ? "" : " (estimated)")
          : ""}
      </Text>
      {pending.map((item) => (
        <View key={item.id || item.kind} style={{ borderLeftWidth: 3, borderLeftColor: "#ffd595", paddingLeft: 10, marginVertical: 6 }}>
          <Text style={{ ...text, fontWeight: "600" }}>{item.title}</Text>
          <Text style={text}>{item.text}</Text>
          <Button
            label={item.kind === "guard" ? "These changes are expected" : "Allow"}
            action={() =>
              item.kind === "guard"
                ? ask(
                    "Were these changes yours?",
                    server + "\nFolder sync and recycle bin cleanup continue after this.",
                    { action: "reviewed" },
                  )
                : ask(item.title + "?", server, { action: "allow", id: item.id })
            }
          />
        </View>
      ))}
      {(a.causes || []).map((item) => (
        <Text key={item.title} style={text}>
          <Text style={{ color: "#ffd595", fontWeight: "600" }}>
            {item.title} · {item.confidence}
          </Text>
          {"\n"}{item.why}{"\n"}{item.action}
        </Text>
      ))}
      {(a.hardware || []).map((item) => (
        <Text key={item.key} style={text}>
          {item.name} · {item.text}
        </Text>
      ))}
      <Button
        label={a.paused ? "Resume automation" : "Pause all automation"}
        action={() =>
          a.paused
            ? ask("Resume automation?", server, { action: "pause", enabled: false })
            : send({ action: "pause", enabled: true })
        }
      />
      {update && !a.update.support && (
        <Button
          label={"Install Harbor " + update.version + " when idle"}
          action={() =>
            ask("Install " + update.version + "?", server + "\nNeeds the scheduled or automatic policy.", {
              action: "approve",
              sha256: update.sha256,
            })
          }
        />
      )}
      <Button
        label={open ? "Hide choices" : "Automation choices"}
        action={() => show(!open)}
      />
      {open && a.profiles && (
        <>
          <Text style={text}>Power profile</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap" }}>
            {a.profiles.map((item) => (
              <Button
                key={item.key}
                label={item.label + (item.key === a.profile ? " ✓" : "")}
                action={() =>
                  ask("Use " + item.label + "?", server, { action: "profile", value: item.key })
                }
              />
            ))}
          </View>
          <Button
            label={a.learningPaused ? "Resume learning" : "Pause learning"}
            action={() =>
              ask(a.learningPaused ? "Resume learning?" : "Pause learning?", server, {
                action: "learning",
                enabled: !!a.learningPaused,
              })
            }
          />
        </>
      )}
      {open &&
        a.switches.map((item) => (
          <Button
            key={item.key}
            label={item.label + " · " + (item.on ? "On" : "Off")}
            action={() =>
              ask((item.on ? "Turn off " : "Turn on ") + item.label + "?", item.text, {
                action: "switch",
                key: item.key,
                enabled: !item.on,
              })
            }
          />
        ))}
      {next.length > 0 && (
        <Text style={text}>
          <Text style={{ fontWeight: "600" }}>Coming up</Text>
          {next.map((item) => "\n" + item.name + " · " + (item.due ? new Date(item.due * 1000).toLocaleString() : item.status))}
        </Text>
      )}
      {a.timeline.slice(0, 3).map((item, index) => (
        <Text key={index} style={text}>
          <Text style={{ fontWeight: "600" }}>{item.title}</Text>
          {item.why ? "\n" + item.why : ""}
        </Text>
      ))}
    </View>
  );
}
export function Lock({ children }) {
  const [open, set] = useState(false);
  async function unlock() {
    try {
      if (
        (
          await Auth.authenticateAsync({
            promptMessage: "Unlock Harbor",
            disableDeviceFallback: false,
            fallbackLabel: "Use passcode",
          })
        ).success
      )
        set(true);
      else
        Alert.alert("Unlock required", "Use biometrics or a device passcode.");
    } catch {
      Alert.alert("Enable a device passcode to use Harbor.");
    }
  }
  useEffect(() => {
    unlock();
    const sub = AppState.addEventListener("change", (next) => {
      if (next === "background") set(false);
    });
    return () => sub.remove();
  }, []);
  return open ? (
    children
  ) : (
    <View
      style={{
        flex: 1,
        backgroundColor: "#101315",
        justifyContent: "center",
        alignItems: "center",
      }}
    >
      <Button label="Unlock Harbor" action={unlock} />
    </View>
  );
}
export async function control(p, data) {
  const key = await Store.getItemAsync(p.id);
  if (!key) throw Error("Pair again");
  const address = await base(p);
  const cancel = new AbortController(),
    timer = setTimeout(() => cancel.abort(), 20000);
  try {
    const response = await fetch(address + "/api/v1/manage", {
      method: data ? "POST" : "GET",
      headers: {
        Authorization: "Bearer " + key,
        "Content-Type": "application/json",
        "X-Harbor": "1",
      },
      body: data ? JSON.stringify(data) : undefined,
      signal: cancel.signal,
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Access denied");
    return result;
  } catch (e) {
    if (e.name === "AbortError" || e instanceof TypeError) lost(p);
    throw e;
  } finally {
    clearTimeout(timer);
  }
}
export function useAlerts(profiles, select, focus) {
  useEffect(() => {
    let mounted = true;
    async function receive(response) {
      if (!mounted || !response) return;
      const data = response.notification.request.content.data;
      const p = profiles.find((item) => item.id === data.profile);
      if (!p) return;
      if (response.actionIdentifier === "ack") {
        try {
          const meta = await control(p);
          await control(p, {
            op: "ack",
            host: meta.host,
            incident: data.incident,
          });
        } catch {
          Alert.alert("Could not acknowledge alert");
        }
      }
      select(p.id);
      focus(data.incident);
      await N.clearLastNotificationResponseAsync();
    }
    N.getLastNotificationResponseAsync().then(receive);
    const sub = N.addNotificationResponseReceivedListener(receive);
    return () => {
      mounted = false;
      sub.remove();
    };
  }, [profiles]);
}
async function pushToken() {
  const projectId =
    Constants.expoConfig?.extra?.eas?.projectId ||
    Constants.easConfig?.projectId;
  if (!projectId)
    throw Error("Configure this build with an Expo project ID first.");
  if (Platform.OS === "android")
    await N.setNotificationChannelAsync("default", {
      name: "Server alerts",
      importance: N.AndroidImportance.HIGH,
      lockscreenVisibility: N.AndroidNotificationVisibility.PRIVATE,
    });
  if (!(await N.requestPermissionsAsync()).granted)
    throw Error("Notifications disabled in device settings.");
  await N.setNotificationCategoryAsync("incident", [
    {
      identifier: "ack",
      buttonTitle: "Acknowledge",
      options: { opensAppToForeground: true, isAuthenticationRequired: true },
    },
  ]);
  return (await N.getExpoPushTokenAsync({ projectId })).data;
}
export function Controls({ profile: p, metric: m, stale, focus, save }) {
  const [name, rename] = useState(p.name || ""),
    [observer, setObserver] = useState(p.observer || ""),
    [status, set] = useState(),
    [password, secret] = useState(""),
    [busy, working] = useState(false),
    [message, note] = useState("");
  async function refresh() {
    try {
      const next = await control(p);
      if (m.server_id !== next.host) throw Error("Server changed");
      set(next);
    } catch {
      set(null);
      note("Controls unavailable. Refresh the server.");
    }
  }
  useEffect(() => {
    if (m?.control && !stale) refresh();
    else set(null);
  }, [p.id, m?.control, stale, focus]);
  async function submit(op, c, extra = {}) {
    if (busy || stale || !status) return;
    working(true);
    note("");
    try {
      const fresh = await control(p);
      if (fresh.host !== m.server_id) throw Error("Server identity changed");
      const result = await control(p, {
        op,
        id: c?.id,
        host: m.server_id,
        ticket: fresh.ticket,
        ...extra,
      });
      note(
        result.output ??
          (op === "reboot"
            ? "Reboot requested. Check uptime after reconnecting."
            : "Done"),
      );
      if (op === "alerts")
        await save({ ...p, alerts: !!extra.push, quiet: !!extra.quiet });
    } catch (e) {
      note(e.message + " · Check server state before retrying.");
    } finally {
      secret("");
      await refresh();
      working(false);
    }
  }
  function confirm(op, c) {
    Alert.alert(
      op + " · " + (c?.name || m.host),
      (p.name || m.host) + "\n" + place(p),
      [
        { text: "Cancel", style: "cancel" },
        {
          text: "Confirm",
          onPress: () => submit(op, c, op === "reboot" ? { password } : {}),
        },
      ],
    );
  }
  const projects = status?.projects || [];
  return (
    <View>
      <TextInput
        style={input}
        accessibilityLabel="Server nickname"
        placeholder="Server nickname"
        placeholderTextColor="#aabbbb"
        value={name}
        maxLength={40}
        onChangeText={rename}
      />
      <Button
        label="Save name"
        action={() => save({ ...p, name: name.trim() })}
      />
      {p.outages && (
        <View>
          <Text style={text}>Independent check · optional</Text>
          <TextInput
            style={input}
            value={observer}
            onChangeText={setObserver}
            accessibilityLabel="Independent monitor HTTPS address"
            autoCapitalize="none"
            autoCorrect={false}
            placeholder="https://monitor.example/home.json"
            placeholderTextColor="#aabbbb"
            maxLength={256}
          />
          <Text style={text}>Use a status file hosted on a separate device. Clear the address to disable it.</Text>
          <Button label="Save monitor" action={async () => {
            const url = observer.trim();
            if (url && !/^https:\/\/[a-z0-9.-]+(:[0-9]+)?\/[a-z0-9._/-]+\.json$/i.test(url))
              return Alert.alert("Enter an HTTPS address ending in .json");
            await save({ ...p, observer: url });
            note(url ? "Independent check saved" : "Independent check off");
          }} />
        </View>
      )}
      {message ? (
        <Text selectable style={text}>
          {message}
        </Text>
      ) : null}
      {!m?.control ? (
        <Text style={text}>Viewer · Only server health is shared.</Text>
      ) : stale ? (
        <Text style={text}>Offline · Controls unavailable</Text>
      ) : busy ? (
        <Text style={text}>Checking server…</Text>
      ) : (
        <>
          <Text style={text}>
            {m.role === "operator" ? "Operator" : "Trusted phone"}
          </Text>
          <Button label="Refresh controls" action={refresh} />
          {status && (
            <>
              {status.health && (
                <Text style={text}>
                  Server health · {status.health.score == null ? "—" : status.health.score + "/100"}
                  {" · "}{status.health.status}
                </Text>
              )}
              <Button
                label={p.alerts ? "Disable push alerts" : "Enable push alerts"}
                action={async () => {
                  try {
                    await submit("alerts", null, {
                      push: p.alerts ? "" : await pushToken(),
                      profile: p.id,
                    });
                  } catch (e) {
                    Alert.alert(e.message);
                  }
                }}
              />
              {status.autonomy && (
                <Autonomy
                  data={status.autonomy}
                  server={(p.name || m.host) + " · " + place(p)}
                  send={(extra) => submit("autonomy", null, extra)}
                />
              )}
              {status.summaries && <Summaries rows={status.summaries} />}
              {typeof status.digestEnabled === "boolean" && (
                <View style={{ padding: 12, backgroundColor: "#152b28", borderRadius: 14, marginVertical: 8 }}>
                  <Text style={{ color: "#85f4c7", fontWeight: "600", fontSize: 17 }}>Daily summary</Text>
                  {status.digest && (
                    <>
                      <Text style={text}>Waiting jobs · {status.digest.waiting}{"\n"}Open alerts · {status.digest.risks}</Text>
                      {status.digest.days.slice(0, 2).map(day => (
                        <View key={day.date} style={{ borderTopWidth: 1, borderTopColor: "#436056", paddingVertical: 5 }}>
                          <Text style={{ color: "#85f4c7", marginTop: 5 }}>{day.date}</Text>
                          <Text style={text}>
                            Recoveries · {day.recovered || 0}{"\n"}Deferred jobs · {day.deferred || 0}
                            {"\n"}Manual actions · {day.manual || 0}{day.overdue ? " · Backup overdue" : ""}
                          </Text>
                        </View>
                      ))}
                    </>
                  )}
                  <Text style={text}>{p.alerts ? "One reminder after 08:00 server time. Load forecasts stay here. Other alerts still arrive." : "Enable push alerts for a morning reminder."}</Text>
                  <Button label={status.digestEnabled ? "Turn off summary" : "Turn on summary"}
                    action={() => submit("digest", null, { enabled: !status.digestEnabled })} />
                </View>
              )}
              {typeof status.weeklyEnabled === "boolean" && (
                <View style={panel}>
                  <Text style={heading}>Weekly summary</Text>
                  {status.weekly && (
                    <Text style={text}>
                      Online · {status.weekly.online == null ? "Not enough data" : status.weekly.online + "%"}
                      {"\n"}Handled automatically · {status.weekly.auto}
                      {"\n"}App failures · {status.weekly.failures} · Recovered · {status.weekly.recovered}
                    </Text>
                  )}
                  <Text style={text}>
                    {p.alerts
                      ? "Arrives Monday after 08:00 server time and replaces that day’s daily reminder."
                      : "Enable push alerts for a Monday reminder."}
                  </Text>
                  <Button
                    label={status.weeklyEnabled ? "Turn off weekly summary" : "Turn on weekly summary"}
                    action={() => submit("weekly", null, { enabled: !status.weeklyEnabled })}
                  />
                </View>
              )}
              {p.alerts && p.quiet && typeof status.criticalEnabled === "boolean" && (
                <Button
                  label={
                    status.criticalEnabled
                      ? "Keep quiet hours silent"
                      : "Allow critical alerts in quiet hours"
                  }
                  action={() => submit("critical", null, { enabled: !status.criticalEnabled })}
                />
              )}
              {p.alerts && (
                <Button
                  label={
                    p.quiet
                      ? "Disable quiet hours"
                      : "Mute alerts 22:00–07:00 server time"
                  }
                  action={async () => {
                    try {
                      await submit("alerts", null, {
                        push: await pushToken(),
                        profile: p.id,
                        quiet: !p.quiet,
                      });
                    } catch (e) {
                      Alert.alert(e.message);
                    }
                  }}
                />
              )}
              {m.role === "trusted" &&
                ["compute", "sharing"].map((scope) => {
                  const paused =
                    scope === "compute" ? status.focus : status.sharingPaused;
                  const label =
                    (paused ? "Resume " : "Pause ") +
                    (scope === "compute"
                      ? "background jobs"
                      : "Harbor sharing");
                  return (
                    <Button
                      key={scope}
                      label={label}
                      action={() =>
                        Alert.alert(
                          label + "?",
                          (p.name || m.host) +
                            " · " +
                            place(p) +
                            (scope === "sharing"
                              ? "\nApplies to file links, phone transfers and uploads. SMB is separate."
                              : ""),
                          [
                            { text: "Cancel", style: "cancel" },
                            {
                              text: "Confirm",
                              onPress: () =>
                                submit("hold", null, {
                                  scope,
                                  enabled: !paused,
                                }),
                            },
                          ],
                        )
                      }
                    />
                  );
                })}
              {status.compute?.jobs
                .filter(
                  (j) =>
                    j.approved &&
                    !["Failed", "Cancelled", "Ready"].includes(j.state),
                )
                .map((j) => (
                  <View key={j.id}>
                    <Text style={text}>
                      {j.kind} · {j.state} · {j.reason}
                    </Text>
                    <View style={{ flexDirection: "row", flexWrap: "wrap" }}>
                      {[
                        j.state === "Paused" ? "resume" : "pause",
                        "prioritize",
                        "cancel",
                      ].map((action) => (
                        <Button
                          key={action}
                          label={action}
                          action={() =>
                            Alert.alert(action + " " + j.kind + "?", p.pin ? p.name : p.url, [
                              { text: "Cancel", style: "cancel" },
                              {
                                text: "Confirm",
                                onPress: () => submit("job", j, { action }),
                              },
                            ])
                          }
                        />
                      ))}
                    </View>
                  </View>
                ))}
              {Object.entries(status.incidents).map(([key, v]) => (
                <View key={key}>
                  <Text style={text}>{v.text}</Text>
                  {!v.ack && status.digestEnabled && (
                    <Button label="Mark unnecessary and acknowledge"
                      action={() => submit("ack", null, {incident:key, unnecessary:true})} />
                  )}
                  {!v.ack && (
                    <Button
                      label="Acknowledge"
                      action={() => submit("ack", null, { incident: key })}
                    />
                  )}
                </View>
              ))}
              {[...projects]
                .sort(
                  (a, b) =>
                    Number("app-" + b.name === focus) -
                    Number("app-" + a.name === focus),
                )
                .map((project) => (
                  <View key={project.name}>
                    <Text style={text}>
                      {project.name} · {project.status}
                    </Text>
                    {project.containers.map((c) => (
                      <View key={c.id}>
                        <Text style={text}>{c.name}</Text>
                        <View
                          style={{ flexDirection: "row", flexWrap: "wrap" }}
                        >
                          {m.role !== "operator" && (
                            <Button
                              label="Logs"
                              action={() => submit("logs", c)}
                            />
                          )}
                          {(c.state === "running"
                            ? ["stop", "restart", "pause"]
                            : c.state === "paused"
                              ? ["unpause"]
                              : ["start"]
                          ).map((op) => (
                            <Button
                              key={op}
                              label={op}
                              action={() => confirm(op, c)}
                            />
                          ))}
                        </View>
                      </View>
                    ))}
                  </View>
                ))}
              {status.power && (
                <>
                  <TextInput
                    secureTextEntry
                    autoCapitalize="none"
                    style={input}
                    placeholder="Owner password"
                    placeholderTextColor="#aabbbb"
                    value={password}
                    onChangeText={secret}
                  />
                  <Button
                    label="Reboot host"
                    action={() => confirm("reboot")}
                  />
                </>
              )}
            </>
          )}
        </>
      )}
    </View>
  );
}
