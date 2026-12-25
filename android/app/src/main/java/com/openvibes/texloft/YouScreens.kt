package com.openvibes.texloft

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONObject

private fun copyText(context: Context, label: String, text: String) {
    val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    cm.setPrimaryClip(ClipData.newPlainText(label, text))
}

private fun shareText(context: Context, subject: String, text: String) {
    val i = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_SUBJECT, subject)
        putExtra(Intent.EXTRA_TEXT, text)
    }
    context.startActivity(Intent.createChooser(i, subject))
}

// ------------------------------------------------------------------ You Hub Screen

@Composable
fun YouScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var user by remember { mutableStateOf<User?>(null) }
    var counts by remember { mutableStateOf<HomeCounts?>(null) }

    LaunchedEffect(env.refreshTick) {
        runCatching {
            val u = User.from(env.api.get("auth/me").obj("user"))
            user = u
            env.store.updateUser(u)
        }
        runCatching {
            counts = HomeResponse.from(env.api.get("home")).counts
        }
    }

    val isAdmin = user?.isAdmin ?: env.store.isAdmin
    var signingOut by remember { mutableStateOf<String?>(null) }
    signingOut?.let { SignOut(env, it) { signingOut = null } }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "acct") {
            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            (user?.name ?: env.store.userName).ifBlank { env.store.email },
                            style = MaterialTheme.typography.titleLarge,
                            color = p.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        MutedText(user?.email ?: env.store.email, maxLines = 1)
                        MutedText(env.store.server, maxLines = 1)
                    }
                    StatusPill((user?.role ?: env.store.userRole).uppercase(), p.accent)
                }
            }
        }

        item(key = "nav") {
            Panel(padding = 0.dp) {
                YouRow(
                    icon = Icons.Outlined.Computer,
                    title = "Computers",
                    subtitle = counts?.let { "${it.computersOnline} of ${it.computers} online" } ?: "Press status, scan, add computer",
                    onClick = { env.navigate(Route.Computers) },
                )
                HorizontalDivider(color = p.line)
                YouRow(
                    icon = Icons.Outlined.AutoAwesome,
                    title = "Suggestions",
                    subtitle = counts?.let {
                        if (it.suggestions > 0) "${it.suggestions} grouping suggestion${if (it.suggestions == 1) "" else "s"}" else "No pending suggestions"
                    } ?: "Merge & split suggestions",
                    onClick = { env.navigate(Route.Suggestions) },
                )
                HorizontalDivider(color = p.line)
                YouRow(
                    icon = Icons.Outlined.History,
                    title = "Activity",
                    subtitle = "Recent edits, scans, and undo",
                    onClick = { env.navigate(Route.ActivityLog) },
                )
                HorizontalDivider(color = p.line)
                YouRow(
                    icon = Icons.Outlined.Storage,
                    title = "Storage",
                    subtitle = "Server, computers, and ${formatBytes(env.store.offline.cache.totalBytes())} on phone",
                    onClick = { env.navigate(Route.Storage) },
                )
                if (isAdmin) {
                    HorizontalDivider(color = p.line)
                    YouRow(
                        icon = Icons.Outlined.Group,
                        title = "People & invites",
                        subtitle = "Manage accounts and invite links",
                        onClick = { env.navigate(Route.People) },
                    )
                }
                HorizontalDivider(color = p.line)
                YouRow(
                    icon = Icons.Outlined.Settings,
                    title = "Settings",
                    subtitle = "Theme, offline cache, notifications",
                    onClick = { env.navigate(Route.Settings) },
                )
            }
        }

        item(key = "signout") {
            OutlinedButton(
                onClick = { signingOut = "auth/logout" },
                modifier = Modifier.fillMaxWidth(),
                border = BorderStroke(1.dp, p.error.copy(alpha = 0.5f)),
                shape = CardShape,
            ) {
                Icon(Icons.Outlined.Logout, null, Modifier.size(18.dp), tint = p.error)
                Spacer(Modifier.width(8.dp))
                Text("Sign out", color = p.error)
            }
        }
    }
}

