package com.openvibes.texloft

import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LibraryScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var home by remember { mutableStateOf<HomeResponse?>(null) }
    var projects by remember { mutableStateOf<List<Project>>(emptyList()) }
    var facets by remember { mutableStateOf<ProjectFacets?>(null) }
    var shelves by remember { mutableStateOf<List<Shelf>>(emptyList()) }
    var computers by remember { mutableStateOf<List<Computer>>(emptyList()) }

    var kindFilter by rememberSaveable { mutableStateOf("") }
    var statusFilter by rememberSaveable { mutableStateOf("") }
    var shelfFilter by rememberSaveable { mutableStateOf(env.store.lastShelf) }
    var computerFilter by rememberSaveable { mutableStateOf<Int?>(null) }
    var starredOnly by rememberSaveable { mutableStateOf(false) }
    var sortBy by rememberSaveable { mutableStateOf("updated") }
    var listMode by rememberSaveable { mutableStateOf(env.store.listMode) }

    var loading by remember { mutableStateOf(true) }
    var refreshing by remember { mutableStateOf(false) }
    var offlineNotice by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var showFilters by remember { mutableStateOf(false) }
    var namingShelf by remember { mutableStateOf(false) }

    // The project whose revisions are laid out, and those revisions once they are here
    var openStack by rememberSaveable { mutableStateOf<Int?>(null) }
    var revisions by remember { mutableStateOf<List<Version>?>(null) }

    val filtersOn = listOf(kindFilter.isNotEmpty(), statusFilter.isNotEmpty(), computerFilter != null, starredOnly).count { it }

    fun pickShelf(id: Int?) {
        shelfFilter = id
        env.store.lastShelf = id
        openStack = null
    }

    fun applyLocalFilter(all: List<Project>): List<Project> {
        var list = all.filter { !it.hidden }
        if (kindFilter.isNotEmpty()) list = list.filter { it.kind == kindFilter }
        if (statusFilter.isNotEmpty()) list = list.filter { it.status == statusFilter }
        if (shelfFilter != null) list = list.filter { shelfFilter in it.shelfIds }
        if (computerFilter != null) list = list.filter { pr -> pr.computers.any { it.id == computerFilter } }
        if (starredOnly) list = list.filter { it.starred }
        return when (sortBy) {
            "title" -> list.sortedBy { it.title.lowercase() }
            "deadline" -> list.sortedWith(compareBy<Project> { it.deadline == null }.thenBy { it.deadline ?: "9999" })
            "created" -> list.sortedByDescending { it.createdAt }
            else -> list.sortedByDescending { it.updatedAt }
        }
    }

    suspend fun load(isPull: Boolean = false) {
        if (isPull) refreshing = true else if (projects.isEmpty()) loading = true
        error = ""
        val shelf = shelfFilter
        val shelfKey = shelf?.let { "projects_shelf_$it" }
        try {
            val params = buildMap {
                if (kindFilter.isNotEmpty()) put("kind", kindFilter)
                if (statusFilter.isNotEmpty()) put("status", statusFilter)
                if (shelf != null) put("shelf", shelf.toString())
                if (computerFilter != null) put("computer", computerFilter.toString())
                if (starredOnly) put("starred", "1")
                put("sort", sortBy)
                put("limit", "100")
            }
            val homeJson = env.api.get("home")
            val shelfJson = runCatching { env.api.get("shelves") }.getOrNull()
            if (shelfJson != null) {
                shelves = shelfJson.rows("shelves").map(Shelf::from)
                env.store.offline.putJson("shelves", shelfJson)
                if (shelf != null && shelves.none { it.id == shelf }) {     // deleted somewhere else
                    pickShelf(null)
                    return
                }
            }
            val projJson = env.api.get("projects", params)
            val compJson = runCatching { env.api.get("computers") }.getOrNull()

            env.store.offline.putJson("home", homeJson)
            if (filtersOn == 0) env.store.offline.putJson(shelfKey ?: "projects_all", projJson)
            if (compJson != null) env.store.offline.putJson("computers", compJson)

            home = HomeResponse.from(homeJson)
            val resp = ProjectListResponse.from(projJson)
            projects = resp.projects
            facets = resp.facets
            if (compJson != null) computers = compJson.rows("computers").map(Computer::from)
            offlineNotice = false
        } catch (e: ApiError) {
            if (e.code == 401) {
                env.logout()
                return
            }
            error = e.localizedMessage ?: "Couldn't load library"
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            // Fall back quietly to cached library when offline
            val cachedHome = env.store.offline.getJson("home")
            val cachedProjs = env.store.offline.getJson("projects_all") ?: shelfKey?.let { env.store.offline.getJson(it) }
            val cachedShelves = env.store.offline.getJson("shelves")
            val cachedComps = env.store.offline.getJson("computers")
            if (cachedProjs != null) {
                if (cachedHome != null) home = HomeResponse.from(cachedHome)
                val resp = ProjectListResponse.from(cachedProjs)
                facets = resp.facets
                projects = applyLocalFilter(resp.projects)
                if (cachedShelves != null) shelves = cachedShelves.rows("shelves").map(Shelf::from)
                if (cachedComps != null) computers = cachedComps.rows("computers").map(Computer::from)
                offlineNotice = true
            } else {
                error = "No connection and no saved library yet."
            }
        } finally {
            loading = false
            refreshing = false
        }
    }

    LaunchedEffect(kindFilter, statusFilter, shelfFilter, computerFilter, starredOnly, sortBy, env.refreshTick) {
        load()
    }

    LaunchedEffect(openStack, env.refreshTick) {
        val id = openStack
        if (id == null) { revisions = null; return@LaunchedEffect }
        if (revisions?.firstOrNull()?.projectId != id) revisions = null
        val json = try {
            env.api.get("projects/$id").also { env.store.offline.putJson("project:$id", it) }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            env.store.offline.getJson("project:$id")
        }
        if (json != null) revisions = ProjectDetail.from(json).versions
        else {
            openStack = null
            env.showSnack("Couldn't open the stack")
        }
    }

    val isScanning = env.scanningComputers.isNotEmpty() || computers.any { it.scanning }
    val onShelf = shelfFilter != null
    val docs = remember(projects, onShelf) {
        if (onShelf) standTogether(projects) else projects.map { ShelvedDoc(it, null) }
    }
    val plates = docs.any { it.plate != null }

    @Composable
    fun Tray(proj: Project) = RevisionTray(
        project = proj,
        versions = revisions,
        onOpen = { v -> env.navigate(Route.ProjectView(proj.id, "read", v.id.takeIf { it != proj.mainVersionId })) },
        onCompare = { env.openCompare(proj.id, null, null) },
        onClose = { openStack = null },
    )

    PullToRefreshBox(
        isRefreshing = refreshing,
        onRefresh = { scope.launch { load(isPull = true) } },
        modifier = Modifier.fillMaxSize(),
    ) {
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val columns = (maxWidth / 190.dp).toInt().coerceIn(2, 6)
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 28.dp),
            ) {
                if (offlineNotice || env.offlineMode) {
                    item(key = "offline") { OfflineQuietBanner() }
                }

                item(key = "shelves") {
                    ShelfBar(
                        shelves = shelves,
                        selected = shelfFilter,
                        allCovers = home?.recent.orEmpty().mapNotNull { it.coverUrl },
                        allCount = home?.counts?.projects ?: 0,
                        onPick = ::pickShelf,
                        onNew = { namingShelf = true },
                    )
                }

                item(key = "controls") {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(start = 14.dp, end = 6.dp, top = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            when {
                                isScanning -> env.scanningComputers.values.firstOrNull()
                                    ?.let { "Scanning, ${it.counts.texFiles} files so far" } ?: "Scanning"
                                loading -> ""
                                else -> count(projects.size, "document")
                            },
                            style = MaterialTheme.typography.bodyMedium,
                            color = if (isScanning) p.accent else p.muted,
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(onClick = { showFilters = true }) {
                            Icon(Icons.Outlined.Tune, null, Modifier.size(18.dp), tint = if (filtersOn > 0) p.accent else p.muted)
                            Spacer(Modifier.width(6.dp))
                            Text(if (filtersOn > 0) "Filter ($filtersOn)" else "Filter", color = if (filtersOn > 0) p.accent else p.ink)
                        }
                        IconButton(onClick = { listMode = !listMode; env.store.listMode = listMode }) {
                            Icon(
                                if (listMode) Icons.Outlined.GridView else Icons.Outlined.ViewAgenda,
                                contentDescription = if (listMode) "Show on boards" else "Show as a list",
                                tint = p.muted,
                                modifier = Modifier.size(20.dp),
                            )
                        }
                    }
                }

                if (error.isNotEmpty()) {
                    item(key = "error") {
                        Box(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
                            ErrorBanner(error, onRetry = { scope.launch { load() } })
                        }
                    }
                }

                if (loading) {
                    item(key = "loading") {
                        Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator(color = p.accent)
                        }
                    }
                } else if (projects.isEmpty() && error.isEmpty()) {
                    item(key = "empty") {
                        Column(
                            Modifier.fillMaxWidth().padding(horizontal = 32.dp, vertical = 48.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            val bare = onShelf && filtersOn == 0
                            Text(if (bare) "Nothing on this shelf yet" else "No documents here", style = MaterialTheme.typography.titleLarge, color = p.ink)
                            Text(
                                if (bare) "Open a document and choose Edit details to put it here." else "Clear the filter, or scan a computer.",
                                style = MaterialTheme.typography.bodyMedium, color = p.muted,
                                textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                            )
                        }
                    }
                } else if (listMode) {
                    items(docs, key = { "list-${it.project.id}" }) { doc ->
                        Column(Modifier.animateItem()) {
                            DocumentLine(
                                doc.project,
                                showVenue = onShelf,
                                open = openStack == doc.project.id,
                                onClick = { env.openProject(doc.project.id, "read") },
                                onToggle = { openStack = if (openStack == doc.project.id) null else doc.project.id },
                            )
                            if (openStack == doc.project.id) Tray(doc.project)
                        }
                    }
                } else {
                    items(docs.chunked(columns), key = { "row-${it.first().project.id}" }) { row ->
                        Column(Modifier.animateItem().padding(top = 6.dp, bottom = 18.dp)) {
                            BoardRow(
                                row = row,
                                columns = columns,
                                plates = plates,
                                openId = openStack,
                                onOpen = { env.openProject(it.id, "read") },
                                onToggle = { openStack = if (openStack == it.id) null else it.id },
                            )
                            row.find { it.project.id == openStack }?.let {
                                Spacer(Modifier.height(12.dp))
                                Tray(it.project)
                            }
                        }
                    }
                }
            }
        }
    }

    if (showFilters) {
        FilterSheet(
            facets = facets,
            computers = computers,
            sortBy = sortBy, onSort = { sortBy = it },
            kind = kindFilter, onKind = { kindFilter = it },
            status = statusFilter, onStatus = { statusFilter = it },
            computer = computerFilter, onComputer = { computerFilter = it },
            starred = starredOnly, onStarred = { starredOnly = it },
            anyOn = filtersOn > 0,
            onClear = { kindFilter = ""; statusFilter = ""; computerFilter = null; starredOnly = false },
            onDismiss = { showFilters = false },
        )
    }

    if (namingShelf) {
        var name by remember { mutableStateOf("") }
        var busy by remember { mutableStateOf(false) }
        AlertDialog(
            onDismissRequest = { namingShelf = false },
            containerColor = p.panel,
            title = { Text("New shelf") },
            text = {
                OutlinedTextField(name, { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            },
            confirmButton = {
                TextButton(
                    enabled = name.isNotBlank() && !busy,
                    onClick = {
                        busy = true
                        scope.launch {
                            try {
                                val made = Shelf.from(env.api.post("shelves", json("name" to name.trim())).obj("shelf"))
                                shelves = (shelves + made).sortedBy { it.name.lowercase() }
                                namingShelf = false
                                pickShelf(made.id)
                            } catch (e: Exception) {
                                env.showSnack(e.localizedMessage ?: "Couldn't make the shelf")
                            } finally {
                                busy = false
                            }
                        }
                    },
                ) { Text("Create") }
            },
            dismissButton = { TextButton(onClick = { namingShelf = false }) { Text("Cancel") } },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun FilterSheet(
    facets: ProjectFacets?,
    computers: List<Computer>,
    sortBy: String, onSort: (String) -> Unit,
    kind: String, onKind: (String) -> Unit,
    status: String, onStatus: (String) -> Unit,
    computer: Int?, onComputer: (Int?) -> Unit,
    starred: Boolean, onStarred: (Boolean) -> Unit,
    anyOn: Boolean,
    onClear: () -> Unit,
    onDismiss: () -> Unit,
) {
    val p = LocalPalette.current
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = p.panel,
    ) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(start = 18.dp, end = 18.dp, bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Sort and filter", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, color = p.ink)
                if (anyOn) TextButton(onClick = onClear) { Text("Clear", color = p.accent) }
            }
            Choices("Sort by", listOf("updated" to "Recently changed", "title" to "Title", "deadline" to "Deadline", "created" to "Newest added"), sortBy, onSort)
            Choices("Show", listOf("" to "All", "1" to "Starred"), if (starred) "1" else "") { onStarred(it == "1") }
            val kinds = facets?.kinds?.keys?.sorted().orEmpty().let { if (kind.isEmpty() || kind in it) it else it + kind }
            if (kinds.isNotEmpty()) Choices("Kind", listOf("" to "All") + kinds.map { it to it.replaceFirstChar(Char::uppercase) }, kind, onKind)
            val statuses = facets?.statuses?.keys?.sorted().orEmpty().let { if (status.isEmpty() || status in it) it else it + status }
            if (statuses.isNotEmpty()) Choices("Status", listOf("" to "Any") + statuses.map { it to statusWord(it) }, status, onStatus)
            if (computers.size > 1) Choices("Computer", listOf("" to "All") + computers.map { it.id.toString() to it.name }, computer?.toString().orEmpty()) { onComputer(it.toIntOrNull()) }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Choices(label: String, options: List<Pair<String, String>>, value: String, onPick: (String) -> Unit) {
    val p = LocalPalette.current
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(label, style = MaterialTheme.typography.labelLarge, color = p.muted)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            options.forEach { (k, name) ->
                FilterChip(selected = value == k, onClick = { onPick(k) }, label = { Text(name) }, shape = CardShape)
            }
        }
    }
}

@Composable
private fun DocumentLine(project: Project, showVenue: Boolean, open: Boolean, onClick: () -> Unit, onToggle: () -> Unit) {
    val p = LocalPalette.current
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick)) {
        Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 14.dp, top = 6.dp, bottom = 10.dp), verticalAlignment = Alignment.Bottom) {
            DocumentStack(project.title, project.coverUrl, project.versionsCount, Modifier.width(58.dp), laidOut = open, step = 2.dp)
            Column(Modifier.weight(1f).padding(start = 6.dp)) {
                if (showVenue && project.venue != null) {
                    Text(project.venue, style = MaterialTheme.typography.bodySmall.copy(fontSize = 13.sp), color = p.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                DocumentCaption(project, open, onToggle)
            }
        }
        HorizontalDivider(color = p.line, thickness = 1.dp)
    }
}

