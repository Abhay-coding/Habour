package io.github.abhaycoding.harbor.link

import android.content.Context
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import java.io.File
import okhttp3.OkHttpClient

/** One small picture per video, made on this phone and kept in its cache. */
object Frames {
  private const val EDGE = 360

  fun folder(context: Context) = File(context.cacheDir, "frames")

  /** Null when there is no picture. With [fetch] off, only an earlier picture counts. */
  fun get(context: Context, client: OkHttpClient, url: String, headers: Map<String, String>, name: String, fetch: Boolean): Map<String, Any>? {
    if (!name.matches(Regex("[A-Za-z0-9._-]{1,120}"))) return null
    val folder = folder(context).apply { mkdirs() }
    val picture = File(folder, "$name.jpg")
    val length = File(folder, "$name.txt")
    if (!picture.isFile || !length.isFile) {
      if (!fetch) return null
      val part = File(folder, "$name.part")
      val source = Remote(client, url, headers)
      val reader = MediaMetadataRetriever()
      try {
        reader.setDataSource(source)
        val whole = (if (Build.VERSION.SDK_INT >= 27) reader.getScaledFrameAtTime(1_000_000, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, EDGE, EDGE) else null)
          ?: reader.getFrameAtTime(1_000_000) ?: return null
        val scale = minOf(1f, EDGE.toFloat() / minOf(whole.width, whole.height))
        val small = Bitmap.createScaledBitmap(whole, (whole.width * scale).toInt().coerceAtLeast(1), (whole.height * scale).toInt().coerceAtLeast(1), true)
        part.outputStream().use { small.compress(Bitmap.CompressFormat.JPEG, 80, it) }
        length.writeText(reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION) ?: "0")
        if (!part.renameTo(picture)) return null
      } catch (e: Exception) {
        return null // Damaged, not a video, or a format this phone cannot read.
      } finally {
        source.close()
        reader.release()
        part.delete()
      }
    }
    return mapOf("uri" to Uri.fromFile(picture).toString(), "length" to (length.readText().toDoubleOrNull() ?: 0.0))
  }
}
