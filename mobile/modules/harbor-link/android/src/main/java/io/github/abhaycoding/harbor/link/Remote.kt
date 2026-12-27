package io.github.abhaycoding.harbor.link

import android.media.MediaDataSource
import java.io.IOException
import java.util.concurrent.TimeUnit
import okhttp3.Call
import okhttp3.OkHttpClient
import okhttp3.Request

/** A file on the laptop, read in blocks. Playing starts long before all of it has arrived. */
class Remote(client: OkHttpClient, private val url: String, private val headers: Map<String, String>) : MediaDataSource() {
  // The shared connection waits forever. A laptop that went to sleep never answers.
  private val client = client.newBuilder().connectTimeout(6, TimeUnit.SECONDS).readTimeout(12, TimeUnit.SECONDS).build()

  private class Refused(message: String) : IOException(message)

  private val blocks = object : LinkedHashMap<Long, ByteArray>(20, 0.75f, true) {
    override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Long, ByteArray>) = size > KEPT
  }
  private var length = -1L
  @Volatile private var closed = false
  @Volatile private var call: Call? = null

  /** Why reading stopped: "gone", "old" or "lost". Empty while all is well. */
  @Volatile var failure = ""
    private set

  @Synchronized override fun getSize(): Long {
    if (length < 0) block(0)
    return length
  }

  @Synchronized override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
    if (size == 0) return 0
    if (position < 0 || position >= getSize()) return -1
    val data = block(position / BLOCK)
    val from = (position % BLOCK).toInt()
    val count = minOf(size, data.size - from)
    if (count <= 0) return -1
    System.arraycopy(data, from, buffer, offset, count)
    return count
  }

  private fun block(number: Long): ByteArray {
    blocks[number]?.let { return it }
    var last: IOException? = null
    for (wait in longArrayOf(0, 400, 1500)) {
      if (closed) throw IOException("Closed")
      if (wait > 0) Thread.sleep(wait)
      try {
        return fetch(number).also { blocks[number] = it }
      } catch (e: Refused) {
        failure = e.message!!
        throw e
      } catch (e: IOException) {
        last = e
      }
    }
    if (!closed) failure = "lost"
    throw last!!
  }

  private fun fetch(number: Long): ByteArray {
    val start = number * BLOCK
    val request = Request.Builder().url(url).apply { headers.forEach { (k, v) -> header(k, v) } }
      .header("Range", "bytes=$start-${start + BLOCK - 1}").build()
    val next = client.newCall(request)
    call = next
    if (closed) throw IOException("Closed")
    next.execute().use { response ->
      // A Harbor from before 0.2.41 sends the whole file instead of the part.
      if (response.code == 200) throw Refused("old")
      if (response.code != 206) throw if (response.code >= 500) IOException("Busy") else Refused("gone")
      val total = response.header("Content-Range")?.substringAfterLast('/')?.toLongOrNull() ?: throw Refused("old")
      if (length >= 0 && total != length) throw Refused("gone")
      val data = response.body!!.bytes()
      if (data.size.toLong() != minOf(BLOCK, total - start)) throw IOException("Cut short")
      length = total
      return data
    }
  }

  // Never waits for a read, so closing the screen is immediate.
  override fun close() {
    closed = true
    call?.cancel()
  }

  private companion object {
    const val BLOCK = 512L * 1024
    const val KEPT = 16
  }
}
