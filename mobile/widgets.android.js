import React from "react";
import {
  registerWidgetTaskHandler,
  requestWidgetUpdate,
  FlexWidget,
  TextWidget,
} from "react-native-android-widget";
import * as Store from "expo-secure-store";

function content(text) {
  return (
    <FlexWidget
      clickAction="OPEN_APP"
      style={{
        width: "match_parent",
        height: "match_parent",
        backgroundColor: "#132824",
        borderRadius: 20,
        padding: 18,
        justifyContent: "center",
      }}
    >
      <TextWidget
        text="Harbor"
        style={{ color: "#6ce2bb", fontSize: 18, fontWeight: "bold" }}
      />
      <TextWidget text={text} style={{ color: "#ffffff", fontSize: 14 }} />
    </FlexWidget>
  );
}
registerWidgetTaskHandler(async ({ widgetAction, renderWidget }) => {
  if (widgetAction !== "WIDGET_DELETED")
    renderWidget(
      content((await Store.getItemAsync("summary")) || "Open app to check"),
    );
});
export async function publish(text) {
  await Store.setItemAsync("summary", text);
  await requestWidgetUpdate({
    widgetName: "HarborStatus",
    renderWidget: () => content(text),
  });
}
