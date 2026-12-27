package io.github.abhaycoding.harbor.link

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.SurfaceTexture
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.view.Surface
import android.view.TextureView
import android.view.View
import com.facebook.react.modules.network.OkHttpClientProvider
import expo.modules.kotlin.AppContext
import expo.modules.kotlin.viewevent.EventDispatcher
import expo.modules.kotlin.views.ExpoView

/** Plays a video or a song from the laptop with the phone's own player. It stops when it leaves the screen. */
class PlayerView(context: Context, appContext: AppContext) : ExpoView(context, appContext), TextureView.SurfaceTextureListener {
  private val onState by EventDispatcher()
  private val texture = TextureView(context).also { it.surfaceTextureListener = this }
  private val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
  private var surface: Surface? = null
  private var player: MediaPlayer? = null
  private var remote: Remote? = null
  private var ready = false
  private var wanted = true
  private var waiting = true
  private var ended = false
  private var problem = ""
  private var from = 0
  private var here = 0
  private var stuck = false
  private var wide = 0
  private var high = 0

  var url = ""
  var headers: Map<String, String> = emptyMap()
  private var loaded = ""

  private val focus = AudioManager.OnAudioFocusChangeListener { if (it < 0) pause() }
  // Unplugged headphones must not turn into a loudspeaker.
  private val noisy = object : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = pause()
  }
  private var listening = false
  private val tick = object : Runnable {
    override fun run() {
      // The player does not say that it ran out of data, but its clock stands still.
      if (ready) {
        val at = player?.currentPosition ?: 0
        stuck = player?.isPlaying == true && at == here
        here = at
      }
      report()
      postDelayed(this, 500)
    }
  }

  init {
    setBackgroundColor(0)
    addView(texture)
  }

  fun update() {
    if (url != loaded) { from = 0; here = 0; wide = 0; high = 0; wanted = true; load() }
  }

  private fun load() {
    drop()
    loaded = url
    if (url.isEmpty() || !isAttachedToWindow) { loaded = ""; return }
    waiting = true; stuck = false; ended = false; problem = ""
    val source = Remote(OkHttpClientProvider.getOkHttpClient(), url, headers)
    val next = MediaPlayer()
    remote = source
    player = next
    next.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MOVIE).build())
    next.setOnPreparedListener {
      ready = true; waiting = false
      if (from > 0) it.seekTo(from)
      if (wanted) play() else report()
    }
    next.setOnVideoSizeChangedListener { _, w, h -> if (w > 0 && h > 0) { wide = w; high = h }; place(); report() }
    next.setOnInfoListener { _, what, _ ->
      when (what) {
        MediaPlayer.MEDIA_INFO_BUFFERING_START -> waiting = true
        MediaPlayer.MEDIA_INFO_BUFFERING_END, MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START -> waiting = false
        805 -> fail("format") // Sound only: this phone cannot show the picture.
      }
      report()
      false
    }
    next.setOnCompletionListener { ended = true; wanted = false; quiet(); report() }
    next.setOnErrorListener { _, _, _ -> fail(source.failure.ifEmpty { "format" }); true }
    try {
      surface?.let(next::setSurface)
      next.setDataSource(source)
      next.prepareAsync()
      removeCallbacks(tick)
      post(tick)
    } catch (e: Exception) {
      fail(source.failure.ifEmpty { "format" })
    }
  }

  private fun fail(why: String) {
    // Trying again goes on from the same moment.
    if (here > 0) from = here
    drop()
    problem = why
    report()
  }

  fun play() {
    wanted = true
    val now = player
    if (now == null) { if (problem.isNotEmpty() && url.isNotEmpty()) load(); return }
    if (!ready) return
    @Suppress("DEPRECATION")
    if (audio.requestAudioFocus(focus, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) { wanted = false; report(); return }
    if (!listening) { context.registerReceiver(noisy, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY)); listening = true }
    ended = false
    now.start()
    keepScreenOn = now.videoWidth > 0
    report()
  }

  fun pause() {
    wanted = false
    if (ready && player?.isPlaying == true) player?.pause()
    quiet()
    report()
  }

  fun seek(to: Int) {
    if (!ready) { from = to; return }
    ended = false; from = 0
    player?.seekTo(to.coerceIn(0, maxOf(0, player!!.duration)))
    report()
  }

  private fun quiet() {
    keepScreenOn = false
    @Suppress("DEPRECATION") audio.abandonAudioFocus(focus)
    if (listening) { context.unregisterReceiver(noisy); listening = false }
  }

  fun drop() {
    removeCallbacks(tick)
    // Close first. Releasing would otherwise wait for a slow network.
    remote?.close()
    player?.release()
    player = null; remote = null; ready = false
    quiet()
  }

  private fun report() {
    val now = player.takeIf { ready }
    onState(mapOf(
      "playing" to (now?.isPlaying == true), "waiting" to ((waiting || stuck) && problem.isEmpty()), "ended" to ended, "problem" to problem,
      "at" to (now?.currentPosition ?: from).toDouble(), "length" to (now?.duration ?: 0).coerceAtLeast(0).toDouble(), "video" to ((now?.videoWidth ?: 0) > 0)
    ))
  }

  /** Fits the picture inside this view without stretching it. */
  private fun place() {
    var width = this.width
    var height = this.height
    if (wide > 0 && high > 0) if (width * high > height * wide) width = height * wide / high else height = width * high / wide
    texture.measure(MeasureSpec.makeMeasureSpec(width, MeasureSpec.EXACTLY), MeasureSpec.makeMeasureSpec(height, MeasureSpec.EXACTLY))
    val x = (this.width - width) / 2
    val y = (this.height - height) / 2
    texture.layout(x, y, x + width, y + height)
  }

  override fun onLayout(changed: Boolean, l: Int, t: Int, r: Int, b: Int) = place()

  override fun onAttachedToWindow() {
    super.onAttachedToWindow()
    if (url.isNotEmpty() && player == null) load()
  }

  override fun onDetachedFromWindow() {
    drop()
    loaded = ""
    super.onDetachedFromWindow()
  }

  // Another app, or a locked phone, is in front.
  override fun onWindowVisibilityChanged(visibility: Int) {
    super.onWindowVisibilityChanged(visibility)
    if (visibility != View.VISIBLE) pause()
  }

  override fun onSurfaceTextureAvailable(texture: SurfaceTexture, width: Int, height: Int) {
    surface = Surface(texture)
    player?.setSurface(surface)
  }

  override fun onSurfaceTextureDestroyed(texture: SurfaceTexture): Boolean {
    player?.setSurface(null)
    surface?.release()
    surface = null
    return true
  }

  override fun onSurfaceTextureSizeChanged(texture: SurfaceTexture, width: Int, height: Int) {}
  override fun onSurfaceTextureUpdated(texture: SurfaceTexture) {}
}