@Composable
private fun YouRow(icon: ImageVector, title: String, subtitle: String, onClick: () -> Unit) {
    val p = LocalPalette.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Icon(icon, null, tint = p.accent, modifier = Modifier.size(20.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(title, style = MaterialTheme.typography.titleSmall, color = p.ink)
            MutedText(subtitle, maxLines = 1)
        }
        Icon(Icons.Outlined.ChevronRight, null, tint = p.muted, modifier = Modifier.size(18.dp))
    }
}

// ------------------------------------------------------------------ Computers Screen

@Composable
fun ComputersScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var computers by remember { mutableStateOf<List<Computer>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var showAdd by remember { mutableStateOf(false) }
    var addName by remember { mutableStateOf("") }
    var addRoots by remember { mutableStateOf("~/Papers") }
    var installCmd by remember { mutableStateOf<String?>(null) }
    var editingComp by remember { mutableStateOf<Computer?>(null) }

    suspend fun load() {
        loading = computers.isEmpty()
        error = ""
        try {
            computers = env.api.get("computers").rows("computers").map(Computer::from)
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load computers"
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick) { load() }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "hdr") {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                MutedText("Where your LaTeX lives", modifier = Modifier.weight(1f))
                Button(
                    onClick = { showAdd = true },
                    shape = CardShape,
                    colors = ButtonDefaults.buttonColors(containerColor = p.accent, contentColor = p.onAccent),
                ) {
                    Icon(Icons.Outlined.Add, null, Modifier.size(18.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("Add")
                }
            }
        }

        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }

        if (computers.isEmpty() && !loading) {
            item(key = "empty") {
                EmptyBox(
                    "No computers yet",
                    "Add a Linux or macOS machine running texloft-press to index and compile your LaTeX folders.",
                    actionLabel = "Add computer",
                    onAction = { showAdd = true },
                )
            }
        }

        items(computers, key = { it.id }) { c ->
            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(c.name, style = MaterialTheme.typography.titleMedium, color = p.ink)
                        MutedText(
                            listOfNotNull(
                                c.os,
                                c.tex?.distribution,
                                if (!c.mine) "Lent by ${c.owner ?: "owner"}" else null,
                            ).joinToString(" · "),
                        )
                    }
                    StatusPill(
                        when {
                            c.scanning -> "Scanning…"
                            c.online -> "Online"
                            else -> "Offline"
                        },
                        when {
                            c.scanning -> p.accent
                            c.online -> p.success
                            else -> p.muted
                        },
                    )
                }

                MutedText(
                    "${c.counts.projects} projects · ${c.counts.versions} versions · ${c.counts.leftovers} leftovers (${formatBytes(c.counts.leftoverBytes)})",
                )
                if (c.roots.isNotEmpty()) {
                    Text(
                        c.roots.joinToString(", "),
                        style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                        color = p.muted,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }

                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = { env.requestScan(c.id) },
                        enabled = c.online && c.mine,
                        border = BorderStroke(1.dp, p.line),
                        shape = CardShape,
                    ) {
                        Text("Scan now", color = if (c.online && c.mine) p.accent else p.muted)
                    }
                    if (c.mine) {
                        OutlinedButton(
                            onClick = { editingComp = c },
                            border = BorderStroke(1.dp, p.line),
                            shape = CardShape,
                        ) {
                            Text("Settings", color = p.ink)
                        }
                    }
                }
            }
        }
    }

    if (showAdd) {
        AlertDialog(
            onDismissRequest = { showAdd = false },
            title = { Text("Add a computer") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(
                        value = addName,
                        onValueChange = { addName = it },
                        label = { Text("Computer name") },
                        placeholder = { Text("Studio workstation") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = addRoots,
                        onValueChange = { addRoots = it },
                        label = { Text("Folders to watch (comma-separated)") },
                        placeholder = { Text("~/Papers") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                TextButton(
                    enabled = addName.isNotBlank(),
                    onClick = {
                        val rootsList = addRoots.split(",").map { it.trim() }.filter { it.isNotEmpty() }
                        showAdd = false
                        scope.launch {
                            try {
                                val res = env.api.post(
                                    "computers",
                                    json(
                                        "name" to addName.trim(),
                                        "roots" to if (rootsList.isNotEmpty()) org.json.JSONArray(rootsList) else null,
                                    ),
                                )
                                addName = ""
                                installCmd = res.obj("install").str("linux")
                                load()
                            } catch (e: Exception) {
                                error = e.localizedMessage ?: "Couldn't add computer"
                            }
                        }
                    },
                ) { Text("Create", color = p.accent) }
            },
            dismissButton = { TextButton(onClick = { showAdd = false }) { Text("Cancel") } },
        )
    }

    installCmd?.let { cmd ->
        AlertDialog(
            onDismissRequest = { installCmd = null },
            title = { Text("Install texloft-press") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    MutedText("Run this one-line command on your computer. The key is shown once.")
                    Text(
                        cmd,
                        style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                        color = p.ink,
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(CardShape)
                            .background(p.panelAlt)
                            .border(1.dp, p.line, CardShape)
                            .padding(10.dp),
                    )
                }
            },
            confirmButton = {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = {
                        copyText(context, "Texloft install command", cmd)
                        env.showSnack("Install command copied")
                    }) { Text("Copy", color = p.accent) }
                    TextButton(onClick = {
                        shareText(context, "Texloft press install command", cmd)
                    }) { Text("Share", color = p.accent) }
                }
            },
            dismissButton = { TextButton(onClick = { installCmd = null }) { Text("Done") } },
        )
    }

    editingComp?.let { comp ->
        var watch by remember(comp.id) { mutableStateOf(comp.watch) }
        var pdfBeside by remember(comp.id) { mutableStateOf(comp.pdfBeside) }
        var autoClean by remember(comp.id) { mutableStateOf(comp.autoClean) }
        var lent by remember(comp.id) { mutableStateOf(comp.lent) }
        var enabled by remember(comp.id) { mutableStateOf(comp.enabled) }

        AlertDialog(
            onDismissRequest = { editingComp = null },
            title = { Text(comp.name) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    SettingSwitch("Enabled", enabled) { enabled = it }
                    SettingSwitch("Watch files for changes", watch) { watch = it }
                    SettingSwitch("Copy PDF beside .tex", pdfBeside) { pdfBeside = it }
                    if (comp.tex?.sandbox == true) {
                        SettingSwitch("Lend guest space to others", lent) { lent = it }
                    }
                    SectionLabel("Auto-clean leftovers")
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("off", "after_build", "daily").forEach { mode ->
                            FilterChip(
                                selected = autoClean == mode,
                                onClick = { autoClean = mode },
                                label = { Text(mode.replace('_', ' ')) },
                                shape = CardShape,
                            )
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    val cid = comp.id
                    editingComp = null
                    scope.launch {
                        try {
                            env.api.patch(
                                "computers/$cid",
                                json(
                                    "enabled" to enabled,
                                    "watch" to watch,
                                    "pdf_beside" to pdfBeside,
                                    "auto_clean" to autoClean,
                                    "lent" to if (comp.tex?.sandbox == true) lent else null,
                                ),
                            )
                            env.showSnack("Computer settings saved")
                            load()
                        } catch (e: Exception) {
                            error = e.localizedMessage ?: "Couldn't update computer"
                        }
                    }
                }) { Text("Save", color = p.accent) }
            },
            dismissButton = { TextButton(onClick = { editingComp = null }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun SettingSwitch(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    val p = LocalPalette.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = MaterialTheme.typography.bodyMedium, color = p.ink, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}

// ------------------------------------------------------------------ Suggestions Screen

@Composable
fun SuggestionsScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var items by remember { mutableStateOf<List<Suggestion>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    suspend fun load() {
        loading = true
        error = ""
        try {
            items = env.api.get("suggestions").rows("suggestions").map(Suggestion::from)
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load suggestions"
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick) { load() }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }
        if (items.isEmpty() && !loading) {
            item(key = "empty") {
                EmptyBox("No suggestions", "When Texloft spots drafts that might belong together, they appear here.")
            }
        }
        items(items, key = { it.id }) { s ->
            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        if (s.kind == "merge") "Same document?" else "Split drafts?",
                        style = MaterialTheme.typography.titleMedium,
                        color = p.ink,
                    )
                    StatusPill("${(s.score * 100).toInt()}% · ${s.by}", p.accent)
                }
                if (s.reason.isNotBlank()) MutedText(s.reason)
                s.projects.forEach { sp ->
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(CardShape)
                            .background(p.panelAlt)
                            .border(1.dp, p.line, CardShape)
                            .clickable { env.openProject(sp.id, "read") }
                            .padding(10.dp),
                    ) {
                        Text(sp.title, style = MaterialTheme.typography.titleSmall, color = p.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        MutedText(sp.path, maxLines = 1)
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = {
                            scope.launch {
                                try {
                                    env.api.post("suggestions/${s.id}/accept", JSONObject())
                                    env.showSnack("Suggestion applied")
                                    env.triggerRefresh()
                                    load()
                                } catch (e: Exception) {
                                    error = e.localizedMessage ?: "Couldn't apply suggestion"
                                }
                            }
                        },
                        shape = CardShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.accent, contentColor = p.onAccent),
                    ) { Text("Accept") }
                    OutlinedButton(
                        onClick = {
                            scope.launch {
                                try {
                                    env.api.post("suggestions/${s.id}/dismiss", JSONObject())
                                    env.showSnack("Dismissed")
                                    load()
                                } catch (e: Exception) {
                                    error = e.localizedMessage ?: "Couldn't dismiss"
                                }
                            }
                        },
                        border = BorderStroke(1.dp, p.line),
                        shape = CardShape,
                    ) { Text("Dismiss", color = p.ink) }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ Activity Screen

@Composable
fun ActivityScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var items by remember { mutableStateOf<List<ActivityItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var forceUndoId by remember { mutableStateOf<Int?>(null) }

    suspend fun load() {
        loading = true
        error = ""
        try {
            items = env.api.get("activity", mapOf("limit" to "80")).rows("activity").map(ActivityItem::from)
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load activity"
        } finally {
            loading = false
        }
    }

    fun doUndo(id: Int, force: Boolean = false) {
        scope.launch {
            try {
                env.api.post("activity/$id/undo", json("force" to force))
                env.showSnack("Undone")
                env.triggerRefresh()
                load()
            } catch (e: ApiError) {
                if (e.code == 409 && !force) {
                    forceUndoId = id
                } else {
                    error = e.localizedMessage ?: "Undo failed"
                }
            } catch (e: Exception) {
                error = e.localizedMessage ?: "Undo failed"
            }
        }
    }

    LaunchedEffect(env.refreshTick) { load() }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }
        if (items.isEmpty() && !loading) {
            item(key = "empty") { EmptyBox("No recent activity", "Saves, merges, cleans, and agent edits show up here.") }
        }
        items(items, key = { it.id }) { a ->
            Panel(
                padding = 12.dp,
                onClick = a.projectId?.let { pid -> { env.openProject(pid, "read") } },
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            "${a.label} · ${a.target}",
                            style = MaterialTheme.typography.titleSmall,
                            color = p.ink,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                        MutedText("${a.who}${viaWords(a.via)} · ${relativeTime(a.at)}${if (a.undone) " · undone" else ""}")
                    }
                    if (a.canUndo && !a.undone) {
                        TextButton(onClick = { doUndo(a.id) }) {
                            Text("Undo", color = p.accent)
                        }
                    }
                }
            }
        }
    }

    forceUndoId?.let { id ->
        AlertDialog(
            onDismissRequest = { forceUndoId = null },
            title = { Text("Changed since then") },
            text = { Text("This file or project was modified again after that action. Undo anyway?") },
            confirmButton = {
                TextButton(onClick = { forceUndoId = null; doUndo(id, force = true) }) {
                    Text("Undo anyway", color = p.error)
                }
            },
            dismissButton = { TextButton(onClick = { forceUndoId = null }) { Text("Cancel") } },
        )
    }
}

