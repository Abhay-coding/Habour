package io.github.abhaycoding.harbor.link

import com.facebook.react.modules.network.OkHttpClientProvider
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.io.File
import java.io.IOException
import java.net.URI
import java.util.concurrent.TimeUnit
import okhttp3.Request

class LinkModule : Module() {
  private val client by lazy {
    OkHttpClientProvider.getOkHttpClient().newBuilder()
      .connectTimeout(10, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).build()
  }

  override fun definition() = ModuleDefinition {
    Name("HarborLink")
    Events("progress")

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
