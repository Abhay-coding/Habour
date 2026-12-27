// The harbour on top of Home. The boat is the server, and the water shows how full its disk is.
import React, { useEffect, useRef } from "react";
import { Animated, Easing, Image, View, useWindowDimensions } from "react-native";
import { useCalm } from "./ui";

const ART = {
  fine: [require("./art/fine-sky.webp"), require("./art/fine-back.webp"), require("./art/fine-boat.webp"), require("./art/fine-front.webp")],
  need: [require("./art/need-sky.webp"), require("./art/need-back.webp"), require("./art/need-boat.webp"), require("./art/need-front.webp")],
  off: [require("./art/off-sky.webp"), require("./art/off-back.webp"), require("./art/off-boat.webp"), require("./art/off-front.webp")],
};
// Native-driven animation needs React and React Native's renderer at the exact same version.
// They differ in this app, and it would crash, so these run in JavaScript.
const loop = (value, duration, easing) =>
  Animated.loop(Animated.timing(value, { toValue: 1, duration, easing, useNativeDriver: false, isInteraction: false }), { isInteraction: false });

export function Scene({ mood, full = 50, top = 0, children }) {
  const { width } = useWindowDimensions(), k = width / 390, calm = useCalm();
  const rock = useRef(new Animated.Value(0)).current, near = useRef(new Animated.Value(0)).current, far = useRef(new Animated.Value(0)).current;
  const [sky, back, boat, front] = ART[mood];
  const rough = mood === "need";
  useEffect(() => {
    for (const v of [rock, near, far]) v.setValue(0);
    if (calm) return;
    const all = Animated.parallel([
      loop(rock, rough ? 1900 : 5200, Easing.inOut(Easing.sin)),
      loop(near, rough ? 3600 : 9000, Easing.linear),
      loop(far, rough ? 5200 : 14000, Easing.linear),
    ]);
    all.start();
    return () => all.stop();
  }, [mood, calm]);
  // Wave pictures repeat every 65 points, so moving by 130 has no visible seam.
  const move = (value, from, to) => ({ transform: [{ translateX: value.interpolate({ inputRange: [0, 1], outputRange: [from * k, to * k] }) }] });
  const level = (50 - Math.max(0, Math.min(100, full))) * 0.24 * k;
  // Phones with a tall status bar get more sky, so the words stay above the boat.
  const extra = Math.max(0, top - 6 * k);
  const at = (y, left, w, h) => ({ position: "absolute", top: y * k + extra, left: left * k, width: w * k, height: h * k });
  return (
    <View style={{ height: 326 * k + extra, overflow: "hidden", backgroundColor: "#0c1a1e" }}>
      <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ position: "absolute", top: 0, left: 0, right: 0, bottom: 0 }}>
        <Image source={sky} fadeDuration={0} style={{ position: "absolute", top: 0, left: 0, width: 390 * k, height: 260 * k + extra }} />
        <View style={{ transform: [{ translateY: level }] }}>
          <Animated.Image source={back} fadeDuration={0} style={[at(203, 0, 520, 70), move(far, -130, 0)]} />
          <Animated.Image source={boat} fadeDuration={0} style={[at(130, 120, 130, 136), {
            transform: [
              { translateY: rock.interpolate({ inputRange: [0, 0.5, 1], outputRange: [0, 5 * k, 0] }) },
              { rotate: rock.interpolate({ inputRange: [0, 0.25, 0.75, 1], outputRange: ["0deg", rough ? "4deg" : "2deg", rough ? "-4deg" : "-1.5deg", "0deg"] }) },
            ],
          }]} />
          <Animated.Image source={front} fadeDuration={0} style={[at(236, 0, 520, 150), move(near, 0, -130)]} />
        </View>
      </View>
      {children}
    </View>
  );
}