// ------------------------------------------------------------------ Storage Screen

@Composable
fun StorageScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    var storage by remember { mutableStateOf<StorageResponse?>(null) }
    var phoneBytes by remember { mutableStateOf(env.store.offline.cache.totalBytes()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    LaunchedEffect(env.refreshTick) {
        loading = true
        try {
            storage = StorageResponse.from(env.api.get("storage"))
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load storage"
        } finally {
            loading = false
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "h") { SerifHeading("Storage") }
        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error) }

        item(key = "phone") {
            Panel {
                SectionLabel("On this phone")
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column {
                        Text(formatBytes(phoneBytes), style = MaterialTheme.typography.titleLarge, color = p.ink)
                        MutedText("Offline cache limit: ${env.store.offlineLimitMb} MB")
                    }
                    OutlinedButton(
                        onClick = {
                            env.store.offline.cache.clear()
                            phoneBytes = env.store.offline.cache.totalBytes()
                            env.showSnack("Offline cache cleared")
                        },
                        border = BorderStroke(1.dp, p.line),
                        shape = CardShape,
                    ) { Text("Clear", color = p.ink) }
                }
            }
        }

        storage?.let { s ->
            item(key = "server") {
                Panel {
                    SectionLabel("Server")
                    Text(formatBytes(s.total), style = MaterialTheme.typography.titleLarge, color = p.ink)
                    MutedText("Sources ${formatBytes(s.sources)} · States ${formatBytes(s.states)} · PDFs ${formatBytes(s.pdfs)} · Thumbs ${formatBytes(s.thumbs)}")
                }
            }
            if (s.computers.isNotEmpty()) {
                item(key = "ch") { SectionLabel("Computers") }
                items(s.computers, key = { "sc-${it.id}" }) { c ->
                    Panel {
                        Text(c.name, style = MaterialTheme.typography.titleSmall, color = p.ink)
                        MutedText("Projects ${formatBytes(c.projectsBytes)} · Figures ${formatBytes(c.figuresBytes)} · Leftovers ${formatBytes(c.leftoversBytes)} · Trash ${formatBytes(c.trashBytes)}")
                    }
                }
            }
            if (s.biggest.isNotEmpty()) {
                item(key = "bh") { SectionLabel("Largest documents") }
                items(s.biggest, key = { "bg-${it.projectId}" }) { b ->
                    Panel(onClick = { env.openProject(b.projectId, "read") }, padding = 11.dp) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(b.title, style = MaterialTheme.typography.bodyMedium, color = p.ink, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                            Spacer(Modifier.width(8.dp))
                            MutedText(formatBytes(b.bytes))
                        }
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ People & Invites (Admins)

@Composable
fun PeopleScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var data by remember { mutableStateOf<PeopleResponse?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var showInvite by remember { mutableStateOf(false) }
    var inviteEmail by remember { mutableStateOf("") }
    var inviteRole by remember { mutableStateOf("member") }
    var createdLink by remember { mutableStateOf<String?>(null) }

    suspend fun load() {
        loading = data == null
        error = ""
        try {
            data = PeopleResponse.from(env.api.get("admin/people"))
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load people"
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick) { load() }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "hdr") {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                MutedText("You see counts here, never anyone's documents", modifier = Modifier.weight(1f))
                Button(
                    onClick = { showInvite = true },
                    shape = CardShape,
                    colors = ButtonDefaults.buttonColors(containerColor = p.accent, contentColor = p.onAccent),
                ) { Text("Invite") }
            }
        }
        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }

        data?.let { d ->
            item(key = "ph") { SectionLabel("Accounts (${d.people.size})") }
            items(d.people, key = { "u-${it.id}" }) { person ->
                Panel {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(person.name.ifBlank { person.email }, style = MaterialTheme.typography.titleSmall, color = p.ink)
                            MutedText(person.email)
                            MutedText("${count(person.projects, "document")} · ${count(person.computers, "computer")} · ${formatBytes(person.bytes)}")
                        }
                        StatusPill(if (person.disabled) "Disabled" else person.role, if (person.disabled) p.error else p.accent)
                    }
                    if (person.role != "owner") {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(
                                onClick = {
                                    scope.launch {
                                        try {
                                            env.api.patch("admin/people/${person.id}", json("disabled" to !person.disabled))
                                            load()
                                        } catch (e: Exception) {
                                            error = e.localizedMessage ?: "Update failed"
                                        }
                                    }
                                },
                                border = BorderStroke(1.dp, p.line),
                                shape = CardShape,
                            ) { Text(if (person.disabled) "Enable" else "Disable", color = p.ink) }
                            OutlinedButton(
                                onClick = {
                                    scope.launch {
                                        try {
                                            val res = env.api.post("admin/people/${person.id}/reset-link", JSONObject())
                                            createdLink = env.api.base + res.str("path")
                                        } catch (e: Exception) {
                                            error = e.localizedMessage ?: "Reset link failed"
                                        }
                                    }
                                },
                                border = BorderStroke(1.dp, p.line),
                                shape = CardShape,
                            ) { Text("Reset link", color = p.accent) }
                        }
                    }
                }
            }

            item(key = "ih") { SectionLabel("Pending invites (${d.invites.size})") }
            if (d.invites.isEmpty()) {
                item(key = "ie") { MutedText("No active invites.") }
            } else {
                items(d.invites, key = { "inv-${it.id}" }) { inv ->
                    Panel(padding = 11.dp) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(inv.email ?: "Any email", style = MaterialTheme.typography.titleSmall, color = p.ink)
                                MutedText("Role ${inv.role} · by ${inv.invitedBy}")
                            }
                            TextButton(onClick = {
                                scope.launch {
                                    try {
                                        env.api.delete("admin/invites/${inv.id}")
                                        load()
                                    } catch (e: Exception) {
                                        error = e.localizedMessage ?: "Couldn't revoke invite"
                                    }
                                }
                            }) { Text("Revoke", color = p.error) }
                        }
                    }
                }
            }
        }
    }

    if (showInvite) {
        AlertDialog(
            onDismissRequest = { showInvite = false },
            title = { Text("Create invite") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(
                        value = inviteEmail,
                        onValueChange = { inviteEmail = it },
                        label = { Text("Email (optional)") },
                        placeholder = { Text("colleague@example.com") },
                        singleLine = true,
                    )
                    if (env.store.userRole == "owner") {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            listOf("member", "admin").forEach { r ->
                                FilterChip(selected = inviteRole == r, onClick = { inviteRole = r }, label = { Text(r) }, shape = CardShape)
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    showInvite = false
                    scope.launch {
                        try {
                            val res = env.api.post(
                                "admin/invites",
                                json("email" to inviteEmail.trim().ifBlank { null }, "role" to inviteRole, "days" to 7),
                            )
                            inviteEmail = ""
                            createdLink = env.api.base + res.str("path")
                            load()
                        } catch (e: Exception) {
                            error = e.localizedMessage ?: "Couldn't create invite"
                        }
                    }
                }) { Text("Create", color = p.accent) }
            },
            dismissButton = { TextButton(onClick = { showInvite = false }) { Text("Cancel") } },
        )
    }

    createdLink?.let { link ->
        AlertDialog(
            onDismissRequest = { createdLink = null },
            title = { Text("Link ready") },
            text = {
                Text(
                    link,
                    style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                    color = p.ink,
                )
            },
            confirmButton = {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = {
                        copyText(context, "Texloft link", link)
                        env.showSnack("Link copied")
                    }) { Text("Copy", color = p.accent) }
                    TextButton(onClick = {
                        shareText(context, "Texloft link", link)
                    }) { Text("Share", color = p.accent) }
                }
            },
            dismissButton = { TextButton(onClick = { createdLink = null }) { Text("Close") } },
        )
    }
}

