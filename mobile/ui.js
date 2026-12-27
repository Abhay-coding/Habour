// Shared look: colours, text, buttons, cards and sheets.
import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import {
  AccessibilityInfo, ActivityIndicator, Dimensions, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView,
  StyleSheet, Text, TextInput, View,
} from "react-native";
import { requireOptionalNativeModule } from "expo";
import MaterialIcons from "@expo/vector-icons/MaterialCommunityIcons";

export const C = {
  bg: "#0c1a1e", card: "#152a2f", line: "#274147", ink: "#f1f7f5", mute: "#a9bcbb", mint: "#6ce2bb", deep: "#0c2a26",
  alt: "#21423f", altInk: "#b9f5e0", sand: "#ffcf8a", red: "#ffb3a5", bad: "#4a2b2a", sea: "#2a6b68", coral: "#c9503f",
  violet: "#7a5bd0", blue: "#2f7fc4", pink: "#c4577f", track: "#28434a", bar: "#0f2226",
};
export const art = {
  Manrope500: require("./art/Manrope500.ttf"),
  Manrope700: require("./art/Manrope700.ttf"),
  ...MaterialIcons.font,
};

const Link = requireOptionalNativeModule("HarborLink");
const read = () => {
  try {
    return Link?.insets?.() || { top: Platform.OS === "ios" ? 54 : 32, bottom: 24 };
  } catch {
    return { top: 32, bottom: 24 };
  }
};
export function useInsets() {
  const [edge, set] = useState(read);
  useEffect(() => {
    // The bars are measured only after the first drawing.
    const timer = setTimeout(() => set(read()), 300);
    const sub = Dimensions.addEventListener("change", () => setTimeout(() => set(read()), 300));
    return () => { clearTimeout(timer); sub.remove(); };
  }, []);
  return edge;
}
export function useCalm() {
  const [calm, set] = useState(true);
  useEffect(() => {
    AccessibilityInfo.isReduceMotionEnabled().then(set).catch(() => {});
    const sub = AccessibilityInfo.addEventListener("reduceMotionChanged", set);
    return () => sub.remove();
  }, []);
  return calm;
}

export const Txt = ({ b, size = 15, color = C.ink, style, ...rest }) => (
  <Text
    maxFontSizeMultiplier={1.7}
    {...rest}
    style={[{ fontFamily: b ? "Manrope700" : "Manrope500", fontSize: size, lineHeight: size * (size > 24 ? 1.18 : 1.45), color }, style]}
  />
);
export const Icon = ({ name, size = 24, color = C.ink, style }) => (
  <MaterialIcons name={name} size={size} color={color} style={style} importantForAccessibility="no" accessible={false} />
);
export const Tile = ({ icon, tint = C.sea, size = 46 }) => (
  <View style={{ width: size, height: size, borderRadius: size / 3, backgroundColor: tint, alignItems: "center", justifyContent: "center" }}>
    <Icon name={icon} size={size * 0.54} color="#fff" />
  </View>
);

const KINDS = {
  main: [C.mint, C.deep], alt: [C.alt, C.altInk], warn: [C.sand, "#2b1b02"], bad: [C.bad, C.red],
};
export function Button({ label, icon, onPress, kind = "main", busy, disabled, style, hint }) {
  const [back, ink] = KINDS[kind];
  return (
    <Pressable
      accessibilityRole="button" accessibilityHint={hint} accessibilityState={{ disabled: !!(disabled || busy), busy: !!busy }}
      disabled={disabled || busy} onPress={onPress}
      style={({ pressed }) => [s.button, { backgroundColor: back, opacity: disabled ? 0.45 : pressed ? 0.78 : 1 }, style]}
    >
      {busy ? <ActivityIndicator color={ink} /> : icon && <Icon name={icon} size={21} color={ink} />}
      <Txt b color={ink} style={{ flexShrink: 1, textAlign: "center" }}>{label}</Txt>
    </Pressable>
  );
}
export const Pair = ({ children }) => (
  <View style={{ flexDirection: "row", gap: 10 }}>
    {React.Children.toArray(children).map((x, i) => <View key={i} style={{ flex: 1 }}>{x}</View>)}
  </View>
);
export const Card = ({ children, style, onPress, label }) =>
  onPress ? (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress}
      style={({ pressed }) => [s.card, style, pressed && { opacity: 0.8 }]}>{children}</Pressable>
  ) : <View style={[s.card, style]}>{children}</View>;

