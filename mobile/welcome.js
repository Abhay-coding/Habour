// First steps, the camera, and what a phone sees before the laptop said yes.
import React, { useEffect, useRef, useState } from "react";
import { ScrollView, StyleSheet, View } from "react-native";
import { CameraView } from "expo-camera";
import { request } from "./uploads";
import { Scene } from "./scene";
import { Button, C, Card, Icon, Note, Sheet, Tile, Txt } from "./ui";

export function Scanner({ onCode, close, edge }) {
  return (
    <View style={{ flex: 1, backgroundColor: "#000" }}>
      <CameraView style={StyleSheet.absoluteFill} barcodeScannerSettings={{ barcodeTypes: ["qr"] }} onBarcodeScanned={onCode} />
      <View style={{ flex: 1, justifyContent: "space-between", paddingTop: edge.top + 20, paddingBottom: edge.bottom + 20, paddingHorizontal: 16 }}>
        <Card><Txt b size={19}>Point at the code on your laptop</Txt><Note>On the laptop: Devices, then Pair phone.</Note></Card>
        <Button label="Cancel" kind="alt" onPress={close} />
      </View>
    </View>
  );
}

function Step({ at, title, text, edge, children }) {
  return (
    <ScrollView style={{ flex: 1, backgroundColor: C.bg }} contentContainerStyle={{ paddingBottom: edge.bottom + 24 }}>
      <Scene mood="fine" top={edge.top}><Txt b size={17} style={{ position: "absolute", left: 20, top: edge.top + 14 }}>Harbor</Txt></Scene>
      <View style={{ paddingHorizontal: 18, paddingTop: 14, gap: 14 }}>
        <View accessible accessibilityLabel={"Step " + (at + 1) + " of 3"} style={{ flexDirection: "row", gap: 7 }}>
          {[0, 1, 2].map((n) => <View key={n} style={{ height: 6, flex: 1, borderRadius: 3, backgroundColor: n <= at ? C.mint : C.track }} />)}
        </View>
        <Txt b size={29} accessibilityRole="header">{title}</Txt>
        <Txt color="#cfdedb">{text}</Txt>
        {children}
      </View>
    </ScrollView>
  );
}

// Asks the laptop, then notices the answer by itself.
export function useAsk(x) {
  const [state, set] = useState(""), [message, tell] = useState("");
  const sent = useRef(false), was = useRef(false), { p, m } = x;
  useEffect(() => {
    if (state !== "waiting") return;
    const timer = setInterval(x.refresh, 3000);
    return () => clearInterval(timer);
  }, [state, p?.id]);
  useEffect(() => {
    if (state !== "waiting") return;
    if (m?.own) set("yes");
    else if (m?.family && !was.current) set("family");
    else if (m?.asked) sent.current = true;
    else if (sent.current && m) { set("no"); tell("The laptop said no."); }
  }, [m, state]);
  async function ask() {
    sent.current = false;
    was.current = !!m?.family;
    tell("");
    set("waiting");
    try {
      await request(p, "ask", {}, 10000);
      x.refresh();
    } catch (e) {
      set("no");
      tell(e.message);
    }
  }
  return { state, message, ask, stop: () => set("") };
}

