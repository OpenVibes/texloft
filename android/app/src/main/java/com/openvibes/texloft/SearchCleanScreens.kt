package com.openvibes.texloft

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

// ------------------------------------------------------------------ Search Screen

@Composable
fun SearchScreen(initialQuery: String = "") {
    val env = LocalEnv.current
    val p = LocalPalette.current

    var query by rememberSaveable { mutableStateOf(initialQuery) }
    var kind by rememberSaveable { mutableStateOf("") } // "", "tex", "bib"
    var result by remember { mutableStateOf<SearchResponse?>(null) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    LaunchedEffect(query, kind) {
        val q = query.trim()
        if (q.isEmpty()) {
            result = null
            error = ""
            loading = false
            return@LaunchedEffect
        }
        delay(220)
        loading = true
        error = ""
        try {
            val params = buildMap {
                put("q", q)
                if (kind.isNotEmpty()) put("kind", kind)
                put("limit", "60")
            }
            result = SearchResponse.from(env.api.get("search", params))
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Search failed"
        } finally {
            loading = false
        }
    }

    val groupedHits = remember(result) {
        result?.hits.orEmpty().groupBy { it.projectId to it.project }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize().imePadding(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "bar") {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = query,
                    onValueChange = { query = it },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    placeholder = { Text("Search across all LaTeX & BibTeX sources…") },
                    leadingIcon = { Icon(Icons.Outlined.Search, null, tint = p.muted) },
                    trailingIcon = {
                        if (query.isNotEmpty()) {
                            IconButton(onClick = { query = "" }) {
                                Icon(Icons.Outlined.Close, "Clear", tint = p.muted)
                            }
                        }
                    },
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("" to "All", "tex" to "LaTeX", "bib" to "BibTeX").forEach { (k, label) ->
                        FilterChip(
                            selected = kind == k,
                            onClick = { kind = k },
                            label = { Text(label) },
                            shape = CardShape,
                        )
                    }
                }
            }
        }

        if (loading) {
            item(key = "loading") {
                LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line)
            }
        }
        if (error.isNotEmpty()) {
            item(key = "err") { ErrorBanner(error) }
        }

        val r = result
        if (query.isBlank()) {
            item(key = "hint") {
                EmptyBox(
                    title = "Search every source file",
                    detail = "Type a phrase, citation key, macro, or equation. Matches open right at the line in the editor.",
                )
            }
        } else if (r != null && r.projects.isEmpty() && r.hits.isEmpty() && !loading) {
            item(key = "none") {
                EmptyBox("No matches", "Nothing matched \"$query\".")
            }
        } else if (r != null) {
            if (r.projects.isNotEmpty()) {
                item(key = "proj-header") { SectionLabel("Matching documents") }
                items(r.projects, key = { "sp-${it.id}" }) { proj ->
                    Panel(onClick = { env.openProject(proj.id, "read") }, padding = 11.dp) {
                        Text(proj.title, style = MaterialTheme.typography.titleSmall.copy(fontFamily = SerifFont), color = p.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        MutedText(proj.path, maxLines = 1)
                    }
                }
            }

            if (groupedHits.isNotEmpty()) {
                item(key = "hits-header") {
                    SectionLabel("${r.total} line match${if (r.total == 1) "" else "es"} across ${groupedHits.size} document${if (groupedHits.size == 1) "" else "s"}")
                }
                groupedHits.forEach { (keyPair, hits) ->
                    val (pid, pname) = keyPair
                    item(key = "grp-$pid") {
                        Panel(padding = 12.dp) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable { env.openProject(pid, "files") },
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    pname,
                                    style = MaterialTheme.typography.titleMedium.copy(fontFamily = SerifFont),
                                    color = p.ink,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f),
                                )
                                StatusPill("${hits.size}", p.accent)
                            }
                            HorizontalDivider(color = p.line)
                            hits.forEachIndexed { idx, hit ->
                                if (idx > 0) HorizontalDivider(color = p.line.copy(alpha = 0.5f))
                                Column(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable {
                                            env.openEditor(hit.projectId, hit.versionId, hit.path, hit.line)
                                        }
                                        .padding(vertical = 6.dp),
                                    verticalArrangement = Arrangement.spacedBy(2.dp),
                                ) {
                                    Text(
                                        "${hit.path}:${hit.line}",
                                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = MonoFont),
                                        color = p.accent,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    val highlighted = buildAnnotatedString {
                                        append(hit.text)
                                        for ((s, e) in hit.marks) {
                                            val cs = s.coerceIn(0, hit.text.length)
                                            val ce = e.coerceIn(cs, hit.text.length)
                                            if (ce > cs) {
                                                addStyle(
                                                    SpanStyle(
                                                        background = p.accent.copy(alpha = 0.25f),
                                                        color = p.ink,
                                                        fontWeight = FontWeight.SemiBold,
                                                    ),
                                                    cs,
                                                    ce,
                                                )
                                            }
                                        }
                                    }
                                    Text(
                                        highlighted,
                                        style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                                        color = p.ink,
                                        maxLines = 3,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ Clean-up Screen

@Composable
fun CleanUpScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var leftovers by remember { mutableStateOf<LeftoversResponse?>(null) }
    var trash by remember { mutableStateOf<List<TrashEntry>>(emptyList()) }
    var trashBytes by remember { mutableStateOf(0L) }
    var loading by remember { mutableStateOf(true) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var lastCleanedTrashIds by remember { mutableStateOf<List<Int>>(emptyList()) }
    var confirmComputer by remember { mutableStateOf<ComputerLeftovers?>(null) }
    var confirmAll by remember { mutableStateOf(false) }
    var confirmPurge by remember { mutableStateOf<TrashEntry?>(null) }
    var noticed by remember { mutableStateOf<List<AttentionItem>>(emptyList()) }

    suspend fun load() {
        loading = leftovers == null
        error = ""
        try {
            leftovers = LeftoversResponse.from(env.api.get("leftovers"))
            val tr = env.api.get("trash")
            trash = tr.rows("entries").map(TrashEntry::from)
            trashBytes = tr.optLong("bytes")
            noticed = runCatching { HomeResponse.from(env.api.get("home")).attention.filter { it.kind != "leftovers" } }.getOrDefault(noticed)
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load leftovers"
        } finally {
            loading = false
        }
    }

    fun runClean(computerId: Int?) {
        busy = true
        error = ""
        scope.launch {
            try {
                val body = json("confirm" to true, "computer_id" to computerId)
                val res = env.api.post("leftovers/clean", body)
                val entries = res.rows("entries").map(TrashEntry::from)
                lastCleanedTrashIds = entries.map { it.id }
                val movedFiles = entries.sumOf { it.files }
                env.showSnack("Moved $movedFiles leftover file${if (movedFiles == 1) "" else "s"} to trash")
                env.triggerRefresh()
                load()
            } catch (e: Exception) {
                error = e.localizedMessage ?: "Clean failed"
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(env.refreshTick) { load() }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (loading) {
            item(key = "load") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        }
        if (error.isNotEmpty()) {
            item(key = "err") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }
        }

        // Undo last clean bar
        if (lastCleanedTrashIds.isNotEmpty()) {
            item(key = "undo") {
                Panel(alt = true) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Moved leftovers to trash.", style = MaterialTheme.typography.bodySmall, color = p.ink)
                        TextButton(onClick = {
                            val ids = lastCleanedTrashIds
                            lastCleanedTrashIds = emptyList()
                            scope.launch {
                                busy = true
                                try {
                                    ids.forEach { id -> env.api.post("trash/$id/restore", JSONObject()) }
                                    env.showSnack("Restored leftovers")
                                    load()
                                } catch (e: Exception) {
                                    error = e.localizedMessage ?: "Undo failed"
                                } finally {
                                    busy = false
                                }
                            }
                        }) {
                            Text("Undo", color = p.accent)
                        }
                    }
                }
            }
        }

        val lo = leftovers
        if (lo != null) {
            item(key = "totals") {
                Panel {
                    SectionLabel("Leftovers")
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column {
                            Text(
                                "${lo.totalFiles} file${if (lo.totalFiles == 1) "" else "s"}",
                                style = MaterialTheme.typography.headlineSmall,
                                color = p.ink,
                            )
                            MutedText("${formatBytes(lo.totalBytes)} of .aux, .log, .fls and build litter")
                        }
                        if (lo.totalFiles > 0) {
                            Button(
                                onClick = { confirmAll = true },
                                enabled = !busy,
                                shape = CardShape,
                                colors = ButtonDefaults.buttonColors(containerColor = p.accent, contentColor = p.onAccent),
                            ) {
                                Text("Clean all")
                            }
                        }
                    }
                    MutedText("Never removes .pdf, git-tracked files, or files touched in the last 10 minutes. Everything goes to trash for 30 days.")
                }
            }

            // What a scan noticed about documents: it waits here instead of standing on top of the library.
            if (noticed.isNotEmpty()) {
                item(key = "noticed") {
                    Panel {
                        SectionLabel("Worth a look")
                        noticed.forEach { item ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(CardShape)
                                    .clickable {
                                        when {
                                            item.projectId != null -> env.openProject(item.projectId, if (item.kind == "missing") "figures" else "read")
                                            item.kind == "suggestion" -> env.navigate(Route.Suggestions)
                                            item.kind == "offline" -> env.navigate(Route.Computers)
                                            else -> env.navigate(Route.Library)
                                        }
                                    }
                                    .heightIn(min = 44.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                val col = when (item.kind) {
                                    "failed", "missing" -> p.error
                                    "stale", "offline" -> p.warning
                                    else -> p.accent
                                }
                                Box(Modifier.size(7.dp).clip(CardShape).background(col))
                                Text(item.text, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = p.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                Icon(Icons.Outlined.ChevronRight, null, Modifier.size(18.dp), tint = p.muted)
                            }
                        }
                    }
                }
            }

            if (lo.byComputer.isNotEmpty()) {
                item(key = "by-comp-h") { SectionLabel("By computer") }
                items(lo.byComputer, key = { "bc-${it.id}" }) { c ->
                    Panel {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(c.name, style = MaterialTheme.typography.titleMedium, color = p.ink)
                                MutedText("${c.files} files · ${formatBytes(c.bytes)} · ${if (c.online) "Online" else "Offline"}")
                            }
                            OutlinedButton(
                                onClick = { confirmComputer = c },
                                enabled = !busy && c.online && c.files > 0,
                                border = BorderStroke(1.dp, p.line),
                                shape = CardShape,
                            ) {
                                Text("Clean", color = if (c.online) p.accent else p.muted)
                            }
                        }
                    }
                }
            }

            if (lo.items.isNotEmpty()) {
                item(key = "preview-h") { SectionLabel("Preview (${lo.items.size})") }
                items(lo.items.take(30), key = { "lo-${it.computerId}-${it.path}" }) { item ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(CardShape)
                            .background(p.panel)
                            .border(1.dp, p.line, CardShape)
                            .padding(horizontal = 12.dp, vertical = 8.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            item.path,
                            style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                            color = p.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                        Spacer(Modifier.width(8.dp))
                        MutedText(formatBytes(item.size))
                    }
                }
            }
        }

        // Trash section
        item(key = "trash-h") {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                SectionLabel("Trash (${trash.size})")
                MutedText(formatBytes(trashBytes))
            }
        }
        if (trash.isEmpty()) {
            item(key = "trash-empty") {
                EmptyBox("Trash is empty", "Cleaned leftovers and deleted files stay here for 30 days.")
            }
        } else {
            items(trash, key = { "tr-${it.id}" }) { entry ->
                Panel {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(
                                "${entry.files} file${if (entry.files == 1) "" else "s"} on ${entry.computer}",
                                style = MaterialTheme.typography.titleSmall,
                                color = p.ink,
                            )
                            MutedText("${formatBytes(entry.bytes)} · ${relativeTime(entry.at)} · ${entry.why}")
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                            TextButton(
                                onClick = {
                                    busy = true
                                    scope.launch {
                                        try {
                                            env.api.post("trash/${entry.id}/restore", JSONObject())
                                            env.showSnack("Restored ${entry.files} files")
                                            load()
                                        } catch (e: Exception) {
                                            error = e.localizedMessage ?: "Restore failed"
                                        } finally {
                                            busy = false
                                        }
                                    }
                                },
                                enabled = !busy,
                            ) {
                                Text("Restore", color = p.accent)
                            }
                            IconButton(
                                onClick = { confirmPurge = entry },
                                enabled = !busy,
                                modifier = Modifier.size(36.dp),
                            ) {
                                Icon(Icons.Outlined.DeleteForever, "Delete permanently", tint = p.error, modifier = Modifier.size(19.dp))
                            }
                        }
                    }
                    if (entry.paths.isNotEmpty()) {
                        MutedText(entry.paths.take(3).joinToString("\n"), maxLines = 3)
                    }
                }
            }
        }
    }

    if (confirmAll && leftovers != null) {
        AlertDialog(
            onDismissRequest = { confirmAll = false },
            title = { Text("Clean all leftovers?") },
            text = {
                Text("Move ${leftovers!!.totalFiles} leftover files (${formatBytes(leftovers!!.totalBytes)}) to trash on online computers? You can undo or restore them for 30 days.")
            },
            confirmButton = {
                TextButton(onClick = { confirmAll = false; runClean(null) }) {
                    Text("Move to trash", color = p.accent)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmAll = false }) { Text("Cancel") }
            },
        )
    }

    confirmComputer?.let { comp ->
        AlertDialog(
            onDismissRequest = { confirmComputer = null },
            title = { Text("Clean ${comp.name}?") },
            text = { Text("Move ${comp.files} leftover files (${formatBytes(comp.bytes)}) to trash on ${comp.name}?") },
            confirmButton = {
                TextButton(onClick = { val id = comp.id; confirmComputer = null; runClean(id) }) {
                    Text("Move to trash", color = p.accent)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmComputer = null }) { Text("Cancel") }
            },
        )
    }

    confirmPurge?.let { tr ->
        AlertDialog(
            onDismissRequest = { confirmPurge = null },
            title = { Text("Delete permanently?") },
            text = { Text("Remove ${tr.files} files (${formatBytes(tr.bytes)}) from ${tr.computer}'s trash permanently? This cannot be undone.") },
            confirmButton = {
                TextButton(onClick = {
                    val id = tr.id
                    confirmPurge = null
                    busy = true
                    scope.launch {
                        try {
                            env.api.delete("trash/$id")
                            env.showSnack("Removed permanently")
                            load()
                        } catch (e: Exception) {
                            error = e.localizedMessage ?: "Delete failed"
                        } finally {
                            busy = false
                        }
                    }
                }) {
                    Text("Delete", color = p.error)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmPurge = null }) { Text("Cancel") }
            },
        )
    }
}