// One line with an icon. The parts of a card are separated by thin rules.
export function Row({ icon, tint, bare, title, sub, onPress, right, subColor = C.mute }) {
  const inner = (
    <>
      {icon && (bare ? <Icon name={icon} color={tint || C.mint} /> : <Tile icon={icon} tint={tint} />)}
      <View style={{ flex: 1 }}>
        <Txt b>{title}</Txt>
        {!!sub && <Txt size={13.5} color={subColor}>{sub}</Txt>}
      </View>
      {right || (onPress && <Icon name="chevron-right" color={C.mute} />)}
    </>
  );
  return onPress ? (
    <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => [s.row, pressed && { opacity: 0.7 }]}>{inner}</Pressable>
  ) : <View style={s.row}>{inner}</View>;
}
export const List = ({ children, style }) => (
  <Card style={[{ paddingVertical: 4 }, style]}>
    {React.Children.toArray(children).map((x, i) => (
      <View key={i} style={i ? { borderTopWidth: 1, borderTopColor: C.line } : null}>{x}</View>
    ))}
  </Card>
);
export const Knob = ({ on }) => (
  <View style={{ width: 50, height: 30, borderRadius: 15, padding: 3, backgroundColor: on ? C.mint : "#3a565b", alignItems: on ? "flex-end" : "flex-start" }}>
    <View style={{ width: 24, height: 24, borderRadius: 12, backgroundColor: on ? C.deep : "#fff" }} />
  </View>
);
export const Toggle = ({ title, sub, on, onPress, disabled }) => (
  <Pressable accessibilityRole="switch" accessibilityLabel={title} accessibilityHint={sub} accessibilityState={{ checked: !!on, disabled: !!disabled }}
    disabled={disabled} onPress={onPress} style={[s.row, disabled && { opacity: 0.5 }]}>
    <View style={{ flex: 1 }}>
      <Txt b>{title}</Txt>
      {!!sub && <Txt size={13.5} color={C.mute}>{sub}</Txt>}
    </View>
    <Knob on={on} />
  </Pressable>
);
export const Bar = ({ part, high, style, back = C.track, tall }) => (
  <View style={[{ height: tall ? 12 : 9, borderRadius: 6, backgroundColor: back, overflow: "hidden" }, style]}>
    <View style={{ height: "100%", borderRadius: 6, width: Math.max(0, Math.min(100, part || 0)) + "%", backgroundColor: high ? C.sand : C.mint }} />
  </View>
);
export const Section = ({ children }) => <Txt b size={17} accessibilityRole="header" style={{ marginTop: 10 }}>{children}</Txt>;
export const Note = ({ children, style }) => <Txt size={13.5} color={C.mute} style={style}>{children}</Txt>;
export const Field = (props) => (
  <TextInput placeholderTextColor={C.mute} maxFontSizeMultiplier={1.7} {...props}
    style={[{ color: C.ink, backgroundColor: C.bar, borderColor: "#3a565b", borderWidth: 1, borderRadius: 14, padding: 13, minHeight: 50, fontSize: 16, fontFamily: "Manrope500" }, props.style]} />
);
export const Empty = ({ icon, title, text, children }) => (
  <>
    <Card style={{ alignItems: "center", gap: 12, paddingVertical: 30 }}>
      <Tile icon={icon} size={64} />
      <Txt b size={21} style={{ alignSelf: "stretch", textAlign: "center" }}>{title}</Txt>
      <Txt color={C.mute} style={{ alignSelf: "stretch", textAlign: "center" }}>{text}</Txt>
    </Card>
    {children}
  </>
);

