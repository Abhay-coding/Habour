package io.github.abhaycoding.harbor.link

import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.OpenableColumns
import java.io.File
import java.io.IOException

/** Files and text handed over by other apps. They are copied first, because access to them ends. */
object Shared {
  private const val DONE = "harbor.taken"

  private fun folder(context: Context) = File(context.cacheDir, "outgoing")

  fun copy(context: Context, uri: Uri): Map<String, Any> {
    // Another app must not be able to name Harbor's own private files.
    if (uri.scheme != ContentResolver.SCHEME_CONTENT || uri.authority.orEmpty().startsWith(context.packageName))
      throw IOException("This file cannot be opened")
    var name = ""
    context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
      if (it.moveToFirst()) name = it.getString(0) ?: ""
    }
    val target = File(folder(context).apply { mkdirs() }, java.util.UUID.randomUUID().toString())
    try {
      val input = context.contentResolver.openInputStream(uri) ?: throw IOException("This file cannot be opened")
      input.use { from -> target.outputStream().use { from.copyTo(it, 65536) } }
    } catch (e: Exception) {
      target.delete()
      throw IOException("This file cannot be opened", e)
    }
    return mapOf("uri" to Uri.fromFile(target).toString(), "name" to name.ifEmpty { "file" }, "size" to target.length().toDouble())
  }

  private fun streams(intent: Intent): List<Uri> {
    val many = intent.action == Intent.ACTION_SEND_MULTIPLE
    return if (Build.VERSION.SDK_INT >= 33) {
      if (many) intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java).orEmpty()
      else listOfNotNull(intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java))
    } else @Suppress("DEPRECATION") {
      if (many) intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM).orEmpty()
      else listOfNotNull(intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))
    }
  }

  fun waiting(intent: Intent?) = intent != null &&
    (intent.action == Intent.ACTION_SEND || intent.action == Intent.ACTION_SEND_MULTIPLE) &&
    intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0 && !intent.getBooleanExtra(DONE, false)

  /** Answers once per share, so reopening the app does not offer the same files again. */
  fun take(context: Context, intent: Intent?): Map<String, Any>? {
    if (!waiting(intent)) return null
    intent!!.putExtra(DONE, true)
    val files = mutableListOf<Map<String, Any>>()
    var failed = 0
    for (uri in streams(intent).take(50)) try { files.add(copy(context, uri)) } catch (e: Exception) { failed++ }
    val text = if (files.isEmpty() && failed == 0) intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString().orEmpty() else ""
    return mapOf("files" to files, "text" to text.take(4096), "failed" to failed)
  }

  fun clear(context: Context) { folder(context).deleteRecursively() }
}