// ------------------------------------------------------------------ New Document / Import Screen

@Composable
fun NewDocumentScreen(importUri: String? = null, importName: String? = null) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var mode by rememberSaveable { mutableStateOf(if (importUri != null) "import" else "template") }
    var templates by remember { mutableStateOf<List<TemplateItem>>(emptyList()) }
    var computers by remember { mutableStateOf<List<Computer>>(emptyList()) }
    var selectedTemplate by rememberSaveable { mutableStateOf("article") }
    var selectedComputer by rememberSaveable { mutableStateOf<Int?>(null) }
    var title by rememberSaveable { mutableStateOf(importName?.substringBeforeLast('.') ?: "") }
    var folder by rememberSaveable { mutableStateOf("") }
    var pickedUri by remember { mutableStateOf<Uri?>(importUri?.let(Uri::parse)) }
    var pickedName by remember { mutableStateOf(importName ?: "") }
    var busy by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            pickedUri = uri
            val resolvedName = context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (c.moveToFirst() && idx >= 0) c.getString(idx) else null
            } ?: uri.lastPathSegment ?: "document.zip"
            pickedName = resolvedName
            if (title.isBlank()) title = resolvedName.substringBeforeLast('.')
        }
    }

    LaunchedEffect(Unit) {
        loading = true
        try {
            templates = env.api.get("templates").rows("templates").map(TemplateItem::from)
            computers = env.api.get("computers").rows("computers").map(Computer::from)
            if (templates.isNotEmpty() && templates.none { it.id == selectedTemplate }) {
                selectedTemplate = templates.first().id
            }
            selectedComputer = computers.firstOrNull { it.online }?.id ?: computers.firstOrNull()?.id
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load templates and computers"
        } finally {
            loading = false
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(
                selected = mode == "template",
                onClick = { mode = "template" },
                label = { Text("From template") },
                shape = CardShape,
            )
            FilterChip(
                selected = mode == "import",
                onClick = { mode = "import" },
                label = { Text("Import .zip / .tex") },
                shape = CardShape,
            )
        }

        if (loading) {
            LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line)
        }

        ErrorBanner(error)

        Panel {
            OutlinedTextField(
                value = title,
                onValueChange = { title = it },
                modifier = Modifier.fillMaxWidth(),
                label = { Text(if (mode == "import") "Title (optional)" else "Document title") },
                placeholder = { Text("Harmonic Analysis Notes") },
                singleLine = true,
            )

            OutlinedTextField(
                value = folder,
                onValueChange = { folder = it },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Folder (optional)") },
                placeholder = { Text("~/Papers/harmonic-notes") },
                singleLine = true,
            )

            SectionLabel("Computer")
            if (computers.isEmpty()) {
                MutedText("Add a computer in You → Computers first.")
            } else {
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    computers.forEach { c ->
                        FilterChip(
                            selected = selectedComputer == c.id,
                            onClick = { selectedComputer = c.id },
                            label = {
                                Text(if (c.online) c.name else "${c.name} (offline)")
                            },
                            shape = CardShape,
                        )
                    }
                }
            }
        }

        if (mode == "template") {
            SectionLabel("Templates")
            templates.forEach { tpl ->
                val sel = tpl.id == selectedTemplate
                Panel(
                    alt = sel,
                    onClick = { selectedTemplate = tpl.id },
                    modifier = if (sel) Modifier.border(1.dp, p.accent, CardShape) else Modifier,
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(tpl.name, style = MaterialTheme.typography.titleMedium, color = p.ink)
                        StatusPill("${tpl.kind} · ${tpl.engine}", if (sel) p.accent else p.muted)
                    }
                    if (tpl.description.isNotBlank()) MutedText(tpl.description)
                }
            }

            Button(
                onClick = {
                    val cid = selectedComputer ?: return@Button
                    busy = true
                    error = ""
                    scope.launch {
                        try {
                            val res = env.api.post(
                                "projects",
                                json(
                                    "title" to title.trim(),
                                    "computer_id" to cid,
                                    "folder" to folder.trim().ifBlank { null },
                                    "template_id" to selectedTemplate,
                                ),
                            )
                            val proj = Project.from(res.obj("project"))
                            env.triggerRefresh()
                            env.showSnack("Created ${proj.title}")
                            env.openProject(proj.id, "files")
                        } catch (e: Exception) {
                            error = e.localizedMessage ?: "Couldn't create document"
                        } finally {
                            busy = false
                        }
                    }
                },
                enabled = !busy && title.isNotBlank() && selectedComputer != null,
                modifier = Modifier.fillMaxWidth(),
                shape = CardShape,
                colors = ButtonDefaults.buttonColors(containerColor = p.accent, contentColor = p.onAccent),
            ) {
                Text(if (busy) "Creating…" else "Create document")
            }
        } else {
            Panel {
                SectionLabel("File to import")
                if (pickedUri != null) {
                    Text(pickedName.ifBlank { pickedUri.toString() }, style = MaterialTheme.typography.bodyMedium, color = p.ink)
                } else {
                    MutedText("Pick a .zip archive or a single .tex file (up to 200 MB).")
                }
                OutlinedButton(
                    onClick = { picker.launch(arrayOf("application/zip", "application/x-zip-compressed", "text/x-tex", "text/plain", "*/*")) },
                    border = BorderStroke(1.dp, p.line),
                    shape = CardShape,
                ) {
                    Icon(Icons.Outlined.UploadFile, null, Modifier.size(18.dp), tint = p.accent)
                    Spacer(Modifier.width(6.dp))
                    Text(if (pickedUri != null) "Choose another file" else "Pick .zip or .tex", color = p.accent)
                }
            }

            Button(
                onClick = {
                    val cid = selectedComputer ?: return@Button
                    val uri = pickedUri ?: return@Button
                    busy = true
                    error = ""
                    scope.launch {
                        try {
                            val bytes = withContext(Dispatchers.IO) {
                                context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                                    ?: error("Couldn't read selected file")
                            }
                            val fn = pickedName.ifBlank { "upload.zip" }
                            val mime = if (fn.endsWith(".tex", true)) "text/x-tex" else "application/zip"
                            val fields = buildMap {
                                put("computer_id", cid.toString())
                                if (title.isNotBlank()) put("title", title.trim())
                                if (folder.isNotBlank()) put("folder", folder.trim())
                            }
                            val res = env.api.uploadMultipart("projects/import", fn, mime, bytes, fields)
                            val proj = Project.from(res.obj("project"))
                            env.triggerRefresh()
                            env.showSnack("Imported ${proj.title}")
                            env.openProject(proj.id, "read")
                        } catch (e: Exception) {
                            error = e.localizedMessage ?: "Import failed"
                        } finally {
                            busy = false
                        }
                    }
                },
                enabled = !busy && pickedUri != null && selectedComputer != null,
                modifier = Modifier.fillMaxWidth(),
                shape = CardShape,
                colors = ButtonDefaults.buttonColors(containerColor = p.accent, contentColor = p.onAccent),
            ) {
                Text(if (busy) "Importing…" else "Import document")
            }
        }
    }
}