const FAMILY = "You can see and add photos in the family album. Everything else on this phone stays private.";
export function Welcome({ x, step, connecting, scan, next, finish }) {
  const asking = useAsk(x), { edge, backup } = x;
  useEffect(() => {
    if (step !== 1 || !x.m || asking.state) return;
    if (x.m.own) next();
    // Servers before 0.2.40 cannot ask. Access is chosen in Devices there.
    else if (x.m.own === undefined) x.trusted ? next() : finish("home");
    else asking.ask();
  }, [step, !!x.m]);
  useEffect(() => { if (step === 1 && asking.state === "yes") next(); }, [asking.state, step]);
  if (step === 0)
    return (
      <Step at={0} edge={edge} title="Connect to your laptop" text="On the laptop, open Harbor, choose Devices, then Pair phone. Point this camera at the code.">
        <Button label={connecting ? "Connecting…" : "Scan the code"} icon="qrcode-scan" busy={connecting} onPress={scan} />
        <Note>Your phone and laptop talk to each other directly. No account is needed.</Note>
      </Step>
    );
  if (step === 1 && asking.state === "family")
    return (
      <Step at={2} edge={edge} title="Welcome to the family" text={FAMILY}>
        <Button label="Open the family album" icon="account-group" onPress={() => finish("photos")} />
      </Step>
    );
  if (step === 1)
    return (
      <Step at={1} edge={edge} title="Is this your own phone?"
        text={asking.state === "no" ? asking.message + " This phone can see how the laptop is doing. You can change it on the laptop in Devices."
          : "Your laptop is asking the same question now. Choose “Yes, it’s mine” there to allow photos, files and controls."}>
        {asking.state !== "no" && <Card style={{ flexDirection: "row", alignItems: "center", gap: 12 }}><Icon name="laptop" color={C.mint} size={28} /><Txt style={{ flex: 1 }}>Waiting for your answer on the laptop</Txt></Card>}
        <Button label={asking.state === "no" ? "Continue" : "Only let it look"} kind="alt" onPress={() => finish("home")} />
      </Step>
    );
  return (
    <Step at={2} edge={edge} title="Back up your photos?" text="Harbor copies them to your laptop and checks every copy. The originals stay on this phone.">
      <Button label="Yes, back them up" icon="image-multiple" disabled={!backup.ready} onPress={async () => (await backup.change({ enabled: true, background: true, wifi: true, charging: false })) && finish("photos")} />
      <Note>It runs on Wi-Fi, also when the app is closed. You can change that in Photos.</Note>
      <Button label="Not now" kind="alt" onPress={() => finish("home")} />
    </Step>
  );
}

export function AskSheet({ x, asking }) {
  if (!asking.state) return null;
  if (asking.state === "yes")
    return <Sheet title="You’re all set" close={asking.stop}><Txt color="#cfdedb">This phone can back up photos, use your files and control apps.</Txt><Button label="Done" icon="check" onPress={asking.stop} /></Sheet>;
  if (asking.state === "family")
    return <Sheet title="Welcome to the family" close={asking.stop}><Txt color="#cfdedb">{FAMILY}</Txt><Button label="Done" icon="check" onPress={asking.stop} /></Sheet>;
  return (
    <Sheet title={asking.state === "no" ? "Not allowed yet" : "Now look at your laptop"} close={asking.stop}>
      <Txt color="#cfdedb">{asking.state === "no" ? asking.message : "It asks: Is this your own phone? Choose “Yes, it’s mine”. This screen notices the answer by itself."}</Txt>
      <Button label="Close" kind="alt" onPress={asking.stop} />
    </Sheet>
  );
}

// Shown in place of a screen this phone may not use. It says why, and how to change it.
export function Locked({ x, what }) {
  const asking = useAsk(x), old = x.m && x.m.own === undefined;
  return (
    <>
      <Card style={{ alignItems: "center", gap: 12, paddingVertical: 28 }}>
        <Tile icon="lock" size={64} />
        <Txt b size={21} style={{ alignSelf: "stretch", textAlign: "center" }}>{x.m?.role === "viewer" ? "This phone can only look" : "This needs a yes on the laptop"}</Txt>
        <Txt color={C.mute} style={{ alignSelf: "stretch", textAlign: "center" }}>{what}</Txt>
      </Card>
      {old ? <Note style={{ textAlign: "center" }}>On the laptop, open Devices, choose this phone, then change its access. Updating Harbor there makes this easier.</Note> : (
        <>
          <Button label="Ask for access" icon="hand-back-right-outline" disabled={x.stale} onPress={asking.ask} />
          <Note style={{ textAlign: "center" }}>A question appears on the laptop. Nobody gets in without a yes there.</Note>
        </>
      )}
      <AskSheet x={x} asking={asking} />
    </>
  );
}