// ------------------------------------------------------------------ Settings Screen

@Composable
fun SettingsScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var theme by remember { mutableStateOf(env.themeMode) }
    var limitMb by remember { mutableStateOf(env.store.offlineLimitMb) }
    var darkPages by remember { mutableStateOf(env.store.darkPages) }
    var pressOpensSource by remember { mutableStateOf(env.store.pressOpensSource) }
    var notifyBuilds by remember { mutableStateOf(env.store.notifyBuilds) }
    var notifyLibrary by remember { mutableStateOf(env.store.notifyLibrary) }
    var buildOnSave by remember { mutableStateOf(false) }
    var signingOut by remember { mutableStateOf<String?>(null) }
    signingOut?.let { SignOut(env, it) { signingOut = null } }

    LaunchedEffect(Unit) {
        runCatching {
            val s = env.api.get("settings")
            buildOnSave = s.optBoolean("build_on_save")
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {

        item(key = "theme") {
            Panel {
                SectionLabel("Appearance")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("system" to "System", "dark" to "Dark", "paper" to "Paper").forEach { (k, label) ->
                        FilterChip(
                            selected = theme == k,
                            onClick = {
                                theme = k
                                env.setTheme(k)
                                if (k == "dark" || k == "paper") {
                                    scope.launch { runCatching { env.api.patch("settings", json("theme" to k)) } }
                                }
                            },
                            label = { Text(label) },
                            shape = CardShape,
                        )
                    }
                }
            }
        }

        item(key = "reader") {
            Panel {
                SectionLabel("Reading PDFs")
                SettingSwitch("Dark pages", darkPages) {
                    darkPages = it
                    env.store.darkPages = it
                }
                SettingSwitch("Long press opens the LaTeX source", pressOpensSource) {
                    pressOpensSource = it
                    env.store.pressOpensSource = it
                }
                MutedText(
                    when {
                        pressOpensSource -> "A long press on a page goes to that line in the source. Turn this off to select text instead."
                        PdfDoc.canReadText -> "A long press on a page selects text, to copy, share or look up."
                        else -> "This phone's Android can't read the text of a PDF, so a long press does nothing."
                    },
                )
            }
        }

        item(key = "offline") {
            Panel {
                SectionLabel("Offline library")
                Text("Cache limit: $limitMb MB", style = MaterialTheme.typography.titleSmall, color = p.ink)
                MutedText("Opened and starred documents keep their PDF and sources on this phone (LRU).")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(250, 500, 1024, 2048).forEach { mb ->
                        FilterChip(
                            selected = limitMb == mb,
                            onClick = {
                                limitMb = mb
                                env.store.offlineLimitMb = mb
                            },
                            label = { Text(if (mb >= 1024) "${mb / 1024} GB" else "$mb MB") },
                            shape = CardShape,
                        )
                    }
                }
                MutedText("Currently using ${formatBytes(env.store.offline.cache.totalBytes())}")
            }
        }

        item(key = "notify") {
            Panel {
                SectionLabel("Notifications")
                SettingSwitch("Builds channel (build finished or failed)", notifyBuilds) {
                    notifyBuilds = it
                    env.store.notifyBuilds = it
                }
                SettingSwitch("Library channel (new versions, missing figures)", notifyLibrary) {
                    notifyLibrary = it
                    env.store.notifyLibrary = it
                    scope.launch { runCatching { env.api.patch("settings", json("notify" to json("scans" to it))) } }
                }
                MutedText("Deadline reminders fire 7 days and 1 day before a due date.")
            }
        }

        item(key = "editor") {
            Panel {
                SectionLabel("Editor")
                SettingSwitch("Build automatically after saving", buildOnSave) {
                    buildOnSave = it
                    scope.launch { runCatching { env.api.patch("settings", json("build_on_save" to it)) } }
                }
            }
        }

        item(key = "danger") {
            Panel {
                SectionLabel("Sessions")
                OutlinedButton(
                    onClick = { signingOut = "auth/logout-all" },
                    border = BorderStroke(1.dp, p.error.copy(alpha = 0.5f)),
                    shape = CardShape,
                ) { Text("Sign out of all devices", color = p.error) }
            }
        }
    }
}

