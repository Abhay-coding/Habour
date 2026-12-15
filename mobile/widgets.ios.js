import { ExtensionStorage } from "@bacons/apple-targets";
export async function publish(text) {
  const store = new ExtensionStorage("group.local.harbor.monitor");
  store.set("summary", text);
  ExtensionStorage.reloadWidget();
}
