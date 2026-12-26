package io.github.abhaycoding.harbor.clock

import expo.modules.kotlin.functions.Coroutine
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import kotlinx.coroutines.delay

/** React Native pauses its timers while no screen has been opened. This one keeps running. */
class ClockModule : Module() {
  override fun definition() = ModuleDefinition {
    Name("HarborClock")
    AsyncFunction("wait") Coroutine { milliseconds: Int -> delay(milliseconds.toLong()) }
  }
}
