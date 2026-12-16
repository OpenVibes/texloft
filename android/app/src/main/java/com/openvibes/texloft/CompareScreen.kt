package com.openvibes.texloft

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

@Composable
fun CompareScreen(projectId: Int, initialA: String? = null, initialB: String? = null) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var moments by remember { mutableStateOf<List<Moment>>(emptyList()) }
    var keyA by remember { mutableStateOf(initialA) }
    var keyB by remember { mutableStateOf(initialB) }
    var baseCompare by remember { mutableStateOf<CompareResult?>(null) }
    val perFileCompare = remember { mutableStateMapOf<String, CompareResult>() }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var showPickA by remember { mutableStateOf(false) }
    var showPickB by remember { mutableStateOf(false) }

    LaunchedEffect(projectId) {
        try {
            moments = env.api.get("projects/$projectId/timeline", mapOf("limit" to "60"))
                .rows("moments").map(Moment::from)
            if (keyB == null && moments.isNotEmpty()) keyB = moments[0].key
            if (keyA == null && moments.size >= 2) keyA = moments[1].key
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Couldn't load timeline"
        }
    }

    LaunchedEffect(projectId, keyA, keyB) {
        val a = keyA
        val b = keyB
        if (a == null || b == null) {
            loading = false
            return@LaunchedEffect
        }
        loading = true
        error = ""
        perFileCompare.clear()
        try {
            val res = CompareResult.from(env.api.get("projects/$projectId/compare", mapOf("a" to a, "b" to b)))
            baseCompare = res
            if (res.path.isNotEmpty()) perFileCompare[res.path] = res
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Compare failed"
        } finally {
            loading = false
        }
    }

    val cmp = baseCompare
    val changedFiles = remember(cmp) {
        cmp?.files?.filter { it.status != "same" }.orEmpty().ifEmpty { cmp?.files.orEmpty() }
    }

    Column(modifier = Modifier.fillMaxSize().background(p.ground)) {
        // Header with moment pickers + swap + latexdiff PDF
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .background(p.panel)
                .border(1.dp, p.line)
                .padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    IconButton(onClick = env.goBack, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Outlined.ArrowBack, "Back", tint = p.ink)
                    }
                    Text("Compare", style = MaterialTheme.typography.titleLarge, color = p.ink)
                }
                if (keyA != null && keyB != null) {
                    OutlinedButton(
                        onClick = {
                            scope.launch {
                                try {
                                    env.api.post("projects/$projectId/compare/pdf", json("a" to keyA, "b" to keyB))
                                    env.showSnack("Building marked-up diff PDF…")
                                } catch (e: Exception) {
                                    env.showSnack(e.localizedMessage ?: "Diff PDF failed")
                                }
                            }
                        },
                        border = BorderStroke(1.dp, p.line),
                        shape = CardShape,
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                    ) { Text("Diff PDF", color = p.accent) }
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(Modifier.weight(1f)) {
                    val labelA = moments.find { it.key == keyA }?.title ?: keyA ?: "Older"
                    OutlinedButton(
                        onClick = { showPickA = true },
                        modifier = Modifier.fillMaxWidth(),
                        border = BorderStroke(1.dp, p.line),
                        shape = CardShape,
                    ) { Text(labelA, maxLines = 1, overflow = TextOverflow.Ellipsis, color = p.ink) }
                    DropdownMenu(showPickA, { showPickA = false }) {
                        moments.forEach { m ->
                            DropdownMenuItem(text = { Text("${m.title} (${relativeTime(m.at)})") }, onClick = { keyA = m.key; showPickA = false })
                        }
                    }
                }
                Icon(Icons.Outlined.ArrowForward, null, tint = p.muted, modifier = Modifier.size(18.dp))
                Box(Modifier.weight(1f)) {
                    val labelB = moments.find { it.key == keyB }?.title ?: keyB ?: "Newer"
                    OutlinedButton(
                        onClick = { showPickB = true },
                        modifier = Modifier.fillMaxWidth(),
                        border = BorderStroke(1.dp, p.line),
                        shape = CardShape,
                    ) { Text(labelB, maxLines = 1, overflow = TextOverflow.Ellipsis, color = p.ink) }
                    DropdownMenu(showPickB, { showPickB = false }) {
                        moments.forEach { m ->
                            DropdownMenuItem(text = { Text("${m.title} (${relativeTime(m.at)})") }, onClick = { keyB = m.key; showPickB = false })
                        }
                    }
                }
            }

            if (cmp != null) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    StatusPill("+${cmp.stats.wordsAdded} words", p.success)
                    StatusPill("-${cmp.stats.wordsRemoved} words", p.error)
                    if (cmp.stats.sectionsChanged.isNotEmpty()) {
                        MutedText(cmp.stats.sectionsChanged.joinToString(", "), maxLines = 1)
                    }
                }
            }
        }

        if (loading) {
            LinearProgressIndicator(Modifier.fillMaxWidth(), color = p.accent, trackColor = p.line)
        }
        if (error.isNotEmpty()) {
            Box(Modifier.padding(16.dp)) { ErrorBanner(error) }
        }

        if (changedFiles.isEmpty() && !loading) {
            Box(Modifier.padding(16.dp)) {
                EmptyBox("No differences", "Pick two different versions or saved states to compare.")
            }
        } else if (changedFiles.isNotEmpty()) {
            val pagerState = rememberPagerState(pageCount = { changedFiles.size })

            // File tabs strip (swipe or tap)
            ScrollableTabRow(
                selectedTabIndex = pagerState.currentPage.coerceIn(0, changedFiles.lastIndex),
                containerColor = p.panel,
                contentColor = p.accent,
                edgePadding = 12.dp,
            ) {
                changedFiles.forEachIndexed { idx, file ->
                    Tab(
                        selected = pagerState.currentPage == idx,
                        onClick = { scope.launch { pagerState.animateScrollToPage(idx) } },
                        text = {
                            Text(
                                "${file.path} (+${file.added}/-${file.removed})",
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        },
                    )
                }
            }

            HorizontalPager(
                state = pagerState,
                modifier = Modifier.weight(1f).fillMaxWidth(),
            ) { pageIdx ->
                val f = changedFiles[pageIdx]
                var fileCmp by remember(f.path, keyA, keyB) { mutableStateOf(perFileCompare[f.path]) }
                var fileLoading by remember(f.path, keyA, keyB) { mutableStateOf(fileCmp == null) }

                LaunchedEffect(f.path, keyA, keyB) {
                    if (fileCmp == null && keyA != null && keyB != null) {
                        fileLoading = true
                        runCatching {
                            val loaded = CompareResult.from(
                                env.api.get("projects/$projectId/compare", mapOf("a" to keyA!!, "b" to keyB!!, "path" to f.path))
                            )
                            perFileCompare[f.path] = loaded
                            fileCmp = loaded
                        }
                        fileLoading = false
                    }
                }

                if (fileLoading) {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(color = p.accent)
                    }
                } else {
                    val hunks = fileCmp?.hunks.orEmpty()
                    if (hunks.isEmpty()) {
                        Box(Modifier.padding(16.dp)) { EmptyBox("Identical", "${f.path} has no text changes.") }
                    } else {
                        LazyColumn(
                            modifier = Modifier.fillMaxSize(),
                            contentPadding = PaddingValues(12.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            items(hunks) { hunk ->
                                Column(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clip(CardShape)
                                        .background(p.panel)
                                        .border(1.dp, p.line, CardShape),
                                ) {
                                    Text(
                                        "@@ -${hunk.aLine} +${hunk.bLine} @@",
                                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = MonoFont),
                                        color = p.accent,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .background(p.panelAlt)
                                            .padding(horizontal = 10.dp, vertical = 4.dp),
                                    )
                                    hunk.rows.forEach { row ->
                                        when (row.type) {
                                            "mod" -> {
                                                Box(
                                                    modifier = Modifier
                                                        .fillMaxWidth()
                                                        .padding(horizontal = 10.dp, vertical = 4.dp),
                                                ) {
                                                    if (row.spans.isNotEmpty()) {
                                                        InlineWordDiff(row.spans)
                                                    } else {
                                                        InlineWordDiff(wordDiff(row.a.orEmpty(), row.b.orEmpty()))
                                                    }
                                                }
                                            }
                                            "add" -> {
                                                Text(
                                                    "+ ${row.b.orEmpty()}",
                                                    style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                                                    color = p.ink,
                                                    modifier = Modifier
                                                        .fillMaxWidth()
                                                        .background(p.success.copy(alpha = if (p.isDark) 0.22f else 0.20f))
                                                        .padding(horizontal = 10.dp, vertical = 3.dp),
                                                )
                                            }
                                            "del" -> {
                                                Text(
                                                    "- ${row.a.orEmpty()}",
                                                    style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                                                    color = p.ink,
                                                    modifier = Modifier
                                                        .fillMaxWidth()
                                                        .background(p.error.copy(alpha = if (p.isDark) 0.22f else 0.20f))
                                                        .padding(horizontal = 10.dp, vertical = 3.dp),
                                                )
                                            }
                                            else -> {
                                                Text(
                                                    "  ${row.b ?: row.a.orEmpty()}",
                                                    style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
                                                    color = p.muted,
                                                    modifier = Modifier
                                                        .fillMaxWidth()
                                                        .padding(horizontal = 10.dp, vertical = 2.dp),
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
        }
    }
}
