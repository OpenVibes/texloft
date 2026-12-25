package com.openvibes.texloft

import java.io.File
import java.security.MessageDigest
import org.json.JSONArray
import org.json.JSONObject

/**
 * Disk-backed LRU cache for offline PDFs and source files.
 * Enforces [maxBytes] by evicting least-recently-used entries.
 */
class LruDiskCache(
    private val dir: File,
    @Volatile var maxBytes: Long = DEFAULT_MAX_BYTES,
) {
    private val indexFile = File(dir, "index.json")
    private val lock = Any()

    data class Entry(
        val key: String,
        val fileName: String,
        val size: Long,
        var lastUsedMs: Long,
        val pinned: Boolean = false,
    )

    private val entries = linkedMapOf<String, Entry>()

    init {
        dir.mkdirs()
        loadIndex()
    }

    private fun safeFileName(key: String): String {
        val md = MessageDigest.getInstance("SHA-256").digest(key.toByteArray())
        return md.joinToString("") { "%02x".format(it) }
    }

    private fun loadIndex() {
        synchronized(lock) {
            entries.clear()
            if (!indexFile.exists()) return
            runCatching {
                val arr = JSONArray(indexFile.readText())
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    val key = o.str("key")
                    val fn = o.str("file")
                    val f = File(dir, fn)
                    if (key.isNotEmpty() && f.exists()) {
                        entries[key] = Entry(
                            key = key,
                            fileName = fn,
                            size = f.length(),
                            lastUsedMs = o.optLong("used", f.lastModified()),
                            pinned = o.optBoolean("pinned"),
                        )
                    }
                }
            }
        }
    }

    private fun saveIndexLocked() {
        val arr = JSONArray()
        for (e in entries.values) {
            arr.put(
                json(
                    "key" to e.key,
                    "file" to e.fileName,
                    "size" to e.size,
                    "used" to e.lastUsedMs,
                    "pinned" to e.pinned,
                )
            )
        }
        val tmp = File(dir, "index.json.tmp")
        tmp.writeText(arr.toString())
        tmp.renameTo(indexFile)
    }

    fun put(key: String, bytes: ByteArray, pinned: Boolean = false, nowMs: Long = System.currentTimeMillis()): File =
        synchronized(lock) {
            dir.mkdirs()
            val fn = safeFileName(key)
            val target = File(dir, fn)
            target.writeBytes(bytes)
            entries[key] = Entry(
                key = key,
                fileName = fn,
                size = bytes.size.toLong(),
                lastUsedMs = nowMs,
                pinned = pinned || (entries[key]?.pinned == true),
            )
            evictLocked(protectedKey = key)
            saveIndexLocked()
            target
        }

    fun getFile(key: String, nowMs: Long = System.currentTimeMillis()): File? =
        synchronized(lock) {
            val e = entries[key] ?: return null
            val f = File(dir, e.fileName)
            if (!f.exists()) {
                entries.remove(key)
                saveIndexLocked()
                return null
            }
            e.lastUsedMs = nowMs
            saveIndexLocked()
            f
        }

    fun getBytes(key: String, nowMs: Long = System.currentTimeMillis()): ByteArray? =
        getFile(key, nowMs)?.readBytes()

    fun has(key: String): Boolean = synchronized(lock) {
        val e = entries[key] ?: return false
        File(dir, e.fileName).exists()
    }

    fun totalBytes(): Long = synchronized(lock) { entries.values.sumOf { it.size } }

    fun entryCount(): Int = synchronized(lock) { entries.size }

    fun setLimit(bytes: Long) = synchronized(lock) {
        maxBytes = bytes.coerceAtLeast(1L)
        evictLocked(protectedKey = null)
        saveIndexLocked()
    }

    fun clear() = synchronized(lock) {
        for (e in entries.values) File(dir, e.fileName).delete()
        entries.clear()
        saveIndexLocked()
    }

    private fun evictLocked(protectedKey: String?) {
        var total = entries.values.sumOf { it.size }
        if (total <= maxBytes) return
        // First evict unpinned entries in LRU order, then oldest pinned entries if still over cap
        val unpinned = entries.values
            .filter { !it.pinned && it.key != protectedKey }
            .sortedBy { it.lastUsedMs }
        for (e in unpinned) {
            if (total <= maxBytes) break
            File(dir, e.fileName).delete()
            entries.remove(e.key)
            total -= e.size
        }
        if (total > maxBytes) {
            val pinned = entries.values
                .filter { it.pinned && it.key != protectedKey }
                .sortedBy { it.lastUsedMs }
            for (e in pinned) {
                if (total <= maxBytes) break
                File(dir, e.fileName).delete()
                entries.remove(e.key)
                total -= e.size
            }
        }
    }

    companion object {
        const val DEFAULT_MAX_BYTES = 500L * 1024L * 1024L
    }
}

// ------------------------------------------------------------------ Offline drafts

