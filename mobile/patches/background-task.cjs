// Runs after npm install. expo-background-task cancels its own job when that
// job is what started the app, so nothing ran while Harbor was closed.
const fs = require("node:fs");
const path = require("node:path");

const file = path.join(
  path.dirname(require.resolve("expo-background-task/package.json")),
  "android/src/main/java/expo/modules/backgroundtask/BackgroundTaskScheduler.kt",
);
const changes = [
  [
    `      runBlocking {
        scheduleWorker(context, context.packageName)
      }`,
    `      runBlocking {
        // Harbor: a cold start registers again, even one made by the job itself.
        if (!isWorkerRunning(context)) scheduleWorker(context, context.packageName)
      }`,
  ],
  [
    "      return workInfos.firstOrNull()\n",
    "      return workInfos.firstOrNull { !it.state.isFinished } ?: workInfos.firstOrNull()\n",
  ],
];
let code = fs.readFileSync(file, "utf8").replace(/\r\n/g, "\n");
for (const [before, after] of changes) {
  if (code.includes(after)) continue;
  if (code.split(before).length !== 2)
    throw Error("expo-background-task changed. Check whether Harbor's fix is still needed.");
  code = code.replace(before, () => after);
}
fs.writeFileSync(file, code);
