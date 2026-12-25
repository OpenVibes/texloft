package com.openvibes.texloft

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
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
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import java.io.File
import kotlin.math.roundToInt
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray

private val DocTabs = listOf(
    "read" to "Read",
    "versions" to "Versions",
    "files" to "Files",
    "figures" to "Figures",
    "references" to "References",
    "check" to "Check",
    "notes" to "Notes",
)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun DocumentScreen(
    projectId: Int,
    initialTab: String = "read",
    initialVersionId: Int? = null,
    initialPage: Int? = null,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var detail by remember { mutableStateOf<ProjectDetail?>(null) }
    var allShelves by remember { mutableStateOf<List<Shelf>>(emptyList()) }
    var activeVersionId by rememberSaveable(projectId) { mutableStateOf(initialVersionId) }
    var tab by rememberSaveable(projectId, initialTab) { mutableStateOf(initialTab.lowercase().ifBlank { "read" }) }
    var loading by remember { mutableStateOf(true) }
    var offlineNotice by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    var showMoreMenu by remember { mutableStateOf(false) }
    var showEditDetails by remember { mutableStateOf(false) }
    var showShareDialog by remember { mutableStateOf(false) }
    var shareLinkUrl by remember { mutableStateOf<String?>(null) }
    var showProblemsSheet by remember { mutableStateOf(false) }
    var latestBuildWithProblems by remember { mutableStateOf<BuildInfo?>(null) }

    suspend fun load() {
        loading = detail == null
        error = ""
        try {
            val res = env.api.get("projects/$projectId")
            val parsed = ProjectDetail.from(res)
            env.store.offline.putJson("project:$projectId", res, pinned = parsed.project.starred)
            detail = parsed
            offlineNotice = false
            if (activeVersionId == null || parsed.versions.none { it.id == activeVersionId }) {
                activeVersionId = parsed.project.mainVersionId ?: parsed.versions.firstOrNull()?.id
            }
            runCatching {
                allShelves = env.api.get("shelves").rows("shelves").map(Shelf::from)
            }
            // Prefetch last build problems if failed
            val vid = activeVersionId
            val activeV = parsed.versions.find { it.id == vid }
            activeV?.lastBuild?.id?.let { bid ->
                runCatching {
                    latestBuildWithProblems = BuildInfo.from(env.api.get("builds/$bid").obj("build"))
                }
            }
            // Quietly cache main version's files list + root text when starred or opened
            if (activeV != null) {
                runCatching {
                    val filesJson = env.api.get("versions/${activeV.id}/files")
                    env.store.offline.putJson("files:${activeV.id}", filesJson, pinned = parsed.project.starred)
                    val rootJson = env.api.get("versions/${activeV.id}/file", mapOf("path" to activeV.root))
                    env.store.offline.putSource(activeV.id, activeV.root, rootJson, pinned = parsed.project.starred)
                }
            }
        } catch (_: Exception) {
            val cached = env.store.offline.getJson("project:$projectId")
            if (cached != null) {
                val parsed = ProjectDetail.from(cached)
                detail = parsed
                if (activeVersionId == null || parsed.versions.none { it.id == activeVersionId }) {
                    activeVersionId = parsed.project.mainVersionId ?: parsed.versions.firstOrNull()?.id
                }
                offlineNotice = true
            } else {
                error = "Couldn't load document (not saved offline)."
            }
        } finally {
            loading = false
        }
    }

    LaunchedEffect(projectId, env.refreshTick) { load() }

    val d = detail
    val project = d?.project
    val versions = d?.versions.orEmpty()
    val activeVersion = versions.find { it.id == activeVersionId } ?: versions.firstOrNull()

    val liveBuild = activeVersion?.let { env.activeBuilds[it.id] }
    LaunchedEffect(liveBuild?.status) {
        val b = liveBuild ?: return@LaunchedEffect
        if (!b.isActive) {
            runCatching {
                latestBuildWithProblems = BuildInfo.from(env.api.get("builds/${b.id}").obj("build"))
            }
            load()
        }
    }

    fun shareFileBytes(fileName: String, mime: String, bytes: ByteArray) {
        val outDir = File(context.cacheDir, "shared").apply { mkdirs() }
        val file = File(outDir, fileName)
        file.writeBytes(bytes)
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        context.startActivity(Intent.createChooser(intent, "Share $fileName"))
    }

    val header = remember { SlidingHeader() }
    var details by remember { mutableStateOf(false) }
    var darkPages by remember { mutableStateOf(env.store.darkPages) }
    var showVersionMenu by remember { mutableStateOf(false) }
    val reading = tab == "read"
    LaunchedEffect(tab) { header.slide(true) }
    LaunchedEffect(header.gone) { if (header.gone) details = false }

    // "Built in 4.0 s" stays for a moment, then makes room again.
    var justBuilt by remember { mutableStateOf(false) }
    LaunchedEffect(liveBuild?.id, liveBuild?.status) {
        justBuilt = liveBuild?.status == "ok" && liveBuild.seconds != null
        if (justBuilt) {
            delay(5000)
            justBuilt = false
        }
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(p.ground)
            .clipToBounds()
            .then(if (reading) Modifier.nestedScroll(header) else Modifier),
    ) {
        val headerHeight = with(LocalDensity.current) { header.height.toDp() }

        // The open tab. A PDF runs on under the header; the other tabs start below it.
        Box(Modifier.fillMaxSize().padding(top = if (reading) 0.dp else headerHeight)) {
            when {
                loading && project == null -> {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(color = p.accent)
                    }
                }
                error.isNotEmpty() && project == null -> {
                    Box(Modifier.padding(16.dp)) { ErrorBanner(error, onRetry = { scope.launch { load() } }) }
                }
                project != null && activeVersion != null -> {
                    when (tab) {
                        "read" -> PdfReaderPane(
                            project = project,
                            versions = versions,
                            activeVersion = activeVersion,
                            initialPage = initialPage,
                            header = header,
                            darkPages = darkPages,
                            onJumpToSource = { path, line ->
                                env.openEditor(project.id, activeVersion.id, path, line)
                            },
                        )
                        "versions" -> VersionsTab(
                            project = project,
                            versions = versions,
                            activeVersion = activeVersion,
                            onSelectVersion = { activeVersionId = it.id },
                            onReload = { scope.launch { load() } },
                        )
                        "files" -> FilesTab(
                            project = project,
                            version = activeVersion,
                        )
                        "figures" -> FiguresTab(
                            project = project,
                            version = activeVersion,
                        )
                        "references" -> ReferencesTab(
                            project = project,
                            version = activeVersion,
                        )
                        "check" -> CheckTab(
                            project = project,
                            version = activeVersion,
                        )
                        "notes" -> NotesTab(
                            project = project,
                            version = activeVersion,
                            onUpdated = { scope.launch { load() } },
                        )
                    }
                }
            }
        }

        // One slim bar: the title, what needs attention, build and the rest in a menu. A tap on the title shows more.
        Column(
            Modifier
                .fillMaxWidth()
                .onSizeChanged { header.height = it.height }
                .offset { IntOffset(0, header.offset.roundToInt()) }
                .background(p.ground),
        ) {
            val build = if (activeVersion == null) null else liveBuild ?: latestBuildWithProblems ?: activeVersion.lastBuild
            val failed = build?.status == "failed" || build?.status == "timeout"
            val deadline = describeDeadline(project?.deadline)
            val news = when {
                project == null || activeVersion == null -> emptyList()
                build?.status == "queued" -> listOf("Waiting to build" to p.accent)
                build?.status == "running" -> listOf("Building" to p.accent, buildStep(env.buildLogs[build.id]) to p.muted)
                else -> listOfNotNull(
                    ("Offline" to p.muted).takeIf { offlineNotice || env.offlineMode },
                    when {
                        build?.status == "timeout" -> "Build timed out" to p.error
                        failed -> "Build failed, ${count(build!!.errors, "error")}" to p.error
                        justBuilt -> "Built in ${String.format("%.1f s", liveBuild?.seconds ?: 0.0)}" to p.success
                        activeVersion.pdf == "stale" -> "PDF is out of date" to p.warning
                        activeVersion.pdf != "fresh" -> "No PDF yet" to p.muted
                        else -> null
                    },
                    (activeVersion.label to p.muted).takeIf { activeVersion.id != project.mainVersionId },
                    deadline?.takeIf { it.urgency != DeadlineUrgency.UPCOMING }?.let {
                        it.text to if (it.urgency == DeadlineUrgency.OVERDUE) p.error else p.warning
                    },
                ).ifEmpty { listOfNotNull(project.venue?.let { it to p.muted }) }.take(2)
            }

            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = env.goBack, modifier = Modifier.size(44.dp)) {
                    Icon(Icons.Outlined.ArrowBack, "Back", tint = p.ink, modifier = Modifier.size(20.dp))
                }
                Column(
                    Modifier
                        .weight(1f)
                        .clip(CardShape)
                        .clickable(enabled = project != null, onClickLabel = if (failed) "See problems" else "Show details") {
                            if (failed && latestBuildWithProblems != null) showProblemsSheet = true else details = !details
                        }
                        .padding(horizontal = 2.dp, vertical = 4.dp),
                ) {
                    Text(
                        text = project?.title ?: "Loading…",
                        style = MaterialTheme.typography.titleLarge.copy(fontSize = 16.sp, lineHeight = 21.sp),
                        color = p.ink,
                        maxLines = if (details) 5 else 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (news.isNotEmpty() && !(details && build?.isActive != true)) Text(
                        buildAnnotatedString {
                            news.forEachIndexed { i, (words, color) ->
                                if (i > 0) withStyle(SpanStyle(color = p.muted)) { append("  ·  ") }
                                withStyle(SpanStyle(color = color)) { append(words) }
                            }
                        },
                        style = MaterialTheme.typography.labelSmall,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (project != null && activeVersion != null) {
                    if (project.canEdit) {
                        if (build?.isActive == true) IconButton(onClick = { env.cancelBuild(build.id) }, modifier = Modifier.size(44.dp)) {
                            CircularProgressIndicator(Modifier.size(26.dp), strokeWidth = 2.dp, color = p.accent)
                            Icon(Icons.Outlined.Close, "Cancel the build", tint = p.ink, modifier = Modifier.size(14.dp))
                        } else IconButton(
                            onClick = { env.startBuild(activeVersion.id, project.id, project.title, null, false) },
                            modifier = Modifier.size(44.dp),
                        ) { Icon(Icons.Outlined.PlayArrow, "Build", tint = p.accent, modifier = Modifier.size(26.dp)) }
                    }
                }
                if (project != null) Box {
                    IconButton(onClick = { showMoreMenu = true }, modifier = Modifier.size(44.dp)) {
                        Icon(Icons.Outlined.MoreVert, "More actions", tint = p.ink, modifier = Modifier.size(20.dp))
                    }
                    DropdownMenu(showMoreMenu, { showMoreMenu = false }) {
                        if (reading) DropdownMenuItem(
                            text = { Text(if (darkPages) "White pages" else "Dark pages") },
                            leadingIcon = { Icon(if (darkPages) Icons.Outlined.LightMode else Icons.Outlined.DarkMode, null) },
                            onClick = {
                                showMoreMenu = false
                                darkPages = !darkPages
                                env.store.darkPages = darkPages
                            },
                        )
                        if (reading && versions.size > 1) DropdownMenuItem(
                            text = { Text("Read another version") },
                            leadingIcon = { Icon(Icons.Outlined.SwapVert, null) },
                            onClick = { showMoreMenu = false; showVersionMenu = true },
                        )
                        if (project.isOwner) DropdownMenuItem(
                            text = { Text(if (project.starred) "Remove star" else "Star") },
                            leadingIcon = { Icon(if (project.starred) Icons.Outlined.Star else Icons.Outlined.StarOutline, null) },
                            onClick = {
                                showMoreMenu = false
                                scope.launch {
                                    try {
                                        env.api.patch("projects/${project.id}", json("starred" to !project.starred))
                                        env.triggerRefresh()
                                        load()
                                    } catch (e: Exception) {
                                        env.showSnack(e.localizedMessage ?: "Couldn't update star")
                                    }
                                }
                            },
                        )
                        if (project.canEdit) DropdownMenuItem(
                            text = { Text("Edit details") },
                            leadingIcon = { Icon(Icons.Outlined.Edit, null) },
                            onClick = { showMoreMenu = false; showEditDetails = true },
                        )
                        if (activeVersion != null) {
                            DropdownMenuItem(
                                text = { Text("Share PDF") },
                                leadingIcon = { Icon(Icons.Outlined.Share, null) },
                                onClick = {
                                    showMoreMenu = false
                                    scope.launch {
                                        try {
                                            val cached = env.store.offline.getPdf(activeVersion.id, activeVersion.pdfSha)
                                            val bytes = cached?.readBytes() ?: env.api.getBytes("versions/${activeVersion.id}/pdf")
                                            val safeName = project.title.replace(Regex("[^A-Za-z0-9._-]"), "_").take(40) + ".pdf"
                                            shareFileBytes(safeName, "application/pdf", bytes)
                                        } catch (e: Exception) {
                                            env.showSnack(e.localizedMessage ?: "No PDF available to share")
                                        }
                                    }
                                },
                            )
                            if (project.isOwner) DropdownMenuItem(
                                text = { Text("Share PDF link") },
                                leadingIcon = { Icon(Icons.Outlined.Link, null) },
                                onClick = {
                                    showMoreMenu = false
                                    shareLinkUrl = null
                                    showShareDialog = true
                                },
                            )
                            DropdownMenuItem(
                                text = { Text("Export sources (.zip)") },
                                leadingIcon = { Icon(Icons.Outlined.Archive, null) },
                                onClick = {
                                    showMoreMenu = false
                                    scope.launch {
                                        try {
                                            val bytes = env.api.getBytes("versions/${activeVersion.id}/export", mapOf("what" to "sources"))
                                            val safeName = project.title.replace(Regex("[^A-Za-z0-9._-]"), "_").take(40) + "-sources.zip"
                                            shareFileBytes(safeName, "application/zip", bytes)
                                        } catch (e: Exception) {
                                            env.showSnack(e.localizedMessage ?: "Export failed")
                                        }
                                    }
                                },
                            )
                            if (project.canEdit) DropdownMenuItem(
                                text = { Text("Clean rebuild") },
                                leadingIcon = { Icon(Icons.Outlined.Refresh, null) },
                                onClick = {
                                    showMoreMenu = false
                                    env.startBuild(activeVersion.id, project.id, project.title, null, true)
                                },
                            )
                        }
                    }
                    DropdownMenu(showVersionMenu, { showVersionMenu = false }) {
                        versions.forEach { v ->
                            DropdownMenuItem(
                                text = { Text(if (v.pdf in listOf("fresh", "stale")) v.label else "${v.label} (no PDF)", color = if (v.id == activeVersion?.id) p.accent else p.ink) },
                                onClick = {
                                    showVersionMenu = false
                                    // The other version opens at the page you are on.
                                    activeVersion?.let { env.store.setLastReadPage(v.id, env.store.lastReadPage(it.id)) }
                                    activeVersionId = v.id
                                },
                            )
                        }
                    }
                }
            }

            AnimatedVisibility(details && project != null && activeVersion != null) {
                if (project != null && activeVersion != null) FlowRow(
                    Modifier.fillMaxWidth().padding(start = 46.dp, end = 12.dp, bottom = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    PdfBadge(activeVersion.pdf)
                    if (build != null && build.warnings > 0) StatusPill(
                        count(build.warnings, "warning"), p.warning,
                        Modifier.clickable { showProblemsSheet = true },
                    )
                    if (project.status != "none") StatusPill(project.status.replaceFirstChar { it.uppercase() }, p.accent)
                    deadline?.let {
                        StatusPill(
                            it.text,
                            when (it.urgency) {
                                DeadlineUrgency.OVERDUE -> p.error
                                DeadlineUrgency.SOON -> p.warning
                                else -> p.muted
                            },
                        )
                    }
                    project.venue?.let { StatusPill(it, p.muted) }
                    if (versions.size > 1) StatusPill(activeVersion.label, p.muted)
                }
            }

            SlimTabs(DocTabs, tab) { tab = it }
            HorizontalDivider(color = p.line)
        }
    }

    // Edit details sheet
    if (showEditDetails && project != null) {
        EditProjectDialog(
            project = project,
            shelves = allShelves,
            onDismiss = { showEditDetails = false },
            onSaved = {
                showEditDetails = false
                env.triggerRefresh()
                scope.launch { load() }
            },
        )
    }

    // Share PDF link dialog
    if (showShareDialog && activeVersion != null) {
        var days by remember { mutableIntStateOf(30) }
        var busy by remember { mutableStateOf(false) }
        AlertDialog(
            onDismissRequest = { showShareDialog = false },
            title = { Text("Share PDF link") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    if (shareLinkUrl == null) {
                        MutedText("Create an expiring link anyone with the URL can open to read this PDF.")
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            listOf(7, 30, 90).forEach { dDays ->
                                FilterChip(selected = days == dDays, onClick = { days = dDays }, label = { Text("${dDays}d") }, shape = CardShape)
                            }
                        }
                    } else {
                        Text(
                            shareLinkUrl!!,
                            style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                            color = p.ink,
                        )
                    }
                }
            },
            confirmButton = {
                if (shareLinkUrl == null) {
                    TextButton(
                        enabled = !busy,
                        onClick = {
                            busy = true
                            scope.launch {
                                try {
                                    val res = env.api.post("versions/${activeVersion.id}/share", json("days" to days))
                                    shareLinkUrl = env.api.base + res.str("url_path")
                                } catch (e: Exception) {
                                    env.showSnack(e.localizedMessage ?: "Couldn't create link")
                                } finally {
                                    busy = false
                                }
                            }
                        },
                    ) { Text(if (busy) "Creating…" else "Create link", color = p.accent) }
                } else {
                    TextButton(onClick = {
                        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                        cm.setPrimaryClip(ClipData.newPlainText("Texloft PDF link", shareLinkUrl))
                        env.showSnack("Link copied")
                        showShareDialog = false
                    }) { Text("Copy link", color = p.accent) }
                }
            },
            dismissButton = { TextButton(onClick = { showShareDialog = false }) { Text("Close") } },
        )
    }

    // Build problems modal bottom sheet
    if (showProblemsSheet && latestBuildWithProblems != null && project != null && activeVersion != null) {
        val build = latestBuildWithProblems!!
        ModalBottomSheet(
            onDismissRequest = { showProblemsSheet = false },
            containerColor = p.panel,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                SerifHeading("Build problems (${build.problems.size})")
                if (build.problems.isEmpty()) {
                    MutedText("No parsed errors or warnings.")
                }
                build.problems.forEach { prob ->
                    val col = when (prob.level) {
                        "error" -> p.error
                        "warning" -> p.warning
                        else -> p.muted
                    }
                    Panel(
                        alt = true,
                        onClick = {
                            showProblemsSheet = false
                            env.openEditor(project.id, activeVersion.id, prob.path ?: activeVersion.root, prob.line)
                        },
                    ) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text((prob.path ?: activeVersion.root) + prob.line?.let { ":$it" }.orEmpty(), style = MaterialTheme.typography.labelSmall.copy(fontFamily = MonoFont), color = col)
                            StatusPill(prob.level, col)
                        }
                        Text(prob.message, style = MaterialTheme.typography.bodySmall, color = p.ink)
                        prob.hint?.let { MutedText(it) }
                    }
                }
                Spacer(Modifier.height(16.dp))
            }
        }
    }
}

