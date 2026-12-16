package com.openvibes.texloft

import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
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
    var shelfFilter by rememberSaveable { mutableStateOf<Int?>(null) }
    var computerFilter by rememberSaveable { mutableStateOf<Int?>(null) }
    var starredOnly by rememberSaveable { mutableStateOf(false) }
    var sortBy by rememberSaveable { mutableStateOf("updated") }
    var listMode by rememberSaveable { mutableStateOf(env.store.listMode) }

    var loading by remember { mutableStateOf(true) }
    var refreshing by remember { mutableStateOf(false) }
    var offlineNotice by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var showSortMenu by remember { mutableStateOf(false) }
    var showKindMenu by remember { mutableStateOf(false) }
    var showStatusMenu by remember { mutableStateOf(false) }
    var showShelfMenu by remember { mutableStateOf(false) }
    var showCompMenu by remember { mutableStateOf(false) }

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
        try {
            val params = buildMap {
                if (kindFilter.isNotEmpty()) put("kind", kindFilter)
                if (statusFilter.isNotEmpty()) put("status", statusFilter)
                if (shelfFilter != null) put("shelf", shelfFilter.toString())
                if (computerFilter != null) put("computer", computerFilter.toString())
                if (starredOnly) put("starred", "1")
                put("sort", sortBy)
                put("limit", "100")
            }
            val homeJson = env.api.get("home")
            val projJson = env.api.get("projects", params)
            val shelfJson = runCatching { env.api.get("shelves") }.getOrNull()
            val compJson = runCatching { env.api.get("computers") }.getOrNull()

            env.store.offline.putJson("home", homeJson)
            if (kindFilter.isEmpty() && statusFilter.isEmpty() && shelfFilter == null && computerFilter == null && !starredOnly) {
                env.store.offline.putJson("projects_all", projJson)
            }
            if (shelfJson != null) env.store.offline.putJson("shelves", shelfJson)
            if (compJson != null) env.store.offline.putJson("computers", compJson)

            home = HomeResponse.from(homeJson)
            val resp = ProjectListResponse.from(projJson)
            projects = resp.projects
            facets = resp.facets
            if (shelfJson != null) shelves = shelfJson.rows("shelves").map(Shelf::from)
            if (compJson != null) computers = compJson.rows("computers").map(Computer::from)
            offlineNotice = false
        } catch (e: ApiError) {
            if (e.code == 401) {
                env.logout()
                return
            }
            error = e.localizedMessage ?: "Couldn't load library"
        } catch (_: Exception) {
            // Fall back quietly to cached library when offline
            val cachedHome = env.store.offline.getJson("home")
            val cachedProjs = env.store.offline.getJson("projects_all")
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

    val isScanning = env.scanningComputers.isNotEmpty() || computers.any { it.scanning }

    PullToRefreshBox(
        isRefreshing = refreshing,
        onRefresh = { scope.launch { load(isPull = true) } },
        modifier = Modifier.fillMaxSize(),
    ) {
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (offlineNotice || env.offlineMode) {
                item(key = "offline") { OfflineQuietBanner() }
            }

            // Live scan progress banner if any computer is scanning
            if (isScanning) {
                item(key = "scanning") {
                    Panel(modifier = Modifier.padding(horizontal = 16.dp), alt = true) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(16.dp),
                                strokeWidth = 2.dp,
                                color = p.accent,
                            )
                            val activeScan = env.scanningComputers.values.firstOrNull()
                            Text(
                                text = if (activeScan != null)
                                    "Scanning… ${activeScan.counts.texFiles} .tex files, ${activeScan.counts.versions} versions"
                                else "Scanning computers…",
                                style = MaterialTheme.typography.bodySmall,
                                color = p.ink,
                            )
                        }
                        LinearProgressIndicator(
                            modifier = Modifier.fillMaxWidth(),
                            color = p.accent,
                            trackColor = p.line,
                        )
                    }
                }
            }

            // Needs you line
            val attention = home?.attention.orEmpty()
            if (attention.isNotEmpty()) {
                item(key = "needs-you") {
                    Column(
                        modifier = Modifier.padding(horizontal = 16.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        SectionLabel("Needs you")
                        Row(
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            attention.take(6).forEach { item ->
                                val col = when (item.kind) {
                                    "failed", "missing" -> p.error
                                    "stale", "offline" -> p.warning
                                    else -> p.accent
                                }
                                Row(
                                    modifier = Modifier
                                        .clip(CardShape)
                                        .background(p.panel)
                                        .border(1.dp, p.line, CardShape)
                                        .clickable {
                                            when {
                                                item.projectId != null -> env.openProject(
                                                    item.projectId,
                                                    if (item.kind == "missing") "figures" else "read",
                                                )
                                                item.kind == "suggestion" -> env.navigate(Route.Suggestions)
                                                item.kind == "leftovers" -> env.navigate(Route.CleanUp)
                                                item.kind == "offline" -> env.navigate(Route.Computers)
                                            }
                                        }
                                        .padding(horizontal = 10.dp, vertical = 7.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    Box(Modifier.size(7.dp).clip(CardShape).background(col))
                                    Text(
                                        item.text,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = p.ink,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // Deadlines strip
            val deadlines = home?.deadlines.orEmpty()
            if (deadlines.isNotEmpty()) {
                item(key = "deadlines") {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        SectionLabel("Deadlines", modifier = Modifier.padding(horizontal = 16.dp))
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = 16.dp),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            items(deadlines, key = { "dl-${it.id}" }) { proj ->
                                val dl = describeDeadline(proj.deadline)
                                val col = when (dl?.urgency) {
                                    DeadlineUrgency.OVERDUE -> p.error
                                    DeadlineUrgency.SOON -> p.warning
                                    else -> p.accent
                                }
                                Column(
                                    modifier = Modifier
                                        .widthIn(min = 170.dp, max = 230.dp)
                                        .clip(CardShape)
                                        .background(p.panel)
                                        .border(1.dp, p.line, CardShape)
                                        .clickable { env.openProject(proj.id, "read") }
                                        .padding(11.dp),
                                    verticalArrangement = Arrangement.spacedBy(3.dp),
                                ) {
                                    Text(
                                        dl?.text ?: proj.deadline.orEmpty(),
                                        style = MaterialTheme.typography.labelMedium,
                                        color = col,
                                        maxLines = 1,
                                    )
                                    Text(
                                        proj.title,
                                        style = MaterialTheme.typography.titleSmall,
                                        color = p.ink,
                                        maxLines = 2,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    proj.venue?.let {
                                        MutedText(it, maxLines = 1)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Filter chips + Sort + Grid/List toggle
            item(key = "controls") {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .horizontalScroll(rememberScrollState())
                            .padding(horizontal = 16.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        // Starred toggle chip
                        FilterChip(
                            selected = starredOnly,
                            onClick = { starredOnly = !starredOnly },
                            label = { Text("Starred") },
                            leadingIcon = {
                                Icon(
                                    if (starredOnly) Icons.Outlined.Star else Icons.Outlined.StarOutline,
                                    null,
                                    Modifier.size(16.dp),
                                )
                            },
                            shape = CardShape,
                        )

                        // Kind dropdown chip
                        Box {
                            FilterChip(
                                selected = kindFilter.isNotEmpty(),
                                onClick = { showKindMenu = true },
                                label = { Text(if (kindFilter.isEmpty()) "Kind" else kindFilter.replaceFirstChar { it.uppercase() }) },
                                trailingIcon = { Icon(Icons.Outlined.ArrowDropDown, null, Modifier.size(16.dp)) },
                                shape = CardShape,
                            )
                            DropdownMenu(showKindMenu, { showKindMenu = false }) {
                                DropdownMenuItem(text = { Text("All kinds") }, onClick = { kindFilter = ""; showKindMenu = false })
                                val kinds = (facets?.kinds?.keys?.toList().orEmpty() + listOf("paper", "thesis", "slides", "report", "notes", "resume", "letter", "proposal", "figure", "template")).distinct()
                                kinds.forEach { k ->
                                    val count = facets?.kinds?.get(k)
                                    DropdownMenuItem(
                                        text = { Text(if (count != null) "${k.replaceFirstChar { it.uppercase() }} ($count)" else k.replaceFirstChar { it.uppercase() }) },
                                        onClick = { kindFilter = k; showKindMenu = false },
                                    )
                                }
                            }
                        }

                        // Status dropdown chip
                        Box {
                            FilterChip(
                                selected = statusFilter.isNotEmpty(),
                                onClick = { showStatusMenu = true },
                                label = { Text(if (statusFilter.isEmpty()) "Status" else statusFilter.replaceFirstChar { it.uppercase() }) },
                                trailingIcon = { Icon(Icons.Outlined.ArrowDropDown, null, Modifier.size(16.dp)) },
                                shape = CardShape,
                            )
                            DropdownMenu(showStatusMenu, { showStatusMenu = false }) {
                                DropdownMenuItem(text = { Text("Any status") }, onClick = { statusFilter = ""; showStatusMenu = false })
                                listOf("drafting", "review", "submitted", "accepted", "published", "rejected", "archived").forEach { st ->
                                    DropdownMenuItem(
                                        text = { Text(st.replaceFirstChar { it.uppercase() }) },
                                        onClick = { statusFilter = st; showStatusMenu = false },
                                    )
                                }
                            }
                        }

                        // Shelf dropdown chip
                        if (shelves.isNotEmpty()) {
                            Box {
                                val shelfName = shelves.find { it.id == shelfFilter }?.name
                                FilterChip(
                                    selected = shelfFilter != null,
                                    onClick = { showShelfMenu = true },
                                    label = { Text(shelfName ?: "Shelf") },
                                    trailingIcon = { Icon(Icons.Outlined.ArrowDropDown, null, Modifier.size(16.dp)) },
                                    shape = CardShape,
                                )
                                DropdownMenu(showShelfMenu, { showShelfMenu = false }) {
                                    DropdownMenuItem(text = { Text("All shelves") }, onClick = { shelfFilter = null; showShelfMenu = false })
                                    shelves.forEach { sh ->
                                        DropdownMenuItem(
                                            text = { Text("${sh.name} (${sh.projects})") },
                                            onClick = { shelfFilter = sh.id; showShelfMenu = false },
                                        )
                                    }
                                }
                            }
                        }

                        // Computer dropdown chip
                        if (computers.isNotEmpty()) {
                            Box {
                                val compName = computers.find { it.id == computerFilter }?.name
                                FilterChip(
                                    selected = computerFilter != null,
                                    onClick = { showCompMenu = true },
                                    label = { Text(compName ?: "Computer") },
                                    trailingIcon = { Icon(Icons.Outlined.ArrowDropDown, null, Modifier.size(16.dp)) },
                                    shape = CardShape,
                                )
                                DropdownMenu(showCompMenu, { showCompMenu = false }) {
                                    DropdownMenuItem(text = { Text("All computers") }, onClick = { computerFilter = null; showCompMenu = false })
                                    computers.forEach { c ->
                                        DropdownMenuItem(
                                            text = { Text(c.name) },
                                            onClick = { computerFilter = c.id; showCompMenu = false },
                                        )
                                    }
                                }
                            }
                        }
                    }

                    // Sort + view toggle bar
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        val hasFilters = kindFilter.isNotEmpty() || statusFilter.isNotEmpty() || shelfFilter != null || computerFilter != null || starredOnly
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Text(
                                "${projects.size} document${if (projects.size == 1) "" else "s"}",
                                style = MaterialTheme.typography.bodySmall,
                                color = p.muted,
                            )
                            if (hasFilters) {
                                Text(
                                    "Clear",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = p.accent,
                                    modifier = Modifier.clickable {
                                        kindFilter = ""; statusFilter = ""; shelfFilter = null; computerFilter = null; starredOnly = false
                                    },
                                )
                            }
                        }

                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Box {
                                TextButton(
                                    onClick = { showSortMenu = true },
                                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                ) {
                                    Icon(Icons.Outlined.Sort, null, Modifier.size(16.dp), tint = p.muted)
                                    Spacer(Modifier.width(4.dp))
                                    Text(sortBy.replaceFirstChar { it.uppercase() }, color = p.ink)
                                }
                                DropdownMenu(showSortMenu, { showSortMenu = false }) {
                                    listOf("updated" to "Updated", "title" to "Title", "deadline" to "Deadline", "size" to "Size", "created" to "Created").forEach { (k, label) ->
                                        DropdownMenuItem(
                                            text = { Text(label) },
                                            onClick = { sortBy = k; showSortMenu = false },
                                        )
                                    }
                                }
                            }
                            IconButton(
                                onClick = {
                                    listMode = !listMode
                                    env.store.listMode = listMode
                                },
                                modifier = Modifier.size(36.dp),
                            ) {
                                Icon(
                                    if (listMode) Icons.Outlined.GridView else Icons.Outlined.ViewAgenda,
                                    contentDescription = if (listMode) "Grid view" else "List view",
                                    tint = p.ink,
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                        }
                    }
                }
            }

            if (error.isNotEmpty()) {
                item(key = "error") {
                    Box(Modifier.padding(horizontal = 16.dp)) {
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
            } else if (projects.isEmpty()) {
                item(key = "empty") {
                    Box(Modifier.padding(horizontal = 16.dp)) {
                        EmptyBox(
                            title = "No documents here",
                            detail = "Scan a computer, adjust filters, or create a new document.",
                            actionLabel = "New document",
                            onAction = { env.navigate(Route.NewDocument()) },
                        )
                    }
                }
            } else if (listMode) {
                items(projects, key = { "list-${it.id}" }) { proj ->
                    ProjectListCard(
                        project = proj,
                        modifier = Modifier.padding(horizontal = 16.dp),
                        onClick = { env.openProject(proj.id, "read") },
                    )
                }
            } else {
                val rows = projects.chunked(2)
                items(rows, key = { "grid-${it.first().id}" }) { pair ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        ProjectGridCard(
                            project = pair[0],
                            modifier = Modifier.weight(1f),
                            onClick = { env.openProject(pair[0].id, "read") },
                        )
                        if (pair.size > 1) {
                            ProjectGridCard(
                                project = pair[1],
                                modifier = Modifier.weight(1f),
                                onClick = { env.openProject(pair[1].id, "read") },
                            )
                        } else {
                            Spacer(Modifier.weight(1f))
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ProjectGridCard(project: Project, modifier: Modifier, onClick: () -> Unit) {
    val p = LocalPalette.current
    Column(
        modifier = modifier
            .clip(CardShape)
            .background(p.panel)
            .border(1.dp, p.line, CardShape)
            .clickable(onClick = onClick)
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        DocumentStackCover(
            title = project.title,
            coverUrl = project.coverUrl,
            versionsCount = project.versionsCount,
            modifier = Modifier.fillMaxWidth(),
        )
        Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Row(
                verticalAlignment = Alignment.Top,
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text(
                    text = project.title,
                    style = MaterialTheme.typography.titleSmall.copy(fontFamily = SerifFont),
                    color = p.ink,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (project.starred) {
                    Icon(Icons.Outlined.Star, null, tint = p.accent, modifier = Modifier.size(15.dp))
                }
            }
            val meta = buildList {
                if (project.versionsCount > 1) add("${project.versionsCount} versions")
                project.pages?.let { add("${it}p") }
                if (project.status != "none") add(project.status)
            }.joinToString(" · ")
            if (meta.isNotEmpty()) MutedText(meta, maxLines = 1)
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                PdfBadge(project.pdf)
                if (project.missing > 0) {
                    StatusPill("${project.missing} missing", p.error)
                }
            }
        }
    }
}

@Composable
private fun ProjectListCard(project: Project, modifier: Modifier, onClick: () -> Unit) {
    val p = LocalPalette.current
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(CardShape)
            .background(p.panel)
            .border(1.dp, p.line, CardShape)
            .clickable(onClick = onClick)
            .padding(10.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.Top,
    ) {
        DocumentStackCover(
            title = project.title,
            coverUrl = project.coverUrl,
            versionsCount = project.versionsCount,
            modifier = Modifier.width(62.dp),
        )
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    project.title,
                    style = MaterialTheme.typography.titleSmall.copy(fontFamily = SerifFont),
                    color = p.ink,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (project.starred) {
                    Icon(Icons.Outlined.Star, null, tint = p.accent, modifier = Modifier.size(16.dp))
                }
            }
            MutedText(
                listOfNotNull(
                    project.kind.replaceFirstChar { it.uppercase() },
                    project.venue,
                    if (project.versionsCount > 1) "${project.versionsCount} versions" else null,
                    relativeTime(project.updatedAt).takeIf { it.isNotEmpty() },
                ).joinToString(" · "),
                maxLines = 2,
            )
            Row(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                PdfBadge(project.pdf)
                if (project.status != "none") StatusPill(project.status, p.muted)
                describeDeadline(project.deadline)?.let { dl ->
                    StatusPill(
                        dl.text,
                        when (dl.urgency) {
                            DeadlineUrgency.OVERDUE -> p.error
                            DeadlineUrgency.SOON -> p.warning
                            else -> p.accent
                        },
                    )
                }
            }
        }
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