// A full screen opened from a tab. Tabs themselves have no way back.
export function Screen({ title, back, children, refresh, edge }) {
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={[s.pad, { paddingTop: edge.top + 18, paddingBottom: (back ? edge.bottom : 0) + 28 }]}
      refreshControl={refresh} keyboardShouldPersistTaps="handled">
      <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
        {back && (
          <Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={back} hitSlop={8}
            style={{ width: 44, height: 44, marginLeft: -10, alignItems: "center", justifyContent: "center" }}>
            <Icon name="arrow-left" size={26} />
          </Pressable>
        )}
        <Txt b size={back ? 24 : 28} accessibilityRole="header" style={{ flex: 1 }}>{title}</Txt>
      </View>
      {children}
    </ScrollView>
  );
}
// An open sheet covers the app, so it shows the confirmation messages itself.
export const Said = createContext("");
export function Sheet({ title, close, children }) {
  const edge = useInsets(), said = useContext(Said);
  return (
    <Modal transparent animationType="slide" onRequestClose={close} statusBarTranslucent navigationBarTranslucent>
      <KeyboardAvoidingView behavior="padding" style={{ flex: 1, justifyContent: "flex-end" }}>
        <Pressable accessibilityLabel="Close" onPress={close} style={[StyleSheet.absoluteFill, { backgroundColor: "#041113c7" }]} />
        <ScrollView style={s.sheet} contentContainerStyle={{ gap: 14, padding: 18, paddingTop: 12, paddingBottom: edge.bottom + 20 }}
          keyboardShouldPersistTaps="handled">
          <View style={{ width: 42, height: 5, borderRadius: 3, backgroundColor: "#4a6a70", alignSelf: "center" }} />
          {!!title && <Txt b size={22} accessibilityRole="header">{title}</Txt>}
          {children}
        </ScrollView>
        <Toast text={said} bottom={edge.bottom + 16} />
      </KeyboardAvoidingView>
    </Modal>
  );
}
// Keeps text readable under the clock when a page is scrolled.
export const Shade = ({ edge }) => <View pointerEvents="none" style={{ position: "absolute", top: 0, left: 0, right: 0, height: edge.top, backgroundColor: "#0c1a1ee6" }} />;
export function Toast({ text, bottom }) {
  if (!text) return null;
  return (
    <View pointerEvents="none" accessibilityLiveRegion="polite" style={[s.toast, { bottom }]}>
      <Txt b size={14.5} color="#10211f">{text}</Txt>
    </View>
  );
}
export function useToast() {
  const [text, set] = useState(""), timer = useRef();
  useEffect(() => () => clearTimeout(timer.current), []);
  return [text, (next) => {
    clearTimeout(timer.current);
    set(next);
    timer.current = setTimeout(() => set(""), Math.max(2600, String(next).length * 70));
  }];
}

export const size = (n) =>
  n >= 1073741824 ? (n / 1073741824).toFixed(n > 10737418240 ? 0 : 1) + " GB"
    : n >= 1048576 ? (n / 1048576).toFixed(n > 10485760 ? 0 : 1) + " MB"
      : Math.max(1, Math.round(n / 1024)) + " KB";
export const day = (at) => {
  const d = new Date(at * 1000), now = new Date();
  return d.toLocaleDateString(undefined, { day: "numeric", month: "long", ...(d.getFullYear() !== now.getFullYear() && { year: "numeric" }) });
};
export const when = (at) => {
  const d = new Date(at * 1000), today = new Date().toDateString();
  const time = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return (d.toDateString() === today ? "Today" : d.toDateString() === new Date(Date.now() - 864e5).toDateString() ? "Yesterday" : day(at)) + ", " + time;
};

const s = StyleSheet.create({
  pad: { paddingHorizontal: 16, gap: 14 },
  card: { backgroundColor: C.card, borderRadius: 22, padding: 16 },
  row: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: 56, paddingVertical: 10 },
  button: { minHeight: 52, borderRadius: 17, paddingHorizontal: 12, paddingVertical: 8, flexDirection: "row", gap: 9, alignItems: "center", justifyContent: "center" },
  sheet: { maxHeight: "88%", flexGrow: 0, backgroundColor: "#19343a", borderTopLeftRadius: 28, borderTopRightRadius: 28 },
  toast: { position: "absolute", left: 14, right: 14, backgroundColor: "#f1f7f5", borderRadius: 16, paddingHorizontal: 16, paddingVertical: 13 },
});