// ------------------------------------------------------------------ Edit Project Details Dialog

@Composable
private fun EditProjectDialog(
    project: Project,
    shelves: List<Shelf>,
    onDismiss: () -> Unit,
    onSaved: () -> Unit,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var title by remember { mutableStateOf(project.title) }
    var status by remember { mutableStateOf(project.status) }
    var deadline by remember { mutableStateOf(project.deadline.orEmpty()) }
    var venue by remember { mutableStateOf(project.venue.orEmpty()) }
    var pageLimit by remember { mutableStateOf(project.pageLimit?.toString().orEmpty()) }
    var blind by remember { mutableStateOf(project.blind) }
    var tagsText by remember { mutableStateOf(project.tags.joinToString(", ")) }
    var selectedShelves by remember { mutableStateOf(project.shelfIds.toSet()) }
    var busy by remember { mutableStateOf(false) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Edit details") },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                OutlinedTextField(value = title, onValueChange = { title = it }, label = { Text("Title") }, modifier = Modifier.fillMaxWidth())
                SectionLabel("Status")
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    listOf("none", "drafting", "review", "submitted", "accepted", "published", "archived").forEach { st ->
                        FilterChip(selected = status == st, onClick = { status = st }, label = { Text(st) }, shape = CardShape)
                    }
                }
                OutlinedTextField(
                    value = deadline,
                    onValueChange = { deadline = it },
                    label = { Text("Deadline (YYYY-MM-DD)") },
                    placeholder = { Text("2026-12-30") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = venue,
                    onValueChange = { venue = it },
                    label = { Text("Venue") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = pageLimit,
                    onValueChange = { pageLimit = it.filter(Char::isDigit) },
                    label = { Text("Page limit") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Double-blind check", style = MaterialTheme.typography.bodyMedium, color = p.ink)
                    Switch(checked = blind, onCheckedChange = { blind = it })
                }
                OutlinedTextField(
                    value = tagsText,
                    onValueChange = { tagsText = it },
                    label = { Text("Tags (comma-separated)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                if (shelves.isNotEmpty()) {
                    SectionLabel("Shelves")
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        shelves.forEach { sh ->
                            val picked = sh.id in selectedShelves
                            FilterChip(
                                selected = picked,
                                onClick = {
                                    selectedShelves = if (picked) selectedShelves - sh.id else selectedShelves + sh.id
                                },
                                label = { Text(sh.name) },
                                shape = CardShape,
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy && title.isNotBlank(),
                onClick = {
                    busy = true
                    scope.launch {
                        try {
                            val tags = tagsText.split(",").map { it.trim() }.filter { it.isNotEmpty() }
                            val body = org.json.JSONObject().apply {
                                put("title", title.trim())
                                put("status", status)
                                put("deadline", deadline.trim().ifBlank { org.json.JSONObject.NULL })
                                put("venue", venue.trim().ifBlank { org.json.JSONObject.NULL })
                                put("page_limit", pageLimit.toIntOrNull() ?: org.json.JSONObject.NULL)
                                put("blind", blind)
                                put("tags", JSONArray(tags))
                                put("shelf_ids", JSONArray(selectedShelves.toList()))
                            }
                            env.api.patch("projects/${project.id}", body)
                            env.showSnack("Details saved")
                            onSaved()
                        } catch (e: Exception) {
                            env.showSnack(e.localizedMessage ?: "Couldn't save details")
                        } finally {
                            busy = false
                        }
                    }
                },
            ) { Text(if (busy) "Saving…" else "Save", color = p.accent) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

// ------------------------------------------------------------------ Versions Tab

@Composable
private fun VersionsTab(
    project: Project,
    versions: List<Version>,
    activeVersion: Version,
    onSelectVersion: (Version) -> Unit,
    onReload: () -> Unit,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var moments by remember { mutableStateOf<List<Moment>>(emptyList()) }
    var renameTarget by remember { mutableStateOf<Version?>(null) }
    var renameText by remember { mutableStateOf("") }
    var compareSelected by remember { mutableStateOf<List<String>>(emptyList()) }
    var error by remember { mutableStateOf("") }

    LaunchedEffect(project.id, env.refreshTick) {
        runCatching {
            moments = env.api.get("projects/${project.id}/timeline", mapOf("limit" to "60"))
                .rows("moments").map(Moment::from)
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error) }

        // Compare two bar
        item(key = "cmp-bar") {
            Panel(alt = true, padding = 11.dp) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        if (compareSelected.isEmpty()) "Select two points to compare, or compare latest drafts"
                        else "${compareSelected.size} selected for compare",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.muted,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedButton(
                        onClick = {
                            if (compareSelected.size >= 2) {
                                env.openCompare(project.id, compareSelected[0], compareSelected[1])
                            } else {
                                env.openCompare(project.id, null, null)
                            }
                        },
                        enabled = moments.size >= 2 || versions.size >= 2,
                        border = BorderStroke(1.dp, p.line),
                        shape = CardShape,
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                    ) { Text("Compare", color = p.accent) }
                }
            }
        }

        item(key = "vh") { SectionLabel("Versions on disk (${versions.size})") }
        items(versions, key = { "ver-${it.id}" }) { v ->
            val isMain = v.id == project.mainVersionId
            val isActive = v.id == activeVersion.id
            val mKey = "v${v.id}"
            val pickedForCompare = mKey in compareSelected
            Panel(
                alt = isActive,
                onClick = { onSelectVersion(v) },
                modifier = if (pickedForCompare) Modifier.border(1.dp, p.accent, CardShape) else Modifier,
            ) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(v.label, style = MaterialTheme.typography.titleMedium, color = p.ink)
                        MutedText("${v.computer} · ${v.path}", maxLines = 1)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (isMain) StatusPill(if (project.mainPinned) "Main (pinned)" else "Main", p.accent)
                        PdfBadge(v.pdf)
                    }
                }
                v.changeNote?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = p.ink)
                }
                MutedText(
                    listOfNotNull(
                        relativeTime(v.modifiedAt),
                        "${v.words} words",
                        v.pages?.let { "${it}p" },
                        if (v.copies.isNotEmpty()) "also at ${v.copies.size} copy" else null,
                    ).joinToString(" · "),
                )
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    FilterChip(
                        selected = pickedForCompare,
                        onClick = {
                            compareSelected = if (pickedForCompare) compareSelected - mKey
                            else (compareSelected + mKey).takeLast(2)
                        },
                        label = { Text(if (pickedForCompare) "Selected" else "Pick to compare") },
                        shape = CardShape,
                    )
                    if (project.isOwner && (!isMain || !project.mainPinned)) {
                        TextButton(onClick = {
                            scope.launch {
                                try {
                                    env.api.post("projects/${project.id}/main", json("version_id" to v.id))
                                    env.showSnack("Pinned ${v.label} as main")
                                    onReload()
                                } catch (e: Exception) {
                                    error = e.localizedMessage ?: "Couldn't pin main"
                                }
                            }
                        }) { Text("Pin main", color = p.accent) }
                    }
                    if (project.isOwner) TextButton(onClick = {
                        renameTarget = v
                        renameText = v.label
                    }) { Text("Rename", color = p.ink) }
                    if (project.isOwner && versions.size > 1) {
                        TextButton(onClick = {
                            scope.launch {
                                try {
                                    val res = env.api.post("projects/${project.id}/split", json("version_ids" to JSONArray(listOf(v.id))))
                                    val splitProj = Project.from(res.obj("project"))
                                    env.showSnack("Split into ${splitProj.title}")
                                    env.triggerRefresh()
                                    onReload()
                                } catch (e: Exception) {
                                    error = e.localizedMessage ?: "Couldn't split version"
                                }
                            }
                        }) { Text("Split off", color = p.muted) }
                    }
                }
            }
        }

        // Saved states & git commits timeline
        val historyMoments = moments.filter { it.type != "version" }
        if (historyMoments.isNotEmpty()) {
            item(key = "mh") { SectionLabel("Saved states & commits (${historyMoments.size})") }
            items(historyMoments, key = { "m-${it.key}" }) { m ->
                val picked = m.key in compareSelected
                Panel(padding = 11.dp) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(m.title, style = MaterialTheme.typography.titleSmall, color = p.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            MutedText(listOfNotNull(if (m.type == "commit") "commit" else null, m.by.takeIf { it != "press" }, relativeTime(m.at), m.detail).joinToString(" · "))
                            m.detail?.let { MutedText(it, maxLines = 2) }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                            TextButton(onClick = {
                                compareSelected = if (picked) compareSelected - m.key else (compareSelected + m.key).takeLast(2)
                            }) { Text(if (picked) "Picked" else "Diff", color = p.accent) }
                            if (m.restorable && project.canEdit) {
                                TextButton(onClick = {
                                    scope.launch {
                                        try {
                                            env.api.post("projects/${project.id}/restore", json("key" to m.key))
                                            env.showSnack("Restored ${m.title}")
                                            onReload()
                                        } catch (e: Exception) {
                                            error = e.localizedMessage ?: "Restore failed"
                                        }
                                    }
                                }) { Text("Restore", color = p.warning) }
                            }
                        }
                    }
                }
            }
        }
    }

    renameTarget?.let { v ->
        AlertDialog(
            onDismissRequest = { renameTarget = null },
            title = { Text("Rename version") },
            text = {
                OutlinedTextField(
                    value = renameText,
                    onValueChange = { renameText = it },
                    label = { Text("Label") },
                    singleLine = true,
                )
            },
            confirmButton = {
                TextButton(
                    enabled = renameText.isNotBlank(),
                    onClick = {
                        val vid = v.id
                        val lbl = renameText.trim()
                        renameTarget = null
                        scope.launch {
                            try {
                                env.api.patch("versions/$vid", json("label" to lbl))
                                env.showSnack("Renamed to $lbl")
                                onReload()
                            } catch (e: Exception) {
                                error = e.localizedMessage ?: "Rename failed"
                            }
                        }
                    },
                ) { Text("Save", color = p.accent) }
            },
            dismissButton = { TextButton(onClick = { renameTarget = null }) { Text("Cancel") } },
        )
    }
}

