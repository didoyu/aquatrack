import android.content.Context
import com.facebook.react.modules.network.OkHttpClientProvider
import java.net.Inet4Address
import java.net.InetAddress
import java.net.Proxy
import java.net.UnknownHostException
import okhttp3.Dns

// Android's network security config has no CIDR syntax. Route private literals
// through an internal-only hostname, never sent to DNS. Django sees the real Host.
internal object AquaLan {
    private const val SUFFIX = ".aqua-ip.invalid"

    private fun privateV4(host: String): InetAddress? {
        val parts = host.split('.')
        if (parts.size != 4) return null
        val bytes = ByteArray(4)
        for ((i, part) in parts.withIndex()) {
            val octet = part.toIntOrNull() ?: return null
            if (octet !in 0..255 || part != octet.toString()) return null
            bytes[i] = octet.toByte()
        }
        return InetAddress.getByAddress(bytes).takeIf { it.isSiteLocalAddress }
    }

    private val resolver = object : Dns {
        override fun lookup(hostname: String): List<InetAddress> {
            if (hostname.endsWith(SUFFIX)) {
                return listOf(privateV4(hostname.removeSuffix(SUFFIX)) ?: throw UnknownHostException())
            }
            val answers = Dns.SYSTEM.lookup(hostname)
            if (!hostname.endsWith(".local")) return answers
            return answers.filter { it is Inet4Address && it.isSiteLocalAddress }
                .ifEmpty { throw UnknownHostException("No private IPv4 answer for local hub") }
        }
    }

    fun install(context: Context) {
        OkHttpClientProvider.setOkHttpClientFactory {
            OkHttpClientProvider.createClientBuilder(context)
                .dns(resolver)
                .addInterceptor { chain ->
                    val request = chain.request()
                    val url = request.url
                    if (url.isHttps) return@addInterceptor chain.proceed(request)
                    if (!url.encodedPath.startsWith("/api/")) throw java.io.IOException("Invalid hub route")
                    val lan = when {
                        url.host.endsWith(".local") -> request
                        privateV4(url.host) != null -> request.newBuilder()
                            .url(url.newBuilder().host(url.host + SUFFIX).build())
                            .header("Host", url.host + ":" + url.port).build()
                        else -> throw java.io.IOException("Invalid hub address")
                    }
                    chain.proceed(lan)
                }
                .addNetworkInterceptor { chain ->
                    val req = chain.request()
                    if (!req.url.isHttps) {
                        val route = chain.connection()?.route() ?: throw java.io.IOException("Missing LAN route")
                        if (route.proxy.type() != Proxy.Type.DIRECT || !route.socketAddress.address.isSiteLocalAddress) {
                            throw java.io.IOException("Direct LAN required")
                        }
                    }
                    val result = chain.proceed(req)
                    // React Native XHR does not honor Axios maxRedirects.
                    if (!req.url.isHttps && result.isRedirect) result.newBuilder().removeHeader("Location").build()
                    else result
                }
                .build()
        }
    }
}

