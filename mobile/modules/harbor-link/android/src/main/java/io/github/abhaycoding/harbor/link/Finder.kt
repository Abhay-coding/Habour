package io.github.abhaycoding.harbor.link

import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InterfaceAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException
import java.security.MessageDigest

/** Finds a paired server again after the router gave it another address. */
object Finder {
  private fun networks(): List<InterfaceAddress> =
    NetworkInterface.getNetworkInterfaces().toList()
      .filter { it.isUp && !it.isLoopback && !it.isPointToPoint }
      .flatMap { it.interfaceAddresses }
      .filter { it.address is Inet4Address }

  private fun number(address: InetAddress) =
    address.address.fold(0L) { sum, byte -> (sum shl 8) or (byte.toLong() and 0xff) }

  /** Whether this phone is on a network that contains the saved address. */
  fun near(host: String): Boolean = try {
    val target = number(InetAddress.getByName(host))
    networks().any {
      val rest = 32 - it.networkPrefixLength
      rest in 1..31 && (number(it.address) shr rest) == (target shr rest)
    }
  } catch (e: Exception) {
    false
  }

  /** The standard wake-up call: six bytes of FF, then the card's own number sixteen times. */
  fun wake(host: String, cards: List<String>): Boolean {
    val calls = cards.filter { Regex("([0-9a-f]{2}:){5}[0-9a-f]{2}").matches(it) }.map { card ->
      val number = card.split(":").map { it.toInt(16).toByte() }.toByteArray()
      ByteArray(6) { -1 } + ByteArray(96) { number[it % 6] }
    }
    val targets = networks().mapNotNull { it.broadcast }.toMutableSet()
    try { targets.add(InetAddress.getByName(host)) } catch (e: Exception) { }
    var sent = false
    DatagramSocket().use { socket ->
      socket.broadcast = true
      repeat(3) {
        for (call in calls) for (target in targets) {
          try { socket.send(DatagramPacket(call, call.size, target, 9)); sent = true } catch (e: Exception) { }
        }
        Thread.sleep(150)
      }
    }
    return sent
  }

  /** Ask the local network. An answer counts only when its key matches. */
  fun find(host: String, port: Int, pin: String): String? = try {
    // Only a server that knows this phone's code recognizes the question.
    val tag = MessageDigest.getInstance("SHA-256").digest("harbor find $pin".toByteArray())
      .take(16).joinToString("") { "%02x".format(it) }
    val message = "harbor? $tag".toByteArray()
    val targets = networks().mapNotNull { it.broadcast }.toMutableSet().apply { add(InetAddress.getByName(host)) }
    val asked = mutableSetOf<String>()
    var found: String? = null
    DatagramSocket().use { socket ->
      socket.broadcast = true
      for (attempt in 1..3) {
        for (target in targets) {
          try { socket.send(DatagramPacket(message, message.size, target, port)) } catch (e: Exception) { }
        }
        val end = System.nanoTime() + 700_000_000L
        while (found == null && asked.size < 6) {
          val left = ((end - System.nanoTime()) / 1_000_000L).toInt()
          if (left <= 0) break
          socket.soTimeout = left
          val packet = DatagramPacket(ByteArray(64), 64)
          try { socket.receive(packet) } catch (e: SocketTimeoutException) { break }
          val answer = String(packet.data, 0, packet.length, Charsets.US_ASCII)
          val there = Regex("harbor! ([0-9]{1,5})").matchEntire(answer)?.groupValues?.get(1)?.toInt() ?: continue
          val address = packet.address.hostAddress ?: continue
          if (there !in 1..65535 || !packet.address.isSiteLocalAddress || !asked.add("$address:$there")) continue
          if (Trust.check(address, there, pin, 2000)) found = "$address:$there"
        }
        if (found != null) break
      }
    }
    found
  } catch (e: Exception) {
    null
  }
}
