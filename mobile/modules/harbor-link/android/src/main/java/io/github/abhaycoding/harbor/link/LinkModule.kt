package io.github.abhaycoding.harbor.link

import android.content.Intent
import android.net.Uri
import android.view.WindowInsets
import android.view.WindowManager
import android.os.Build
import com.facebook.react.modules.network.OkHttpClientProvider
import expo.modules.kotlin.Promise
import expo.modules.kotlin.functions.Queues
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.io.File
import java.io.IOException
import java.net.URI
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import okhttp3.Request

class LinkModule : Module() {
  private val client by lazy {
    OkHttpClientProvider.getOkHttpClient().newBuilder()
      .connectTimeout(10, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).build()
  }

  // Video pictures take a while, so they never hold up anything else.
  private val pictures = Executors.newFixedThreadPool(2)

  // The newest intent. Android keeps handing out the one that started the app.
  private var latest: Intent? = null

  private fun awake(on: Boolean) {
    val flag = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
    appContext.currentActivity?.window?.let { if (on) it.addFlags(flag) else it.clearFlags(flag) }
  }

  override fun definition() = ModuleDefinition {
    Name("HarborLink")
    Events("progress", "shared", "button")

    OnNewIntent { intent ->
      latest = intent
      if (Shared.waiting(intent)) sendEvent("shared", emptyMap<String, Any>())
    }

    // Closing Harbor with Back makes a new activity, and then its own intent is the newer one.
    AsyncFunction("shared") {
      Shared.take(appContext.reactContext!!, listOf(latest, appContext.currentActivity?.intent).firstOrNull { Shared.waiting(it) })
    }

    AsyncFunction("copy") { uri: String -> Shared.copy(appContext.reactContext!!, Uri.parse(uri)) }

    Function("clip") { text: String ->
      val board = appContext.reactContext!!.getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
      board.setPrimaryClip(android.content.ClipData.newPlainText("Harbor", text))
    }

    // Read only when someone taps for it.
    Function("board") {
      val board = appContext.reactContext!!.getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
      board.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(appContext.reactContext!!)?.toString() ?: ""
    }

    // While the remote is open the volume buttons steer the laptop and the screen stays on.
    AsyncFunction("buttons") { on: Boolean ->
      Keys.pressed = if (on) { name -> sendEvent("button", mapOf("name" to name)) } else null
      awake(on)
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("awake") { on: Boolean -> awake(on) }.runOnQueue(Queues.MAIN)

    AsyncFunction("wake") { host: String, cards: List<String> -> Finder.wake(host, cards) }

    AsyncFunction("clear") { Shared.clear(appContext.reactContext!!) }

    // Screens draw behind the system bars, so they need to know how tall those are.
    Function("insets") {
      val view = appContext.currentActivity?.window?.decorView
      val found = view?.rootWindowInsets
      val scale = view?.resources?.displayMetrics?.density ?: 1f
      if (found == null) mapOf("top" to 32.0, "bottom" to 24.0)
      else if (Build.VERSION.SDK_INT >= 30) {
        val bars = found.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
        mapOf("top" to bars.top / scale.toDouble(), "bottom" to bars.bottom / scale.toDouble())
      } else @Suppress("DEPRECATION")
        mapOf("top" to found.systemWindowInsetTop / scale.toDouble(), "bottom" to found.systemWindowInsetBottom / scale.toDouble())
    }

    AsyncFunction("frame") { url: String, headers: Map<String, String>, name: String, fetch: Boolean, promise: Promise ->
      pictures.execute {
        promise.resolve(try { Frames.get(appContext.reactContext!!, client, url, headers, name, fetch) } catch (e: Exception) { null })
      }
    }

    AsyncFunction("clearFrames") { Frames.folder(appContext.reactContext!!).deleteRecursively() }

    OnDestroy {
      Keys.pressed = null
      pictures.shutdownNow()
    }

    View(PlayerView::class) {
      Events("onState")
      Prop("url") { view: PlayerView, url: String -> view.url = url }
      Prop("headers") { view: PlayerView, headers: Map<String, String> -> view.headers = headers }
      OnViewDidUpdateProps { view: PlayerView -> view.update() }
      OnViewDestroys { view: PlayerView -> view.drop() }
      AsyncFunction("play") { view: PlayerView -> view.play() }
      AsyncFunction("pause") { view: PlayerView -> view.pause() }
      AsyncFunction("seek") { view: PlayerView, to: Double -> view.seek(to.toInt()) }
    }

    Function("trust") { where: String, pin: String? -> Trust.set(appContext.reactContext!!, where, pin) }

    AsyncFunction("check") { host: String, port: Int, pin: String, limit: Int -> Trust.check(host, port, pin, limit) }

    AsyncFunction("find") { host: String, port: Int, pin: String -> Finder.find(host, port, pin) }

    Function("near") { host: String -> Finder.near(host) }

    AsyncFunction("download") { url: String, target: String, headers: Map<String, String> ->
      val request = Request.Builder().url(url).apply { headers.forEach { (k, v) -> header(k, v) } }.build()
      val file = File(URI(target))
      client.newCall(request).execute().use { response ->
        if (!response.isSuccessful) return@AsyncFunction response.code
        var total = 0L
        var shown = 0L
        file.outputStream().use { out ->
          val input = response.body!!.byteStream()
          val buffer = ByteArray(65536)
          while (true) {
            val n = input.read(buffer)
            if (n < 0) break
            out.write(buffer, 0, n)
            total += n
            if (total - shown > 1048576) { shown = total; sendEvent("progress", mapOf("url" to url, "bytes" to total.toDouble())) }
          }
        }
        val expected = response.header("Content-Length")?.toLongOrNull()
        if (expected != null && expected != total) { file.delete(); throw IOException("The download was cut short") }
        response.code
      }
    }
  }
}
