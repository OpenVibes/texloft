package com.openvibes.texloft

import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil.compose.AsyncImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

// ------------------------------------------------------------------ Figures Tab

@Composable
fun FiguresTab(project: Project, version: Version) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var resp by remember { mutableStateOf<FilesResponse?>(null) }
    var loading by remember { mutableStateOf(true) }
    var uploading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var viewerFile by remember { mutableStateOf<VersionFile?>(null) }

    suspend fun load() {
        loading = resp == null
        error = ""
        try {
            val res = env.api.get("versions/${version.id}/files")
            resp = FilesResponse.from(res)
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load figures"
        } finally {
            loading = false
        }
    }

    val photoPicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        uploading = true
        scope.launch {
            try {
                val rawName = context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                    val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (c.moveToFirst() && idx >= 0) c.getString(idx) else null
                } ?: "photo_${System.currentTimeMillis() % 10000}.jpg"
                val mime = context.contentResolver.getType(uri) ?: "image/jpeg"
                val bytes = withContext(Dispatchers.IO) {
                    context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        ?: error("Couldn't read image")
                }
                val destPath = "figures/${rawName.replace(' ', '_')}"
                env.api.uploadMultipart(
                    "versions/${version.id}/files/upload",
                    rawName,
                    mime,
                    bytes,
                    mapOf("path" to destPath),
                )
                env.showSnack("Uploaded $destPath")
                load()
            } catch (e: Exception) {
                env.showSnack(e.localizedMessage ?: "Upload failed")
            } finally {
                uploading = false
            }
        }
    }

    LaunchedEffect(version.id, env.refreshTick) { load() }

    val figures = remember(resp) {
        resp?.files.orEmpty().filter { it.kind == "figure" || it.mime.startsWith("image/") }
    }
    val missingFigs = remember(figures) { figures.filter { it.state == "missing" } }
    val usedFigs = remember(figures) { figures.filter { it.state == "used" || it.state == "unresolved" } }
    val unusedFigs = remember(figures) { figures.filter { it.state == "unused" } }
    val icons = resp?.icons.orEmpty()

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "hdr") {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                MutedText("${figures.size} figure${if (figures.size == 1) "" else "s"} · ${icons.size} icon${if (icons.size == 1) "" else "s"}")
                if (project.canEdit) OutlinedButton(
                    onClick = { photoPicker.launch("image/*") },
                    enabled = !uploading,
                    border = BorderStroke(1.dp, p.line),
                    shape = CardShape,
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                ) {
                    Icon(Icons.Outlined.AddPhotoAlternate, null, Modifier.size(16.dp), tint = p.accent)
                    Spacer(Modifier.width(4.dp))
                    Text(if (uploading) "Uploading…" else "Upload photo", color = p.accent)
                }
            }
        }

        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }

        // Missing first!
        if (missingFigs.isNotEmpty()) {
            item(key = "mh") { SectionLabel("Missing (${missingFigs.size})") }
            items(missingFigs, key = { "mf-${it.path}" }) { f ->
                Panel(padding = 11.dp) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(f.path, style = MaterialTheme.typography.titleSmall.copy(fontFamily = MonoFont), color = p.error)
                            f.usedBy.firstOrNull()?.let { u ->
                                MutedText("Referenced at ${u.path}:${u.line}")
                            }
                        }
                        if (f.found.isNotEmpty() && project.isOwner) {
                            TextButton(onClick = {
                                scope.launch {
                                    try {
                                        env.api.post(
                                            "versions/${version.id}/files/adopt",
                                            json("items" to JSONArray(listOf(json("path" to f.path, "from" to f.found.first())))),
                                        )
                                        env.showSnack("Adopted ${f.path}")
                                        load()
                                    } catch (e: Exception) {
                                        env.showSnack(e.localizedMessage ?: "Couldn't adopt")
                                    }
                                }
                            }) { Text("Adopt", color = p.accent) }
                        } else if (f.usedBy.isNotEmpty()) {
                            TextButton(onClick = {
                                val u = f.usedBy.first()
                                env.openEditor(project.id, version.id, u.path, u.line)
                            }) { Text("Source", color = p.accent) }
                        }
                    }
                }
            }
        }

        // Contact sheet of used figures
        if (usedFigs.isNotEmpty()) {
            item(key = "uh") { SectionLabel("Used figures (${usedFigs.size})") }
            items(usedFigs.chunked(2), key = { "uf-${it.first().path}" }) { pair ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    FigureTile(pair[0], Modifier.weight(1f)) { viewerFile = pair[0] }
                    if (pair.size > 1) FigureTile(pair[1], Modifier.weight(1f)) { viewerFile = pair[1] }
                    else Spacer(Modifier.weight(1f))
                }
            }
        }

        // Unused figures
        if (unusedFigs.isNotEmpty()) {
            item(key = "unh") { SectionLabel("Unused (${unusedFigs.size})") }
            items(unusedFigs.chunked(2), key = { "unf-${it.first().path}" }) { pair ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    FigureTile(pair[0], Modifier.weight(1f)) { viewerFile = pair[0] }
                    if (pair.size > 1) FigureTile(pair[1], Modifier.weight(1f)) { viewerFile = pair[1] }
                    else Spacer(Modifier.weight(1f))
                }
            }
        }

        // Icons grid
        if (icons.isNotEmpty()) {
            item(key = "ih") { SectionLabel("Icons (${icons.size})") }
            items(icons.chunked(3), key = { "ic-${it.first().command}" }) { trio ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    trio.forEach { ic ->
                        Column(
                            modifier = Modifier
                                .weight(1f)
                                .clip(CardShape)
                                .background(p.panel)
                                .border(1.dp, p.line, CardShape)
                                .clickable {
                                    ic.usedBy.firstOrNull()?.let { u ->
                                        env.openEditor(project.id, version.id, u.path, u.line)
                                    }
                                }
                                .padding(10.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            val svgUrl = env.api.resolveUrl(ic.svgUrl)
                            if (svgUrl != null) {
                                AsyncImage(
                                    model = picture(context, svgUrl).build(),
                                    imageLoader = env.images,
                                    contentDescription = ic.name,
                                    modifier = Modifier.size(28.dp),
                                )
                            } else {
                                Icon(Icons.Outlined.Interests, null, tint = p.accent, modifier = Modifier.size(24.dp))
                            }
                            Text(
                                ic.command,
                                style = MaterialTheme.typography.labelSmall.copy(fontFamily = MonoFont),
                                color = p.ink,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            MutedText("×${ic.count}", maxLines = 1)
                        }
                    }
                    repeat(3 - trio.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }

        if (figures.isEmpty() && icons.isEmpty() && !loading) {
            item(key = "empty") {
                EmptyBox("No figures yet", if (project.canEdit) "Upload a photo from your phone or include graphics in your LaTeX source."
                    else "This document doesn't include any graphics.")
            }
        }
    }

    // Full-screen zoomable figure viewer
    viewerFile?.let { f ->
        FullScreenFigureViewer(
            versionId = version.id,
            file = f,
            onJumpSource = f.usedBy.firstOrNull()?.let { u ->
                {
                    viewerFile = null
                    env.openEditor(project.id, version.id, u.path, u.line)
                }
            },
            onDismiss = { viewerFile = null },
        )
    }
}

@Composable
private fun FigureTile(file: VersionFile, modifier: Modifier, onClick: () -> Unit) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current

    Column(
        modifier = modifier
            .clip(CardShape)
            .background(p.panel)
            .border(1.dp, p.line, CardShape)
            .clickable(onClick = onClick)
            .padding(8.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(1.35f)
                .clip(CardShape)
                .background(p.paper)
                .border(1.dp, p.line, CardShape),
            contentAlignment = Alignment.Center,
        ) {
            val url = env.api.resolveUrl(file.thumbUrl)
            if (url != null) {
                AsyncImage(
                    model = picture(context, url).crossfade(true).build(),
                    imageLoader = env.images,
                    contentDescription = file.path,
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize().padding(4.dp),
                )
            } else {
                Icon(Icons.Outlined.Image, null, tint = p.muted, modifier = Modifier.size(28.dp))
            }
        }
        Text(
            file.path.substringAfterLast('/'),
            style = MaterialTheme.typography.labelMedium.copy(fontFamily = MonoFont),
            color = p.ink,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        val dim = if (file.meta.width != null && file.meta.height != null) "${file.meta.width}×${file.meta.height}" else null
        MutedText(listOfNotNull(dim, file.size?.let(::formatBytes), file.state.takeIf { it != "used" }).joinToString(" · "), maxLines = 1)
    }
}

@Composable
private fun FullScreenFigureViewer(
    versionId: Int,
    file: VersionFile,
    onJumpSource: (() -> Unit)?,
    onDismiss: () -> Unit,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    var zoom by remember { mutableFloatStateOf(1f) }
    var pan by remember { mutableStateOf(Offset.Zero) }

    val fullUrl = env.api.resolveUrl("/api/v1/versions/$versionId/raw?path=${android.net.Uri.encode(file.path)}")
        ?: env.api.resolveUrl(file.thumbUrl)

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(modifier = Modifier.fillMaxSize().background(p.ground)) {
            AsyncImage(
                model = picture(context, fullUrl).build(),
                imageLoader = env.images,
                contentDescription = file.path,
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .fillMaxSize()
                    .pointerInput(Unit) {
                        detectTransformGestures { _, panChange, zoomChange, _ ->
                            val next = (zoom * zoomChange).coerceIn(1f, 4f)
                            zoom = next
                            pan = if (next <= 1.02f) Offset.Zero else pan + panChange
                        }
                    }
                    .graphicsLayer(
                        scaleX = zoom,
                        scaleY = zoom,
                        translationX = pan.x,
                        translationY = pan.y,
                    ),
            )
            Row(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .background(p.panel.copy(alpha = 0.92f))
                    .statusBarsPadding()
                    .padding(horizontal = 10.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onDismiss) { Icon(Icons.Outlined.Close, "Close", tint = p.ink) }
                Text(
                    file.path,
                    style = MaterialTheme.typography.titleSmall.copy(fontFamily = MonoFont),
                    color = p.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (onJumpSource != null) {
                    TextButton(onClick = onJumpSource) { Text("Source", color = p.accent) }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ References Tab

@Composable
fun ReferencesTab(project: Project, version: Version) {
    val env = LocalEnv.current
    val p = LocalPalette.current

    var data by remember { mutableStateOf<ReferencesResponse?>(null) }
    var filter by remember { mutableStateOf("all") }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    LaunchedEffect(version.id, env.refreshTick) {
        loading = true
        error = ""
        try {
            data = ReferencesResponse.from(env.api.get("versions/${version.id}/references"))
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load references"
        } finally {
            loading = false
        }
    }

    val filteredEntries = remember(data, filter) {
        val list = data?.entries.orEmpty()
        when (filter) {
            "uncited" -> list.filter { it.cited == 0 }
            "preprints" -> list.filter { it.preprint }
            "duplicates" -> list.filter { it.duplicateOf != null }
            else -> list
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error) }

        data?.let { d ->
            item(key = "summary") {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    MutedText("${d.totalEntries} entries · ${d.cited} cited · ${d.uncited} uncited · ${d.missingCount} missing · ${d.preprints} preprints")
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        listOf(
                            "all" to "All (${d.totalEntries})",
                            "missing" to "Missing (${d.missingCount})",
                            "uncited" to "Uncited (${d.uncited})",
                            "preprints" to "Preprints (${d.preprints})",
                            "duplicates" to "Duplicates (${d.duplicates})",
                        ).forEach { (k, label) ->
                            FilterChip(selected = filter == k, onClick = { filter = k }, label = { Text(label) }, shape = CardShape)
                        }
                    }
                }
            }

            if (d.missing.isNotEmpty() && (filter == "all" || filter == "missing")) {
                item(key = "mh") { SectionLabel("Cited but missing from .bib (${d.missing.size})") }
                items(d.missing, key = { "mref-${it.key}" }) { m ->
                    Panel(
                        padding = 11.dp,
                        onClick = m.usedBy.firstOrNull()?.let { u -> { env.openEditor(project.id, version.id, u.path, u.line) } },
                    ) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(m.key, style = MaterialTheme.typography.titleSmall.copy(fontFamily = MonoFont), color = p.error)
                            StatusPill("Missing", p.error)
                        }
                        m.usedBy.firstOrNull()?.let { MutedText("Cited at ${it.path}:${it.line}") }
                    }
                }
            }

            if (filter != "missing") {
                if (filteredEntries.isEmpty()) {
                    item(key = "empty") { EmptyBox("No bibliography entries", "Nothing matches this filter.") }
                } else {
                    items(filteredEntries, key = { "ref-${it.key}-${it.line}" }) { e ->
                        Panel(
                            padding = 11.dp,
                            onClick = { env.openEditor(project.id, version.id, e.path, e.line) },
                        ) {
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                                Text(e.key, style = MaterialTheme.typography.labelLarge.copy(fontFamily = MonoFont), color = p.accent, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                                Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                                    if (e.preprint) StatusPill("Preprint", p.warning)
                                    if (e.duplicateOf != null) StatusPill("Duplicate", p.error)
                                    StatusPill(if (e.cited > 0) "Cited ×${e.cited}" else "Uncited", if (e.cited > 0) p.success else p.muted)
                                }
                            }
                            if (e.title.isNotBlank()) {
                                Text(e.title, style = MaterialTheme.typography.bodyMedium, color = p.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            }
                            MutedText(listOfNotNull(e.authors.takeIf { it.isNotBlank() }, e.year.takeIf { it.isNotBlank() }, e.venue.takeIf { it.isNotBlank() }).joinToString(" · "), maxLines = 2)
                        }
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ Check Tab ("Ready to send?")

@Composable
fun CheckTab(project: Project, version: Version) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var data by remember { mutableStateOf<ChecksResponse?>(null) }
    var loading by remember { mutableStateOf(true) }
    var running by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    suspend fun load(rerun: Boolean = false, buildFirst: Boolean = false) {
        if (rerun) running = true else loading = data == null
        error = ""
        try {
            val res = if (rerun) {
                env.api.post("versions/${version.id}/checks", json("build" to buildFirst))
            } else {
                env.api.get("versions/${version.id}/checks")
            }
            data = ChecksResponse.from(res)
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't run checks"
        } finally {
            loading = false
            running = false
        }
    }

    LaunchedEffect(version.id, env.refreshTick) { load() }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item(key = "actions") {
            Panel {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Ready to send?", style = MaterialTheme.typography.titleLarge, color = p.ink)
                        data?.let { d ->
                            MutedText("${count(d.errors, "error")} · ${count(d.warnings, "warning")} · ${d.ok} passing")
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedButton(
                            onClick = { scope.launch { load(rerun = true, buildFirst = false) } },
                            enabled = !running,
                            border = BorderStroke(1.dp, p.line),
                            shape = CardShape,
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                        ) { Text(if (running) "…" else "Re-check", color = p.accent) }
                    }
                }
            }
        }

        if (loading || running) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }

        data?.let { d ->
            val ordered = d.items.sortedBy {
                when (it.level) {
                    "error" -> 0
                    "warning" -> 1
                    "info" -> 2
                    else -> 3
                }
            }
            items(ordered, key = { it.id }) { item ->
                val col = when (item.level) {
                    "error" -> p.error
                    "warning" -> p.warning
                    "ok" -> p.success
                    else -> p.accent
                }
                Panel(padding = 12.dp) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text(item.title, style = MaterialTheme.typography.titleSmall, color = p.ink, modifier = Modifier.weight(1f))
                        StatusPill(item.level.uppercase(), col)
                    }
                    if (item.detail.isNotBlank()) MutedText(item.detail, maxLines = 4)
                    if (item.where.isNotEmpty()) {
                        Row(
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            item.where.take(6).forEach { w ->
                                Text(
                                    "${w.path}:${w.line}",
                                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = MonoFont),
                                    color = p.accent,
                                    modifier = Modifier
                                        .clip(CardShape)
                                        .background(p.panelAlt)
                                        .border(1.dp, p.line, CardShape)
                                        .clickable { env.openEditor(project.id, version.id, w.path, w.line) }
                                        .padding(horizontal = 8.dp, vertical = 4.dp),
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ Notes + Ask Tab

private data class AskTurn(val role: String, val text: String, val places: List<AiAskPlace> = emptyList())

@Composable
fun NotesTab(project: Project, version: Version, onUpdated: () -> Unit) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var note by remember(project.id, project.note) { mutableStateOf(project.note) }
    var savingNote by remember { mutableStateOf(false) }
    var summarizing by remember { mutableStateOf(false) }

    var question by remember { mutableStateOf("") }
    var asking by remember { mutableStateOf(false) }
    var askError by remember { mutableStateOf("") }
    val chat = remember(project.id) { mutableStateListOf<AskTurn>() }

    LazyColumn(
        modifier = Modifier.fillMaxSize().imePadding(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        // Summary panel
        item(key = "summary") {
            Panel {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    SectionLabel("Summary")
                    if (env.aiAvailable && project.canEdit) {
                        TextButton(
                            enabled = !summarizing,
                            onClick = {
                                summarizing = true
                                scope.launch {
                                    try {
                                        env.api.post("projects/${project.id}/summarize", JSONObject())
                                        env.showSnack("Summary updated")
                                        onUpdated()
                                    } catch (e: Exception) {
                                        env.showSnack(e.localizedMessage ?: "Couldn't summarize")
                                    } finally {
                                        summarizing = false
                                    }
                                }
                            },
                            contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
                        ) { Text(if (summarizing) "…" else "Refresh", color = p.accent) }
                    }
                }
                Text(
                    project.summary ?: "No summary yet.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (project.summary != null) p.ink else p.muted,
                )
            }
        }

        // Editable notes panel
        item(key = "notes") {
            Panel {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    SectionLabel(if (project.isOwner) "Your notes" else "Notes")
                    if (project.canEdit) TextButton(
                        enabled = !savingNote && note != project.note,
                        onClick = {
                            savingNote = true
                            scope.launch {
                                try {
                                    env.api.patch("projects/${project.id}", json("note" to note))
                                    env.showSnack("Note saved")
                                    onUpdated()
                                } catch (e: Exception) {
                                    env.showSnack(e.localizedMessage ?: "Couldn't save note")
                                } finally {
                                    savingNote = false
                                }
                            }
                        },
                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
                    ) { Text(if (savingNote) "Saving…" else "Save", color = if (note != project.note) p.accent else p.muted) }
                }
                OutlinedTextField(
                    value = note,
                    onValueChange = { note = it },
                    readOnly = !project.canEdit,
                    modifier = Modifier.fillMaxWidth().heightIn(min = 110.dp),
                    placeholder = { Text("Reviewer feedback, reminders, submission checklist…") },
                )
            }
        }

        // Ask AI about this document
        item(key = "ask-hdr") {
            Panel {
                SectionLabel("Ask about this document")
                MutedText("Answers stay on your server and link back to exact lines in your LaTeX files.")
                if (askError.isNotEmpty()) ErrorBanner(askError)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedTextField(
                        value = question,
                        onValueChange = { question = it },
                        modifier = Modifier.weight(1f),
                        placeholder = { Text("What are the main assumptions?") },
                        singleLine = true,
                    )
                    Button(
                        enabled = !asking && question.isNotBlank(),
                        onClick = {
                            val q = question.trim()
                            question = ""
                            askError = ""
                            val hist = JSONArray()
                            chat.takeLast(6).forEach { hist.put(json("role" to it.role, "text" to it.text)) }
                            chat.add(AskTurn("user", q))
                            asking = true
                            scope.launch {
                                try {
                                    val res = AiAskResult.from(
                                        env.api.post(
                                            "ai/ask",
                                            json("project_id" to project.id, "question" to q, "history" to hist),
                                        )
                                    )
                                    chat.add(AskTurn("assistant", res.answer, res.places))
                                } catch (e: Exception) {
                                    askError = e.localizedMessage ?: "AI is turned off or unreachable"
                                } finally {
                                    asking = false
                                }
                            }
                        },
                        shape = CardShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.accent, contentColor = p.onAccent),
                    ) { Text(if (asking) "…" else "Ask") }
                }
            }
        }

        items(chat) { turn ->
            Panel(alt = turn.role == "user", padding = 11.dp) {
                SectionLabel(if (turn.role == "user") "You" else "Texloft")
                Text(turn.text, style = MaterialTheme.typography.bodyMedium, color = p.ink)
                if (turn.places.isNotEmpty()) {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        turn.places.forEach { pl ->
                            Text(
                                "${pl.path}:${pl.line} — ${pl.text}",
                                style = MaterialTheme.typography.labelSmall.copy(fontFamily = MonoFont),
                                color = p.accent,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(CardShape)
                                    .background(p.panelAlt)
                                    .border(1.dp, p.line, CardShape)
                                    .clickable { env.openEditor(project.id, version.id, pl.path, pl.line) }
                                    .padding(horizontal = 8.dp, vertical = 5.dp),
                            )
                        }
                    }
                }
            }
        }
    }
}
