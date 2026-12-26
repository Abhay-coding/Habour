package io.github.abhaycoding.harbor.link

import android.content.Context
import android.util.Base64
import com.facebook.react.modules.network.OkHttpClientFactory
import com.facebook.react.modules.network.OkHttpClientProvider
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import okhttp3.OkHttpClient
import okhttp3.internal.tls.OkHostnameVerifier

/** Home servers are trusted by the key in their pairing code. Everything else keeps Android's checks. */
object Trust {
  @Volatile private var pins: Map<String, String> = emptyMap()
  @Volatile private var clients: List<OkHttpClient> = emptyList()

  private fun store(context: Context) = context.getSharedPreferences("harbor-link", Context.MODE_PRIVATE)

  fun load(context: Context) {
    pins = store(context).all.mapNotNull { (k, v) -> (v as? String)?.let { k to it } }.toMap()
  }

  /** Names are "address:port". A change drops connections made under the old rules. */
  @Synchronized fun set(context: Context, where: String, pin: String?) {
    if (pins[where] == pin) return
    val edit = store(context).edit()
    if (pin == null) edit.remove(where) else edit.putString(where, pin)
    check(edit.commit()) { "Cannot save trusted servers" }
    pins = if (pin == null) pins - where else pins + (where to pin)
    clients.forEach { it.connectionPool.evictAll() }
  }

  /** Prove who answers there before anything private is sent. */
  fun check(host: String, port: Int, pin: String, limit: Int): Boolean = try {
    Socket().use { plain ->
      plain.connect(InetSocketAddress(host, port), limit)
      plain.soTimeout = limit
      val context = SSLContext.getInstance("TLS")
      context.init(null, arrayOf(Only(pin)), null)
      (context.socketFactory.createSocket(plain, host, port, true) as SSLSocket).use {
        it.startHandshake()
        true
      }
    }
  } catch (e: Exception) {
    false
  }

  fun fingerprint(cert: X509Certificate): String = Base64.encodeToString(
    MessageDigest.getInstance("SHA-256").digest(cert.publicKey.encoded),
    Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)

  private class Only(private val pin: String) : X509TrustManager {
    override fun checkClientTrusted(chain: Array<out X509Certificate>?, type: String?) = throw CertificateException()
    override fun checkServerTrusted(chain: Array<out X509Certificate>?, type: String?) {
      if (chain.isNullOrEmpty() || fingerprint(chain[0]) != pin) throw CertificateException("This is not the server you paired")
    }
    override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
  }

  private class Factory(private val normal: SSLSocketFactory) : SSLSocketFactory() {
    override fun createSocket(socket: Socket, host: String, port: Int, close: Boolean): Socket {
      val pin = pins["$host:$port"] ?: return normal.createSocket(socket, host, port, close)
      val context = SSLContext.getInstance("TLS")
      context.init(null, arrayOf(Only(pin)), null)
      return context.socketFactory.createSocket(socket, host, port, close)
    }
    override fun getDefaultCipherSuites(): Array<String> = normal.defaultCipherSuites
    override fun getSupportedCipherSuites(): Array<String> = normal.supportedCipherSuites
    override fun createSocket(host: String, port: Int) = throw UnsupportedOperationException()
    override fun createSocket(host: String, port: Int, local: InetAddress, localPort: Int) = throw UnsupportedOperationException()
    override fun createSocket(host: InetAddress, port: Int) = throw UnsupportedOperationException()
    override fun createSocket(host: InetAddress, port: Int, local: InetAddress, localPort: Int) = throw UnsupportedOperationException()
  }

  // The certificate carries no address, so the key itself is what must match.
  private val names = HostnameVerifier { host, session ->
    val pin = pins["$host:${session.peerPort}"]
    if (pin == null) OkHostnameVerifier.verify(host, session)
    else fingerprint(session.peerCertificates[0] as X509Certificate) == pin
  }

  fun install() {
    val managers = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
    managers.init(null as KeyStore?)
    val system = managers.trustManagers.filterIsInstance<X509TrustManager>().first()
    val context = SSLContext.getInstance("TLS")
    context.init(null, arrayOf(system), null)
    val factory = Factory(context.socketFactory)
    OkHttpClientProvider.setOkHttpClientFactory(object : OkHttpClientFactory {
      override fun createNewNetworkModuleClient(): OkHttpClient =
        OkHttpClientProvider.createClientBuilder().sslSocketFactory(factory, system)
          .hostnameVerifier(names).followSslRedirects(false).build().also { clients = clients + it }
    })
  }
}