data class OfflineDraft(
    val versionId: Int,
    val path: String,
    val text: String,
    val baseSha: String?,
    val updatedAtMs: Long,
) {
    fun toJson() = json(
        "version_id" to versionId,
        "path" to path,
        "text" to text,
        "base_sha" to baseSha,
        "updated_at_ms" to updatedAtMs,
    )

    companion object {
        fun from(j: JSONObject) = OfflineDraft(
            versionId = j.optInt("version_id"),
            path = j.str("path"),
            text = j.str("text"),
            baseSha = j.optStr("base_sha"),
            updatedAtMs = j.optLong("updated_at_ms"),
        )
    }
}

enum class DraftSyncAction {
    ALREADY_SYNCED,
    CAN_SAVE,
    CONFLICT,
}

/**
 * Pure conflict-check rule for syncing an offline draft back to the server.
 */
fun classifyDraftSync(
    draft: OfflineDraft,
    serverSha: String?,
    serverText: String?,
): DraftSyncAction {
    if (serverText != null && serverText == draft.text) return DraftSyncAction.ALREADY_SYNCED
    // Without a known starting point an existing file is never overwritten silently.
    if (serverSha == null || serverSha == draft.baseSha) {
        return DraftSyncAction.CAN_SAVE
    }
    return DraftSyncAction.CONFLICT
}

class OfflineDraftStore(private val dir: File) {
    private val file = File(dir, "drafts.json")
    private val lock = Any()

    init {
        dir.mkdirs()
    }

    private fun key(versionId: Int, path: String) = "$versionId::$path"

    private fun loadMapLocked(): MutableMap<String, OfflineDraft> {
        val map = linkedMapOf<String, OfflineDraft>()
        if (!file.exists()) return map
        runCatching {
            val arr = JSONArray(file.readText())
            for (i in 0 until arr.length()) {
                val d = OfflineDraft.from(arr.getJSONObject(i))
                map[key(d.versionId, d.path)] = d
            }
        }
        return map
    }

    private fun saveMapLocked(map: Map<String, OfflineDraft>) {
        dir.mkdirs()
        val arr = JSONArray()
        for (d in map.values) arr.put(d.toJson())
        val tmp = File(dir, "drafts.json.tmp")
        tmp.writeText(arr.toString())
        tmp.renameTo(file)
    }

    fun put(draft: OfflineDraft) = synchronized(lock) {
        val map = loadMapLocked()
        map[key(draft.versionId, draft.path)] = draft
        saveMapLocked(map)
    }

    fun get(versionId: Int, path: String): OfflineDraft? = synchronized(lock) {
        loadMapLocked()[key(versionId, path)]
    }

    fun remove(versionId: Int, path: String) = synchronized(lock) {
        val map = loadMapLocked()
        if (map.remove(key(versionId, path)) != null) saveMapLocked(map)
    }

    fun all(): List<OfflineDraft> = synchronized(lock) {
        loadMapLocked().values.sortedBy { it.updatedAtMs }
    }

    fun clear() = synchronized(lock) {
        file.delete()
    }
}

// ------------------------------------------------------------------ Offline JSON + PDF snapshot helper

class OfflineRepo(rootDir: File, maxBytes: Long) {
    val cache = LruDiskCache(File(rootDir, "lru"), maxBytes)
    val drafts = OfflineDraftStore(File(rootDir, "drafts"))

    fun putJson(key: String, json: JSONObject, pinned: Boolean = false) {
        cache.put("json:$key", json.toString().toByteArray(Charsets.UTF_8), pinned = pinned)
    }

    fun getJson(key: String): JSONObject? =
        cache.getBytes("json:$key")?.let { runCatching { JSONObject(String(it, Charsets.UTF_8)) }.getOrNull() }

    fun putPdf(versionId: Int, sha: String?, bytes: ByteArray, pinned: Boolean = false): File {
        val key = "pdf:$versionId:${sha ?: "latest"}"
        val file = cache.put(key, bytes, pinned = pinned)
        // Also record pointer for latest offline lookup
        cache.put("pdf_latest:$versionId", key.toByteArray(Charsets.UTF_8), pinned = pinned)
        return file
    }

    /** The PDF with exactly this content, or null when this phone doesn't have it yet. */
    fun getPdf(versionId: Int, sha: String?): File? =
        if (sha.isNullOrBlank()) null else cache.getFile("pdf:$versionId:$sha")

    /** The PDF saved last for this version, which can be older than the newest build. For when the server is out of reach. */
    fun latestPdf(versionId: Int): File? {
        val latestKey = cache.getBytes("pdf_latest:$versionId")?.toString(Charsets.UTF_8) ?: return null
        return cache.getFile(latestKey)
    }

    fun putSource(versionId: Int, path: String, json: JSONObject, pinned: Boolean = false) {
        putJson("file:$versionId:$path", json, pinned = pinned)
    }

    fun getSource(versionId: Int, path: String): JSONObject? = getJson("file:$versionId:$path")

    fun clearAll() {
        cache.clear()
        drafts.clear()
    }
}
