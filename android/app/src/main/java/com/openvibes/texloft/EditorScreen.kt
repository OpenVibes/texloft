package com.openvibes.texloft

import android.os.SystemClock
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.OffsetMapping
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.input.TransformedText
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.launch

private val LatexKeys = listOf("\\", "{", "}", "$", "&", "_", "^", "%", "~", "[]", "\$ \$")

private const val NOT_CACHED = "File isn't cached offline yet."

private val CodeLineHeight = 20.sp
private val GutterWidth = 46.dp

/** Where the changed part of [after] ends, so undo and redo put the cursor where the text changed. */
internal fun changeEnd(before: String, after: String): Int {
    val shared = before.commonPrefixWith(after).length
    val max = minOf(before.length, after.length) - shared
    var tail = 0
    while (tail < max && before[before.length - 1 - tail] == after[after.length - 1 - tail]) tail++
    return after.length - tail
}

/** Files open in an editor: the draft sync leaves them to it. */
object OpenEditors {
    val keys: MutableSet<String> = java.util.Collections.synchronizedSet(mutableSetOf())
    fun key(versionId: Int, path: String) = "$versionId::$path"
}

@Composable
fun EditorScreen(
    projectId: Int,
    versionId: Int,
    path: String,
    targetLine: Int? = null,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var value by remember { mutableStateOf(TextFieldValue("")) }
    var savedText by remember { mutableStateOf("") }
    var baseSha by remember { mutableStateOf<String?>(null) }
    var readOnly by remember { mutableStateOf(false) }
    var isOfflineDraft by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    var saving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var failed by remember { mutableStateOf(false) }      // there is no text to show, so none to save either

    // Undo / Redo stacks
    val undoStack = remember { mutableStateListOf<String>() }
    val redoStack = remember { mutableStateListOf<String>() }

    // Find bar
    var showFind by remember { mutableStateOf(false) }
    var findQuery by remember { mutableStateOf("") }
    var findMatchIdx by remember { mutableIntStateOf(0) }

    // Conflict state
    var conflictServerSha by remember { mutableStateOf<String?>(null) }
    var conflictServerText by remember { mutableStateOf<String?>(null) }

    // Problems & AI state
    var lastBuild by remember { mutableStateOf<BuildInfo?>(null) }
    var showProblems by remember { mutableStateOf(false) }
    var explainResult by remember { mutableStateOf<AiExplainResult?>(null) }
    var explainBusy by remember { mutableStateOf(false) }
    var showRewriteDialog by remember { mutableStateOf(false) }
    var rewriteInstruction by remember { mutableStateOf("Tighten phrasing while keeping all LaTeX commands intact") }
    var rewriteBefore by remember { mutableStateOf("") }
    var rewriteRange by remember { mutableStateOf(TextRange.Zero) }
    var rewriteResult by remember { mutableStateOf<String?>(null) }
    var rewriteBusy by remember { mutableStateOf(false) }

    val editorScroll = rememberScrollState()
    val lineHeightPx = with(LocalDensity.current) { CodeLineHeight.toPx() }
    var codeLayout by remember { mutableStateOf<TextLayoutResult?>(null) }
    val numberMeasurer = rememberTextMeasurer(cacheSize = 256)
    var typing by remember { mutableStateOf(false) }

    // Keep the cursor's row on screen while typing: the keyboard takes half the window.
    LaunchedEffect(typing, value.selection, codeLayout, editorScroll.viewportSize) {
        val layout = codeLayout ?: return@LaunchedEffect
        if (!typing || editorScroll.viewportSize == 0) return@LaunchedEffect
        val row = layout.getLineForOffset(value.selection.end.coerceIn(0, layout.layoutInput.text.length))
        val top = layout.getLineTop(row) - lineHeightPx
        val bottom = layout.getLineBottom(row) + 2 * lineHeightPx
        when {
            top < editorScroll.value -> editorScroll.animateScrollTo(top.toInt().coerceAtLeast(0))
            bottom > editorScroll.value + editorScroll.viewportSize ->
                editorScroll.animateScrollTo((bottom - editorScroll.viewportSize).toInt())
        }
    }
    var lastUndoPush by remember { mutableLongStateOf(0L) }
    val dirty = value.text != savedText

    fun moveCursorToLine(lineNum: Int, text: String = value.text) {
        val lines = text.split("\n")
        val target = (lineNum - 1).coerceIn(0, (lines.size - 1).coerceAtLeast(0))
        var offset = 0
        for (i in 0 until target) offset += lines[i].length + 1
        value = value.copy(selection = TextRange(offset.coerceIn(0, text.length)))
        scope.launch {
            // Leave a few lines above it, so it isn't glued to the top edge.
            val laidOut = codeLayout?.takeIf { it.layoutInput.text.length == text.length }
            val y = laidOut?.let { it.getLineTop(it.getLineForOffset(offset.coerceIn(0, text.length))) }
                ?: (target * lineHeightPx)
            editorScroll.animateScrollTo((y - 4 * lineHeightPx).toInt().coerceAtLeast(0))
        }
    }

    fun updateText(next: TextFieldValue) {
        if (next.text != value.text) {
            // Letters typed in one go undo together, not one at a time.
            val now = SystemClock.uptimeMillis()
            val sameRun = kotlin.math.abs(next.text.length - value.text.length) <= 1 && now - lastUndoPush < 900
            if (!sameRun && undoStack.lastOrNull() != value.text) {
                undoStack.add(value.text)
                if (undoStack.size > 60) undoStack.removeAt(0)
            }
            lastUndoPush = now
            redoStack.clear()
        }
        value = next
    }

    fun insertSnippet(snippet: String) {
        val t = value.text
        val s = value.selection.min.coerceIn(0, t.length)
        val e = value.selection.max.coerceIn(s, t.length)
        val inserted = when (snippet) {
            "[]" -> "[]"
            "\$ \$" -> "\$\$"
            else -> snippet
        }
        val cursorOffset = when (snippet) {
            "[]", "\$ \$" -> s + 1
            else -> s + inserted.length
        }
        val next = t.substring(0, s) + inserted + t.substring(e)
        updateText(TextFieldValue(next, TextRange(cursorOffset)))
    }

    suspend fun loadFile() {
        loading = true
        error = ""
        failed = false
        val existingDraft = env.store.offline.drafts.get(versionId, path)
        try {
            val res = env.api.get("versions/$versionId/file", mapOf("path" to path))
            env.store.offline.putSource(versionId, path, res)
            val serverText = res.str("text")
            val serverSha = res.optStr("sha")
            readOnly = res.optBoolean("read_only")
            baseSha = serverSha
            savedText = serverText

            if (existingDraft != null) {
                when (classifyDraftSync(existingDraft, serverSha, serverText)) {
                    DraftSyncAction.ALREADY_SYNCED -> {
                        env.store.offline.drafts.remove(versionId, path)
                        value = TextFieldValue(serverText)
                        isOfflineDraft = false
                    }
                    DraftSyncAction.CAN_SAVE -> {
                        value = TextFieldValue(existingDraft.text)
                        isOfflineDraft = true
                        env.showSnack("Offline draft loaded — tap Save to sync")
                    }
                    DraftSyncAction.CONFLICT -> {
                        value = TextFieldValue(existingDraft.text)
                        conflictServerSha = serverSha
                        conflictServerText = serverText
                        isOfflineDraft = true
                    }
                }
            } else {
                value = TextFieldValue(serverText)
                isOfflineDraft = false
            }

            // Load latest build & problems for this version
            runCatching {
                val builds = env.api.get("builds", mapOf("version_id" to versionId.toString(), "limit" to "1"))
                    .rows("builds").map(BuildInfo::from)
                builds.firstOrNull()?.let { b ->
                    lastBuild = BuildInfo.from(env.api.get("builds/${b.id}").obj("build"))
                }
            }
        } catch (e: Exception) {
            val cached = env.store.offline.getSource(versionId, path)
            if (existingDraft != null) {
                value = TextFieldValue(existingDraft.text)
                savedText = cached?.str("text") ?: existingDraft.text
                baseSha = existingDraft.baseSha
                isOfflineDraft = true
            } else if (cached != null) {
                val txt = cached.str("text")
                value = TextFieldValue(txt)
                savedText = txt
                baseSha = cached.optStr("sha")
                readOnly = cached.optBoolean("read_only")
                isOfflineDraft = false
            } else {
                error = if (e is ApiError) e.localizedMessage ?: "Couldn't open the file" else NOT_CACHED
                failed = true
                readOnly = true
            }
        } finally {
            loading = false
            if (targetLine != null && targetLine > 1) {
                moveCursorToLine(targetLine, value.text)
            }
        }
    }

    suspend fun saveFile(overrideBaseSha: String? = baseSha) {
        if (saving || readOnly) return
        saving = true
        error = ""
        val text = value.text          // what goes out; typing may go on meanwhile and stays unsaved
        try {
            val res = env.api.put(
                "versions/$versionId/file",
                json(
                    "path" to path,
                    "text" to text,
                    "base_sha" to overrideBaseSha,
                ),
            )
            baseSha = res.optStr("sha")
            savedText = text
            isOfflineDraft = false
            env.store.offline.drafts.remove(versionId, path)
            env.store.offline.putSource(
                versionId,
                path,
                json("path" to path, "text" to text, "sha" to baseSha),
            )
            env.showSnack("Saved $path")
            env.triggerRefresh()
        } catch (e: ApiError) {
            if (e.code == 409 && e.errorCode == "changed") {
                conflictServerSha = e.body?.optStr("sha")
                conflictServerText = e.body?.optStr("text") ?: ""
            } else {
                error = e.localizedMessage ?: "Save failed"
            }
        } catch (_: Exception) {
            // Network down: store as offline draft
            env.store.offline.drafts.put(
                OfflineDraft(
                    versionId = versionId,
                    path = path,
                    text = value.text,
                    baseSha = baseSha,
                    updatedAtMs = System.currentTimeMillis(),
                )
            )
            isOfflineDraft = true
            env.showSnack("Offline — saved as draft; will check for conflicts on reconnect")
        } finally {
            saving = false
        }
    }

    LaunchedEffect(versionId, path) { loadFile() }

    // Nothing typed here is ever lost: leaving the screen hands unsaved text to the draft sync (which saves it, or
    // reports a conflict), and going to the background keeps a copy in case Android ends the app.
    fun keepDraft() {
        if (loading || readOnly || value.text == savedText) return
        env.store.offline.drafts.put(OfflineDraft(versionId, path, value.text, baseSha, System.currentTimeMillis()))
    }
    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(versionId, path) {
        val key = OpenEditors.key(versionId, path)
        OpenEditors.keys.add(key)
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP) keepDraft()
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
            OpenEditors.keys.remove(key)
            if (!loading && !readOnly && !failed) {
                if (value.text == savedText) {
                    if (!isOfflineDraft) env.store.offline.drafts.remove(versionId, path)
                } else {
                    keepDraft()
                    env.syncDrafts()
                }
            }
        }
    }
    LaunchedEffect(env.offlineMode) {
        if (!env.offlineMode && isOfflineDraft && !loading && value.text != savedText) saveFile()
    }

    // Update lastBuild live when SSE reports a finished build for this version
    val liveBuild = env.activeBuilds[versionId]
    LaunchedEffect(liveBuild?.status) {
        val b = liveBuild ?: return@LaunchedEffect
        if (!b.isActive) {
            runCatching {
                lastBuild = BuildInfo.from(env.api.get("builds/${b.id}").obj("build"))
            }
        }
    }

    val findMatches = remember(value.text, findQuery) {
        if (findQuery.isBlank()) emptyList()
        else {
            val q = findQuery.lowercase()
            val t = value.text.lowercase()
            buildList {
                var idx = t.indexOf(q)
                while (idx >= 0) {
                    add(idx)
                    idx = t.indexOf(q, idx + q.length.coerceAtLeast(1))
                }
            }
        }
    }

    val problemsByLine = remember(lastBuild, path) {
        mapProblemsToLines(lastBuild?.problems.orEmpty(), path)
    }

    val syntaxTransformation = remember(p.syntax) {
        VisualTransformation { text ->
            TransformedText(highlightLatex(text.text, p.syntax), OffsetMapping.Identity)
        }
    }

    val lineStarts = remember(value.text) {
        val found = mutableListOf(0)
        value.text.forEachIndexed { i, c -> if (c == '\n') found.add(i + 1) }
        found.toIntArray()
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(p.ground)
            .imePadding(),
    ) {
        // Editor toolbar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(p.panel)
                .border(1.dp, p.line)
                .padding(horizontal = 8.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.weight(1f),
            ) {
                IconButton(onClick = env.goBack, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Outlined.ArrowBack, "Back", tint = p.ink, modifier = Modifier.size(20.dp))
                }
                Column(Modifier.weight(1f)) {
                    Text(
                        path,
                        style = MaterialTheme.typography.titleSmall.copy(fontFamily = MonoFont),
                        color = p.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    val sub = buildList {
                        if (isOfflineDraft) add("Offline draft")
                        else if (dirty) add("Unsaved")
                        else add("Saved")
                        if (readOnly) add("Read-only")
                    }.joinToString(" · ")
                    MutedText(sub, maxLines = 1)
                }
            }

            Row(verticalAlignment = Alignment.CenterVertically) {
                if (!readOnly) IconButton(
                    onClick = {
                        if (undoStack.isNotEmpty()) {
                            val prev = undoStack.removeAt(undoStack.lastIndex)
                            redoStack.add(value.text)
                            lastUndoPush = 0L
                            value = TextFieldValue(prev, TextRange(changeEnd(value.text, prev)))
                        }
                    },
                    enabled = undoStack.isNotEmpty(),
                    modifier = Modifier.size(34.dp),
                ) { Icon(Icons.Outlined.Undo, "Undo", tint = if (undoStack.isNotEmpty()) p.ink else p.muted, modifier = Modifier.size(18.dp)) }

                if (!readOnly) IconButton(
                    onClick = {
                        if (redoStack.isNotEmpty()) {
                            val next = redoStack.removeAt(redoStack.lastIndex)
                            undoStack.add(value.text)
                            value = TextFieldValue(next, TextRange(changeEnd(value.text, next)))
                        }
                    },
                    enabled = redoStack.isNotEmpty(),
                    modifier = Modifier.size(34.dp),
                ) { Icon(Icons.Outlined.Redo, "Redo", tint = if (redoStack.isNotEmpty()) p.ink else p.muted, modifier = Modifier.size(18.dp)) }

                IconButton(onClick = { showFind = !showFind }, modifier = Modifier.size(34.dp)) {
                    Icon(Icons.Outlined.Search, "Find", tint = if (showFind) p.accent else p.ink, modifier = Modifier.size(18.dp))
                }

                // AI Rewrite selection button
                if (!readOnly) IconButton(
                    onClick = {
                        val sel = value.selection
                        val selectedText = if (sel.length > 0) {
                            value.text.substring(sel.min, sel.max)
                        } else {
                            // Use current paragraph if no selection
                            val pos = sel.start.coerceIn(0, value.text.length)
                            val start = value.text.lastIndexOf("\n\n", (pos - 1).coerceAtLeast(0)).let { if (it < 0) 0 else it + 2 }
                            val end = value.text.indexOf("\n\n", pos).let { if (it < 0) value.text.length else it }
                            rewriteRange = TextRange(start, end)
                            value.text.substring(start, end)
                        }
                        if (sel.length > 0) rewriteRange = TextRange(sel.min, sel.max)
                        rewriteBefore = selectedText
                        rewriteResult = null
                        showRewriteDialog = true
                    },
                    modifier = Modifier.size(34.dp),
                ) { Icon(Icons.Outlined.AutoFixHigh, "Rewrite selection", tint = p.accent, modifier = Modifier.size(18.dp)) }

                if (!readOnly) TextButton(
                    onClick = { scope.launch { saveFile() } },
                    enabled = !saving && (dirty || isOfflineDraft),
                    contentPadding = PaddingValues(horizontal = 8.dp),
                ) {
                    Text(if (saving) "…" else "Save", color = if (dirty || isOfflineDraft) p.accent else p.muted)
                }

                if (!readOnly) IconButton(
                    onClick = {
                        scope.launch {
                            if (dirty) saveFile()
                            env.startBuild(versionId, projectId, path, null, false)
                        }
                    },
                    modifier = Modifier.size(34.dp),
                ) {
                    if (liveBuild?.isActive == true) {
                        CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp, color = p.accent)
                    } else {
                        Icon(Icons.Outlined.PlayArrow, "Build", tint = p.accent, modifier = Modifier.size(20.dp))
                    }
                }
            }
        }

        // Optional Find bar
        if (showFind) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(p.panelAlt)
                    .border(1.dp, p.line)
                    .padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(
                    value = findQuery,
                    onValueChange = { findQuery = it; findMatchIdx = 0 },
                    modifier = Modifier.weight(1f),
                    placeholder = { Text("Find in file") },
                    singleLine = true,
                )
                Text(
                    if (findMatches.isEmpty()) "0" else "${(findMatchIdx % findMatches.size) + 1}/${findMatches.size}",
                    style = MaterialTheme.typography.labelSmall,
                    color = p.muted,
                )
                IconButton(
                    enabled = findMatches.isNotEmpty(),
                    onClick = {
                        findMatchIdx = (findMatchIdx + 1) % findMatches.size
                        val pos = findMatches[findMatchIdx]
                        value = value.copy(selection = TextRange(pos, pos + findQuery.length))
                        val lineNum = value.text.substring(0, pos).count { it == '\n' } + 1
                        moveCursorToLine(lineNum)
                    },
                    modifier = Modifier.size(32.dp),
                ) { Icon(Icons.Outlined.KeyboardArrowDown, "Next match", tint = p.accent) }
            }
        }

        // Build problems + SyncTeX forward strip
        val problemCount = lastBuild?.problems?.size ?: 0
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(p.panel)
                .padding(horizontal = 12.dp, vertical = 5.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                modifier = Modifier.weight(1f),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                val active = liveBuild
                if (active?.isActive == true) {
                    val step = if (active.status == "queued") "Waiting for the computer" else buildStep(env.buildLogs[active.id])
                    Text("$step…", style = MaterialTheme.typography.labelMedium, color = p.accent, maxLines = 1, overflow = TextOverflow.Ellipsis)
                } else if (problemCount > 0) {
                    StatusPill(
                        problemWords(lastBuild?.errors ?: 0, lastBuild?.warnings ?: 0),
                        if ((lastBuild?.errors ?: 0) > 0) p.error else p.warning,
                        modifier = Modifier.clickable { showProblems = !showProblems },
                    )
                } else if (lastBuild?.status == "ok") {
                    StatusPill("Built in ${String.format("%.1f", lastBuild?.seconds ?: 0.0)} s", p.success)
                } else {
                    MutedText("Line ${value.text.substring(0, value.selection.start.coerceIn(0, value.text.length)).count { it == '\n' } + 1}")
                }
            }

            // Show in PDF (SyncTeX forward)
            Text(
                "Show in PDF",
                style = MaterialTheme.typography.labelMedium,
                color = p.accent,
                modifier = Modifier.clickable {
                    val curLine = value.text.substring(0, value.selection.start.coerceIn(0, value.text.length)).count { it == '\n' } + 1
                    scope.launch {
                        try {
                            val res = env.api.get(
                                "versions/$versionId/synctex/view",
                                mapOf("path" to path, "line" to curLine.toString()),
                            )
                            val pg = res.optInt("page", 1)
                            env.navigate(Route.ProjectView(projectId, "read", versionId, pg))
                        } catch (e: Exception) {
                            env.showSnack(e.localizedMessage ?: "SyncTeX unavailable — build first")
                        }
                    }
                },
            )
        }

        if (error.isNotEmpty()) {
            Box(Modifier.padding(horizontal = 12.dp, vertical = 6.dp)) { ErrorBanner(error) }
        }

        // Collapsible Problems drawer
        if (showProblems && lastBuild != null) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(max = 200.dp)
                    .background(p.panelAlt)
                    .border(1.dp, p.line)
                    .verticalScroll(rememberScrollState())
                    .padding(10.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    SectionLabel("Problems (${lastBuild!!.problems.size})")
                    Text("Hide", style = MaterialTheme.typography.labelMedium, color = p.accent, modifier = Modifier.clickable { showProblems = false })
                }
                lastBuild!!.problems.forEach { prob ->
                    val col = when (prob.level) {
                        "error" -> p.error
                        "warning" -> p.warning
                        else -> p.muted
                    }
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(CardShape)
                            .background(p.panel)
                            .border(1.dp, p.line, CardShape)
                            .clickable {
                                if (prob.line != null) moveCursorToLine(prob.line)
                                showProblems = false
                            }
                            .padding(8.dp),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                            Text(
                                (prob.path ?: path) + prob.line?.let { ":$it" }.orEmpty(),
                                style = MaterialTheme.typography.labelSmall.copy(fontFamily = MonoFont),
                                color = col,
                            )
                            Text(
                                if (explainBusy) "…" else "Explain",
                                style = MaterialTheme.typography.labelMedium,
                                color = p.accent,
                                modifier = Modifier.clickable(enabled = !explainBusy) {
                                    explainBusy = true
                                    scope.launch {
                                        try {
                                            val res = env.api.post(
                                                "ai/explain",
                                                json("build_id" to lastBuild!!.id, "problem" to prob.index),
                                            )
                                            explainResult = AiExplainResult.from(res)
                                        } catch (e: Exception) {
                                            env.showSnack(e.localizedMessage ?: "AI explanation unavailable")
                                        } finally {
                                            explainBusy = false
                                        }
                                    }
                                },
                            )
                        }
                        Text(prob.message, style = MaterialTheme.typography.bodySmall, color = p.ink)
                        prob.hint?.let { MutedText(it) }
                    }
                }
            }
        }

        // Main editor surface with line numbers + LaTeX syntax highlighting
        if (loading) {
            Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = p.accent)
            }
        } else {
            val codeStyle = TextStyle(
                fontFamily = MonoFont,
                fontSize = 13.5.sp,
                lineHeight = CodeLineHeight,
                color = p.ink,
            )
            Row(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .verticalScroll(editorScroll)
                    .padding(vertical = 8.dp),
            ) {
                // Long lines wrap, so a paragraph reads without scrolling sideways. The number sits
                // beside the first row of its line, and only the numbers on screen are drawn.
                BasicTextField(
                    value = value,
                    onValueChange = { if (!readOnly) updateText(it) },
                    readOnly = readOnly,
                    textStyle = codeStyle,
                    cursorBrush = SolidColor(p.accent),
                    visualTransformation = syntaxTransformation,
                    onTextLayout = { codeLayout = it },
                    // Autocorrect would "fix" commands and labels.
                    keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, capitalization = KeyboardCapitalization.None),
                    modifier = Modifier
                        .fillMaxWidth()
                        .onFocusChanged { typing = it.isFocused }
                        .drawBehind {
                            val gutter = GutterWidth.toPx()
                            drawLine(p.line, Offset(gutter, 0f), Offset(gutter, size.height), 1.dp.toPx())
                            val layout = codeLayout ?: return@drawBehind
                            val length = layout.layoutInput.text.length
                            val top = editorScroll.value.toFloat()
                            val bottom = top + editorScroll.viewportSize
                            val firstShown = layout.getLineStart(layout.getLineForVerticalPosition(top))
                            var n = lineStarts.binarySearch(firstShown).let { if (it >= 0) it else -it - 2 }.coerceAtLeast(0)
                            while (n < lineStarts.size && lineStarts[n] <= length) {
                                val row = layout.getLineForOffset(lineStarts[n])
                                if (layout.getLineTop(row) > bottom) break
                                val probs = problemsByLine[n + 1]
                                val color = when {
                                    probs?.any { it.level == "error" } == true -> p.error
                                    probs?.isNotEmpty() == true -> p.warning
                                    else -> p.muted
                                }
                                val number = numberMeasurer.measure((n + 1).toString(), codeStyle.copy(color = color))
                                val y = layout.getLineBaseline(row) - number.firstBaseline
                                drawText(number, topLeft = Offset(gutter - 8.dp.toPx() - number.size.width, y))
                                n++
                            }
                        }
                        .padding(start = GutterWidth + 10.dp, end = 10.dp),
                )
            }
        }

        // LaTeX quick-symbol key row above keyboard
        if (!readOnly) Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(p.panel)
                .border(1.dp, p.line)
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 8.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            LatexKeys.forEach { sym ->
                Box(
                    modifier = Modifier
                        .clip(CardShape)
                        .background(p.panelAlt)
                        .border(1.dp, p.line, CardShape)
                        .clickable { insertSnippet(sym) }
                        .padding(horizontal = 12.dp, vertical = 7.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        sym,
                        style = MaterialTheme.typography.labelLarge.copy(fontFamily = MonoFont),
                        color = p.accent,
                    )
                }
            }
        }
    }

    // Conflict resolution dialog
    if (conflictServerText != null) {
        val places = remember(conflictServerText, value.text) {
            differences(conflictServerText.orEmpty(), value.text)
        }
        AlertDialog(
            onDismissRequest = { conflictServerText = null },
            title = { Text("Changed on the computer too") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    MutedText(
                        "${path.substringAfterLast('/')} was saved there while you were editing. The two copies differ in " +
                            "${count(places.size, "place")}: struck out is the computer's, highlighted is yours."
                    )
                    places.take(40).forEach { place ->
                        Text("Line ${place.line}", style = MaterialTheme.typography.labelSmall, color = p.muted)
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(CardShape)
                                .background(p.ground)
                                .border(1.dp, p.line, CardShape)
                                .padding(8.dp),
                        ) {
                            InlineWordDiff(place.spans)
                        }
                    }
                    if (places.size > 40) MutedText("and ${places.size - 40} more")
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    val sha = conflictServerSha
                    conflictServerText = null
                    scope.launch { saveFile(overrideBaseSha = sha) }
                }) { Text("Keep mine", color = p.accent) }
            },
            dismissButton = {
                TextButton(onClick = {
                    val serverTxt = conflictServerText.orEmpty()
                    baseSha = conflictServerSha
                    savedText = serverTxt
                    value = TextFieldValue(serverTxt)
                    isOfflineDraft = false
                    env.store.offline.drafts.remove(versionId, path)
                    conflictServerText = null
                }) { Text("Use computer's copy") }
            },
        )
    }

    // AI Explain + Apply patch dialog
    explainResult?.let { exp ->
        AlertDialog(
            onDismissRequest = { explainResult = null },
            title = { Text("AI explanation") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(exp.explanation, style = MaterialTheme.typography.bodyMedium, color = p.ink)
                    exp.patch?.let { patch ->
                        SectionLabel("Proposed patch (${patch.path}:${patch.startLine})")
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(CardShape)
                                .background(p.panelAlt)
                                .border(1.dp, p.line, CardShape)
                                .padding(8.dp),
                        ) {
                            InlineWordDiff(wordDiff(patch.before, patch.after))
                        }
                    }
                }
            },
            confirmButton = {
                if (exp.patch != null) {
                    TextButton(onClick = {
                        val patched = applyAiPatch(value.text, exp.patch)
                        if (patched != null) {
                            updateText(TextFieldValue(patched, value.selection))
                            env.showSnack("Patch applied — review and Save")
                        } else {
                            env.showSnack("Couldn't match patch context")
                        }
                        explainResult = null
                    }) { Text("Apply patch", color = p.accent) }
                }
            },
            dismissButton = { TextButton(onClick = { explainResult = null }) { Text("Close") } },
        )
    }

    // AI Rewrite selection dialog with word diff
    if (showRewriteDialog) {
        AlertDialog(
            onDismissRequest = { showRewriteDialog = false },
            title = { Text("Rewrite selection") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    OutlinedTextField(
                        value = rewriteInstruction,
                        onValueChange = { rewriteInstruction = it },
                        label = { Text("Instruction") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (rewriteBusy) {
                        LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line)
                    }
                    val rewritten = rewriteResult
                    if (rewritten != null) {
                        SectionLabel("Word diff")
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(CardShape)
                                .background(p.panelAlt)
                                .border(1.dp, p.line, CardShape)
                                .padding(8.dp),
                        ) {
                            InlineWordDiff(wordDiff(rewriteBefore, rewritten))
                        }
                    } else {
                        MutedText("Selected (${rewriteBefore.length} chars): ${rewriteBefore.take(160)}")
                    }
                }
            },
            confirmButton = {
                if (rewriteResult != null) {
                    TextButton(onClick = {
                        val replacement = rewriteResult!!
                        val next = value.text.replaceRange(rewriteRange.min, rewriteRange.max, replacement)
                        updateText(TextFieldValue(next, TextRange(rewriteRange.min + replacement.length)))
                        showRewriteDialog = false
                        env.showSnack("Rewrite inserted")
                    }) { Text("Accept", color = p.accent) }
                } else {
                    TextButton(
                        enabled = !rewriteBusy && rewriteBefore.isNotBlank(),
                        onClick = {
                            rewriteBusy = true
                            scope.launch {
                                try {
                                    val res = env.api.post(
                                        "ai/rewrite",
                                        json(
                                            "version_id" to versionId,
                                            "path" to path,
                                            "text" to rewriteBefore,
                                            "instruction" to rewriteInstruction,
                                            "stream" to false,
                                        ),
                                    )
                                    rewriteResult = res.str("text")
                                } catch (e: Exception) {
                                    env.showSnack(e.localizedMessage ?: "AI rewrite unavailable")
                                } finally {
                                    rewriteBusy = false
                                }
                            }
                        },
                    ) { Text(if (rewriteBusy) "Rewriting…" else "Rewrite", color = p.accent) }
                }
            },
            dismissButton = { TextButton(onClick = { showRewriteDialog = false }) { Text("Cancel") } },
        )
    }
}
