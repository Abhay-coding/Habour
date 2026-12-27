package io.github.abhaycoding.harbor.link

import android.view.KeyEvent
import expo.modules.core.interfaces.ReactActivityHandler

/** Lends the volume buttons to the remote while its screen is open. */
object Keys : ReactActivityHandler {
  @Volatile var pressed: ((String) -> Unit)? = null

  private fun name(code: Int) = when (code) {
    KeyEvent.KEYCODE_VOLUME_UP -> "up"
    KeyEvent.KEYCODE_VOLUME_DOWN -> "down"
    else -> null
  }

  override fun onKeyDown(code: Int, event: KeyEvent?): Boolean {
    val send = pressed ?: return false
    val button = name(code) ?: return false
    // Holding a button down must not race through the slides.
    if (event == null || event.repeatCount == 0) send(button)
    return true
  }

  override fun onKeyUp(code: Int, event: KeyEvent?) = pressed != null && name(code) != null
}
