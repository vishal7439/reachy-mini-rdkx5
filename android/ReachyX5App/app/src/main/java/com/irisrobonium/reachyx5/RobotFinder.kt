package com.irisrobonium.reachyx5

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelChildren
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import okhttp3.OkHttpClient
import okhttp3.Request
import java.net.Inet4Address
import java.net.NetworkInterface
import java.util.concurrent.TimeUnit

/**
 * Finds the RDK X5 brain on this phone's Wi-Fi or hotspot when it no longer answers at its saved
 * address (a phone hotspot often gives the board a new IP). Added in 0.3.
 *
 * It asks every address of the phone's own local networks (a.b.c.1 to a.b.c.254) for the brain's
 * plain page on the brain port. That page needs no token and says "Reachy X5 brain ... is running",
 * so the phone token is never sent to any other device while searching.
 */
class RobotFinder(
    base: OkHttpClient,
    /** Replaceable for tests: does this host run the Reachy X5 brain on this port? */
    private val isBrain: ((String, Int) -> Boolean)? = null,
) {
    private val probeClient = base.newBuilder()
        .connectTimeout(500, TimeUnit.MILLISECONDS)
        .readTimeout(800, TimeUnit.MILLISECONDS)
        .callTimeout(1500, TimeUnit.MILLISECONDS)
        .build()

    /** The phone's own IPv4 addresses on local networks: Wi-Fi, or its own hotspot. */
    fun localAddresses(): List<String> = try {
        NetworkInterface.getNetworkInterfaces().toList()
            .filter { it.isUp && !it.isLoopback }
            .flatMap { it.inetAddresses.toList() }
            .filterIsInstance<Inet4Address>()
            .filter { it.isSiteLocalAddress }
            .mapNotNull { it.hostAddress }
            .distinct()
    } catch (e: Exception) {
        emptyList()
    }

    /** GET / on the brain port: true when the answer is the Reachy X5 brain's page. */
    fun probe(host: String, port: Int): Boolean {
        isBrain?.let { return it(host, port) }
        return try {
            val request = Request.Builder().url("http://$host:$port/").get().build()
            probeClient.newCall(request).execute().use { response ->
                response.isSuccessful && (response.body?.string().orEmpty().startsWith(BRAIN_PAGE))
            }
        } catch (e: Exception) {
            false
        }
    }

    /** Searches the phone's local networks; returns the brain's IP address, or null. */
    suspend fun find(port: Int, preferred: String? = null, locals: List<String> = localAddresses()): String? =
        coroutineScope {
            val hosts = candidates(locals, preferred)
            if (hosts.isEmpty()) return@coroutineScope null
            val found = CompletableDeferred<String?>()
            val gate = Semaphore(PARALLEL)
            val jobs = hosts.map { host ->
                launch(Dispatchers.IO) {
                    gate.withPermit {
                        if (!found.isCompleted && probe(host, port)) found.complete(host)
                    }
                }
            }
            launch {
                jobs.joinAll()
                found.complete(null)
            }
            val result = found.await()
            coroutineContext.cancelChildren()
            result
        }

    companion object {
        const val BRAIN_PAGE = "Reachy X5 brain"
        private const val PARALLEL = 48

        /** Every other host of each local /24 network, the saved address first. */
        fun candidates(locals: List<String>, preferred: String? = null): List<String> {
            val result = LinkedHashSet<String>()
            val own = locals.toSet()
            if (!preferred.isNullOrBlank() && preferred !in own) result.add(preferred.trim())
            for (local in locals) {
                val parts = local.split(".")
                if (parts.size != 4) continue
                val prefix = parts.take(3).joinToString(".")
                for (last in 1..254) {
                    val host = "$prefix.$last"
                    if (host !in own) result.add(host)
                }
            }
            return result.toList()
        }
    }
}
