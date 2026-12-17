import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import com.facebook.react.BaseReactPackage
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.NativeModule
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.module.model.ReactModuleInfo
import com.facebook.react.module.model.ReactModuleInfoProvider
import com.facebook.react.modules.core.DeviceEventManagerModule
import java.io.BufferedInputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors

internal class AquaUpdaterModule(
    reactContext: ReactApplicationContext,
) : ReactContextBaseJavaModule(reactContext) {

    companion object {
        const val NAME = "AquaUpdater"
        private const val EVENT_PROGRESS = "AquaUpdaterProgress"
        private const val MAX_REDIRECTS = 5
        private const val REPO_RELEASE_PREFIX = "/didoyu/aquatrack/releases/download/"
    }

    private val executor = Executors.newSingleThreadExecutor()

    override fun getName(): String = NAME

    @ReactMethod
    fun addListener(@Suppress("UNUSED_PARAMETER") eventName: String) {
        // Required for React Native NativeEventEmitter.
    }

    @ReactMethod
    fun removeListeners(@Suppress("UNUSED_PARAMETER") count: Double) {
        // Required for React Native NativeEventEmitter.
    }

    @ReactMethod
    fun canRequestPackageInstalls(promise: Promise) {
        try {
            val allowed = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                reactApplicationContext.packageManager.canRequestPackageInstalls()
            } else {
                true
            }
            promise.resolve(allowed)
        } catch (err: Exception) {
            promise.reject("PERMISSION_CHECK_FAILED", err.message, err)
        }
    }

    @ReactMethod
    fun openInstallPermissionSettings(promise: Promise) {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val intent = Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:${reactApplicationContext.packageName}"),
                ).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                reactApplicationContext.startActivity(intent)
            }
            promise.resolve(true)
        } catch (err: Exception) {
            promise.reject("SETTINGS_OPEN_FAILED", err.message, err)
        }
    }

    @ReactMethod
    fun downloadApk(urlString: String, expectedSha256: String?, promise: Promise) {
        executor.execute {
            var connection: HttpURLConnection? = null
            var tempFile: File? = null
            try {
                val initialUrl = URL(urlString)
                if (!isAllowedInitialUrl(initialUrl)) {
                    promise.reject("INVALID_URL", "Update URL must be an AquaTrack GitHub Release download.")
                    return@execute
                }

                connection = openSafeConnection(initialUrl)
                val status = connection.responseCode
                if (status !in 200..299) {
                    promise.reject("HTTP_ERROR", "Download failed with status $status.")
                    return@execute
                }

                val updatesDir = File(reactApplicationContext.cacheDir, "updates").apply { mkdirs() }
                updatesDir.listFiles()?.forEach { existing ->
                    if (existing.isFile) existing.delete()
                }

                val partFile = File(updatesDir, "AquaTrack-update.apk.part")
                tempFile = partFile
                val finalFile = File(updatesDir, "AquaTrack-update.apk")

                val totalBytes = connection.contentLengthLong
                val digest = MessageDigest.getInstance("SHA-256")
                var receivedBytes = 0L
                var lastEmitTime = 0L
                val headerBytes = ByteArray(4)
                var headerRead = 0

                BufferedInputStream(connection.inputStream).use { input ->
                    FileOutputStream(partFile).use { output ->
                        val buffer = ByteArray(16 * 1024)
                        while (true) {
                            val read = input.read(buffer)
                            if (read <= 0) break
                            if (headerRead < 4) {
                                val take = minOf(4 - headerRead, read)
                                System.arraycopy(buffer, 0, headerBytes, headerRead, take)
                                headerRead += take
                            }
                            output.write(buffer, 0, read)
                            digest.update(buffer, 0, read)
                            receivedBytes += read

                            val now = System.currentTimeMillis()
                            if (now - lastEmitTime >= 100 || (totalBytes > 0 && receivedBytes >= totalBytes)) {
                                lastEmitTime = now
                                emitProgress(receivedBytes, totalBytes)
                            }
                        }
                        output.flush()
                    }
                }

                if (receivedBytes < 1024 || headerRead < 4 ||
                    headerBytes[0] != 0x50.toByte() || headerBytes[1] != 0x4B.toByte() ||
                    headerBytes[2] != 0x03.toByte() || headerBytes[3] != 0x04.toByte()
                ) {
                    partFile.delete()
                    promise.reject("INVALID_APK", "Downloaded file is not a valid Android APK.")
                    return@execute
                }

                val actualSha256 = digest.digest().joinToString("") { "%02x".format(it) }
                val expectedClean = expectedSha256?.trim()?.lowercase()?.takeIf { it.isNotEmpty() }
                if (expectedClean != null && actualSha256 != expectedClean) {
                    partFile.delete()
                    promise.reject("CHECKSUM_MISMATCH", "Downloaded APK checksum did not match release notes.")
                    return@execute
                }

                val pkgInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    reactApplicationContext.packageManager.getPackageArchiveInfo(
                        partFile.absolutePath,
                        PackageManager.PackageInfoFlags.of(0),
                    )
                } else {
                    @Suppress("DEPRECATION")
                    reactApplicationContext.packageManager.getPackageArchiveInfo(partFile.absolutePath, 0)
                }
                if (pkgInfo == null || pkgInfo.packageName != reactApplicationContext.packageName) {
                    partFile.delete()
                    promise.reject("PACKAGE_MISMATCH", "Downloaded APK does not match AquaTrack.")
                    return@execute
                }

                if (finalFile.exists()) finalFile.delete()
                if (!partFile.renameTo(finalFile)) {
                    partFile.delete()
                    promise.reject("FILE_ERROR", "Could not prepare downloaded APK.")
                    return@execute
                }
                tempFile = null

                emitProgress(receivedBytes, if (totalBytes > 0) totalBytes else receivedBytes)

                val result = Arguments.createMap().apply {
                    putString("path", finalFile.absolutePath)
                    putString("sha256", actualSha256)
                    putDouble("bytes", receivedBytes.toDouble())
                }
                promise.resolve(result)
            } catch (err: Exception) {
                tempFile?.delete()
                promise.reject("DOWNLOAD_FAILED", err.message ?: "Could not download update.", err)
            } finally {
                connection?.disconnect()
            }
        }
    }

    @ReactMethod
    fun installApk(filePath: String, promise: Promise) {
        try {
            val updatesDir = File(reactApplicationContext.cacheDir, "updates").canonicalFile
            val apkFile = File(filePath).canonicalFile
            if (!apkFile.path.startsWith(updatesDir.path + File.separator) || !apkFile.isFile) {
                promise.reject("INVALID_FILE", "Update APK file not found.")
                return
            }

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
                !reactApplicationContext.packageManager.canRequestPackageInstalls()
            ) {
                promise.reject(
                    "INSTALL_PERMISSION_REQUIRED",
                    "Allow AquaTrack to install updates in Android Settings.",
                )
                return
            }

            val authority = "${reactApplicationContext.packageName}.aquatrack.updater"
            val contentUri = FileProvider.getUriForFile(reactApplicationContext, authority, apkFile)
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(contentUri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            reactApplicationContext.startActivity(intent)
            promise.resolve(true)
        } catch (err: Exception) {
            promise.reject("INSTALL_FAILED", err.message ?: "Could not launch installer.", err)
        }
    }

    private fun isAllowedInitialUrl(url: URL): Boolean {
        return url.protocol.equals("https", ignoreCase = true) &&
            url.host.equals("github.com", ignoreCase = true) &&
            url.path.startsWith(REPO_RELEASE_PREFIX)
    }

    private fun isAllowedRedirectUrl(url: URL): Boolean {
        if (!url.protocol.equals("https", ignoreCase = true)) return false
        val host = url.host.lowercase()
        return host == "github.com" || host.endsWith(".githubusercontent.com")
    }

    private fun openSafeConnection(initialUrl: URL): HttpURLConnection {
        var currentUrl = initialUrl
        for (hop in 0..MAX_REDIRECTS) {
            val conn = (currentUrl.openConnection() as HttpURLConnection).apply {
                instanceFollowRedirects = false
                connectTimeout = 15_000
                readTimeout = 30_000
                setRequestProperty("User-Agent", "AquaTrack-Android-Updater")
                setRequestProperty("Accept", "application/octet-stream")
            }
            val code = conn.responseCode
            if (code in 300..399) {
                val location = conn.getHeaderField("Location")
                conn.disconnect()
                if (location.isNullOrBlank()) throw IllegalStateException("Redirect missing Location header.")
                val nextUrl = URL(currentUrl, location)
                if (!isAllowedRedirectUrl(nextUrl)) {
                    throw SecurityException("Blocked redirect to untrusted host: ${nextUrl.host}")
                }
                currentUrl = nextUrl
                continue
            }
            return conn
        }
        throw IllegalStateException("Too many redirects while downloading update.")
    }

    private fun emitProgress(received: Long, total: Long) {
        if (!reactApplicationContext.hasActiveReactInstance()) return
        val progress = if (total > 0) (received.toDouble() / total.toDouble()).coerceIn(0.0, 1.0) else -1.0
        val payload = Arguments.createMap().apply {
            putDouble("received", received.toDouble())
            putDouble("total", total.toDouble())
            putDouble("progress", progress)
        }
        reactApplicationContext
            .getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
            .emit(EVENT_PROGRESS, payload)
    }
}

internal class AquaUpdaterPackage : BaseReactPackage() {
    override fun getModule(name: String, reactContext: ReactApplicationContext): NativeModule? {
        return if (name == AquaUpdaterModule.NAME) AquaUpdaterModule(reactContext) else null
    }

    override fun getReactModuleInfoProvider(): ReactModuleInfoProvider {
        return ReactModuleInfoProvider {
            mapOf(
                AquaUpdaterModule.NAME to ReactModuleInfo(
                    AquaUpdaterModule.NAME,
                    AquaUpdaterModule::class.java.name,
                    false,
                    false,
                    false,
                    false,
                ),
            )
        }
    }
}