/** Only worth a word when it wasn't done by hand in one of the apps. */
private fun viaWords(via: String) = when (via) {
    "mcp" -> " (agent)"
    "api" -> " (script)"
    "cli" -> " (terminal)"
    "press" -> " (computer)"
    else -> ""
}

/**
 * Signing out takes this account's documents off the phone, so the next person to sign in here
 * finds nothing of them. Asks first when there are edits that only exist on this phone.
 */
@Composable
private fun SignOut(env: TexloftEnv, route: String, onDismiss: () -> Unit) {
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()
    val unsaved = remember { env.store.offline.drafts.all() }
    fun go() {
        scope.launch {
            runCatching { env.api.post(route, JSONObject()) }
            env.store.offline.clearAll()
            env.logout()
        }
    }
    if (unsaved.isEmpty()) {
        LaunchedEffect(route) { go() }
        return
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Unsaved edits") },
        text = {
            MutedText(
                unsaved.joinToString(", ") { it.path.substringAfterLast('/') } +
                    (if (unsaved.size == 1) " has edits" else " have edits") +
                    " that haven't reached the computer yet. Signing out deletes them."
            )
        },
        confirmButton = { TextButton(onClick = { go() }) { Text("Delete and sign out", color = p.error) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Stay") } },
    )
}