// ------------------------------------------------------------------ Files Tab

@Composable
private fun FilesTab(project: Project, version: Version) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var resp by remember { mutableStateOf<FilesResponse?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var showNewFile by remember { mutableStateOf(false) }
    var viewerPath by rememberSaveable(version.id) { mutableStateOf<String?>(null) }
    var newFilePath by remember { mutableStateOf("") }

    suspend fun load() {
        loading = resp == null
        error = ""
        try {
            val res = env.api.get("versions/${version.id}/files")
            env.store.offline.putJson("files:${version.id}", res, pinned = project.starred)
            resp = FilesResponse.from(res)
        } catch (_: Exception) {
            val cached = env.store.offline.getJson("files:${version.id}")
            if (cached != null) resp = FilesResponse.from(cached)
            else error = "Couldn't load files"
        } finally {
            loading = false
        }
    }

    LaunchedEffect(version.id, env.refreshTick) { load() }

    val grouped = remember(resp) {
        resp?.files.orEmpty().groupBy { f ->
            val slash = f.path.lastIndexOf('/')
            if (slash < 0) "." else f.path.substring(0, slash)
        }.toSortedMap()
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item(key = "bar") {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                val r = resp
                MutedText(
                    if (r != null) "${r.files.size} files · ${formatBytes(r.bytes)}" else "Loading files…",
                )
                if (project.canEdit) OutlinedButton(
                    onClick = { showNewFile = true },
                    border = BorderStroke(1.dp, p.line),
                    shape = CardShape,
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                ) {
                    Icon(Icons.Outlined.Add, null, Modifier.size(16.dp), tint = p.accent)
                    Spacer(Modifier.width(4.dp))
                    Text("New file", color = p.accent)
                }
            }
        }
        if (loading) item(key = "l") { LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line) }
        if (error.isNotEmpty()) item(key = "e") { ErrorBanner(error, onRetry = { scope.launch { load() } }) }

        grouped.forEach { (folder, files) ->
            item(key = "fld-$folder") {
                SectionLabel(if (folder == ".") "Root folder" else folder)
            }
            items(files, key = { "f-${it.path}" }) { f ->
                val hasDraft = env.store.offline.drafts.get(version.id, f.path) != null
                Panel(
                    padding = 11.dp,
                    onClick = when {
                        f.state == "missing" -> null
                        f.readable -> ({ env.openEditor(project.id, version.id, f.path, null) })
                        f.viewable -> ({ viewerPath = f.path })
                        else -> null
                    },
                ) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(
                                f.path.substringAfterLast('/'),
                                style = MaterialTheme.typography.titleSmall.copy(fontFamily = MonoFont),
                                color = if (f.state == "missing") p.error else p.ink,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            MutedText(
                                listOfNotNull(
                                    f.kind,
                                    f.size?.let(::formatBytes),
                                    if (hasDraft) "offline draft" else null,
                                    if (f.stored) "saved" else null,
                                ).joinToString(" · "),
                            )
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            if (f.state != "used") {
                                StatusPill(
                                    f.state,
                                    when (f.state) {
                                        "missing" -> p.error
                                        "unresolved" -> p.warning
                                        else -> p.muted
                                    },
                                )
                            }
                            if (f.state == "missing" && f.found.isNotEmpty()) {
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
                                            env.showSnack(e.localizedMessage ?: "Couldn't adopt file")
                                        }
                                    }
                                }) { Text("Adopt", color = p.accent) }
                            } else if (f.editable) {
                                Icon(Icons.Outlined.Edit, "Edit", tint = p.accent, modifier = Modifier.size(17.dp))
                            }
                        }
                    }
                }
            }
        }
    }

    resp?.files.orEmpty().find { it.path == viewerPath }?.let { f ->
        FigureViewer(version.id, f, onJumpSource = null, onDismiss = { viewerPath = null })
    }

    if (showNewFile) {
        AlertDialog(
            onDismissRequest = { showNewFile = false },
            title = { Text("New source file") },
            text = {
                OutlinedTextField(
                    value = newFilePath,
                    onValueChange = { newFilePath = it },
                    label = { Text("Relative path") },
                    placeholder = { Text("sections/appendix.tex") },
                    singleLine = true,
                )
            },
            confirmButton = {
                TextButton(
                    enabled = newFilePath.isNotBlank(),
                    onClick = {
                        val target = newFilePath.trim()
                        showNewFile = false
                        newFilePath = ""
                        scope.launch {
                            try {
                                env.api.put(
                                    "versions/${version.id}/file",
                                    json("path" to target, "text" to "", "create" to true),
                                )
                                load()
                                env.openEditor(project.id, version.id, target, 1)
                            } catch (e: Exception) {
                                env.showSnack(e.localizedMessage ?: "Couldn't create file")
                            }
                        }
                    },
                ) { Text("Create", color = p.accent) }
            },
            dismissButton = { TextButton(onClick = { showNewFile = false }) { Text("Cancel") } },
        )
    }
}
