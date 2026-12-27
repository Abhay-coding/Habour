// Everything about photo backup: how far it is, when it runs, and checking it again.
import React, { useState } from "react";
import { Alert, RefreshControl, View } from "react-native";
import { Locked } from "./welcome";
import { Bar, Button, C, Card, Icon, List, Note, Row, Screen, Sheet, Toggle, Txt } from "./ui";

export function SavingScreen({ x, back }) {
  const { backup: b, edge } = x, [sheet, open] = useState(false), [loading, load] = useState(false);
  if (x.m && !x.trusted) return <Screen title="Photo backup" edge={edge} back={back}><Locked x={x} what="Photo backup needs a yes on the laptop first." /></Screen>;
  const done = b.saved ?? (b.now.count || 0), all = b.mine, complete = b.now.done || (all && done >= all);
  return (
    <>
      <Screen title="Photo backup" edge={edge} back={back}
        refresh={<RefreshControl refreshing={loading} tintColor={C.mint} progressViewOffset={edge.top} onRefresh={async () => { load(true); await b.count(); load(false); }} />}>
      <Card style={{ backgroundColor: C.sea }}>
        <Txt b size={40}>{x.stale && b.saved === null ? "–" : done.toLocaleString()}</Txt>
        <Txt>{all && !complete ? "saved on your laptop · " + all.toLocaleString() + " on this phone" : "photos and videos are on your laptop"}</Txt>
        {!!all && <Bar tall back="#174a48" part={complete ? 100 : (100 * done) / all} style={{ marginTop: 14 }} />}
        {b.on && !x.stale && !!b.now.name && !complete && !b.now.problem && <Txt size={13.5} numberOfLines={1} style={{ marginTop: 10 }}>Now: {b.now.name}{b.now.part ? " · " + Math.floor(b.now.part * 100) + "%" : ""}</Txt>}
      </Card>
      {b.on && x.stale ? <Card style={{ paddingVertical: 4 }}><Row bare icon="sleep" tint={C.sand} title="Waiting for the laptop" sub="Backup continues by itself when it is back." /></Card>
        : b.on && b.waiting ? <Card style={{ paddingVertical: 4 }}><Row bare icon="clock-outline" tint={C.sand} title={b.waiting} sub="Backup continues by itself." /></Card>
          : b.on && b.problem ? <Card style={{ paddingVertical: 4 }}><Row bare icon="alert-circle-outline" tint={C.sand} title="Backup stopped for now" sub={b.problem + ". Harbor tries again in a minute."} /></Card>
            : b.on && complete ? <Card style={{ paddingVertical: 4 }}><Row bare icon="check-circle" title="Everything is saved" sub={b.now.skipped ? b.now.skipped + " files could not be read and stay only on this phone." : null} /></Card> : null}
      <Button icon={b.on ? "pause" : "play"} kind={b.on && complete ? "alt" : "main"} label={b.on ? "Pause backup" : "Start backup"} disabled={!b.ready}
        onPress={async () => { if (await b.change({ enabled: !b.on })) x.say(b.on ? "Backup paused" : "Backup started"); }} />
      <Card style={{ paddingVertical: 4 }}><Row icon="clock-outline" title="When to back up" sub={[b.policy.background ? "By itself" : "While Harbor is open", b.policy.wifi ? "on Wi-Fi" : "any network", b.policy.charging && "while charging"].filter(Boolean).join(", ")} onPress={() => open(true)} /></Card>
      <View style={{ flexDirection: "row", gap: 8 }}><Icon name="shield-check-outline" size={19} color={C.mint} /><Note style={{ flex: 1 }}>Harbor checks every copy. The originals stay on your phone, and Harbor never deletes them.</Note></View>
      </Screen>
      {sheet && (
        <Sheet title="When to back up" close={() => open(false)}>
          <List style={{ backgroundColor: "transparent", padding: 0 }}>
            <Toggle title="Back up by itself" sub="Also when the app is closed" on={b.policy.background} onPress={() => b.change({ background: !b.policy.background })} />
            <Toggle title="Only on Wi-Fi" sub="Saves mobile data" on={b.policy.wifi} onPress={() => b.change({ wifi: !b.policy.wifi })} />
            <Toggle title="Only while charging" sub="Saves battery" on={b.policy.charging} onPress={() => b.change({ charging: !b.policy.charging })} />
            <Row bare icon="refresh" title="Check every photo again" sub="Slower. Use it if something looks missing." onPress={() => Alert.alert("Check every photo again?", "Photos already on the laptop are not copied twice.", [{ text: "Cancel", style: "cancel" }, { text: "Check", onPress: () => { b.again(); open(false); x.say("Checking every photo again"); } }])} />
          </List>
          <Button label="Done" onPress={() => open(false)} />
        </Sheet>
      )}
    </>
  );
}
