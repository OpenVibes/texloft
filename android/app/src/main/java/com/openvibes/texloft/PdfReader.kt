package com.openvibes.texloft

import android.app.Activity
import android.graphics.Bitmap
import android.view.WindowManager
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.magnifier
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import kotlin.math.roundToInt
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.launch

/** Dark-page inversion matrix with warm ink reduction for comfortable night reading. */
private val DarkPageMatrix = ColorMatrix(
    floatArrayOf(
        -0.86f, 0f, 0f, 0f, 232f,
        0f, -0.86f, 0f, 0f, 235f,
        0f, 0f, -0.86f, 0f, 238f,
        0f, 0f, 0f, 1f, 0f,
    )
)

@Composable
fun PdfReaderPane(
    project: Project,
    versions: List<Version>,
    activeVersion: Version,
    initialPage: Int? = null,
    onSelectVersion: (Version) -> Unit,
    onJumpToSource: (path: String, line: Int) -> Unit,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    // Keep screen awake while reading a PDF
    DisposableEffect(context) {
        val window = (context as? Activity)?.window
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        onDispose {
            window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    var holder by remember { mutableStateOf<PdfDoc?>(null) }
    var holderOf by remember { mutableIntStateOf(0) }     // the version the open PDF belongs to
    var loading by remember { mutableStateOf(true) }
    var fromCache by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var noPdf by remember { mutableStateOf(false) }
    var attempt by remember { mutableIntStateOf(0) }

    var darkPages by remember { mutableStateOf(env.store.darkPages) }
    var zoom by remember { mutableFloatStateOf(1f) }
    var pan by remember { mutableStateOf(Offset.Zero) }
    var showJumpDialog by remember { mutableStateOf(false) }
    var showVersionMenu by remember { mutableStateOf(false) }
    var synctexMenu by remember { mutableStateOf<Triple<Int, Float, Float>?>(null) }
    var synctexBusy by remember { mutableStateOf(false) }

    // Selected text, and the end of it a finger is moving
    val pressOpensSource = remember { env.store.pressOpensSource }
    var selection by remember { mutableStateOf<PdfSelection?>(null) }
    var drag by remember { mutableStateOf<SelectionDrag?>(null) }
    var finger by remember { mutableStateOf(Offset.Zero) }
    var pressing by remember { mutableStateOf(false) }
    var moved by remember { mutableStateOf(false) }
    val haptics = LocalHapticFeedback.current
    val view = LocalView.current
    val menu = remember(view) { SelectionMenu(view) }
    DisposableEffect(menu) { onDispose { menu.hide() } }
    BackHandler(selection != null) { selection = null }

    // The list opens at the page read last. It is never told to scroll while the PDF is still loading:
    // that would wait for a list that isn't on the screen yet, and the PDF would never open.
    val firstVersion = remember { activeVersion.id }
    val savedPage = remember(activeVersion.id) {
        (initialPage?.minus(1)?.takeIf { activeVersion.id == firstVersion } ?: env.store.lastReadPage(activeVersion.id)).coerceAtLeast(0)
    }
    val listState = rememberSaveable(activeVersion.id, saver = LazyListState.Saver) { LazyListState(savedPage) }

    // Remember current page whenever user scrolls
    val currentPage by remember(listState) {
        derivedStateOf { listState.firstVisibleItemIndex }
    }
    LaunchedEffect(currentPage, activeVersion.id) {
        env.store.setLastReadPage(activeVersion.id, currentPage)
    }

    // Open the PDF: the copy on this phone when it is the newest, else from the server. After a build the
    // old one stays on the screen until the new one is here.
    LaunchedEffect(activeVersion.id, activeVersion.pdfSha ?: activeVersion.pdfUrl, attempt) {
        val id = activeVersion.id
        val sha = activeVersion.pdfSha
        val offline = env.store.offline
        if (holderOf != id) {
            holder?.close()
            holder = null
            selection = null
        }
        loading = holder == null
        error = ""
        noPdf = false
        suspend fun download() = PdfDoc.open(
            offline.putPdf(
                id, sha,
                if (!activeVersion.pdfUrl.isNullOrBlank()) env.api.getBytesAbsolute(activeVersion.pdfUrl)
                else env.api.getBytes("versions/$id/pdf"),
                pinned = project.starred,
            ),
        )
        try {
            // A saved copy that can't be opened was cut short while saving: get it again.
            val saved = offline.getPdf(id, sha)?.let { file -> attemptOrNull { PdfDoc.open(file) } }
            var older = false
            val opened = saved ?: try {
                download()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                val last = offline.latestPdf(id)?.takeIf { (e as? ApiError)?.code != 404 } ?: throw e
                older = true
                PdfDoc.open(last)
            }
            holder?.close()
            holder = opened
            holderOf = id
            selection = null
            fromCache = saved != null || older
            if (older && sha != null) env.showSnack("Couldn't get the newest PDF. This is the copy saved on this phone.")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            noPdf = (e as? ApiError)?.code == 404
            val why = if (noPdf) "No PDF built for this version yet." else e.localizedMessage ?: "Couldn't open PDF"
            if (holder == null) error = why else env.showSnack(why)
        }
        loading = false
    }

    DisposableEffect(Unit) {
        onDispose { holder?.close() }
    }

    Box(modifier = Modifier.fillMaxSize().background(p.ground)) {
        when {
            loading -> {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        CircularProgressIndicator(color = p.accent)
                        MutedText("Opening PDF…")
                    }
                }
            }
            error.isNotEmpty() -> {
                Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
                    EmptyBox(
                        title = "PDF unavailable",
                        detail = error,
                        actionLabel = if (!noPdf) "Try again" else if (project.canEdit) "Build now" else null,
                        onAction = {
                            if (noPdf) env.startBuild(activeVersion.id, project.id, project.title, null, false) else attempt++
                        },
                    )
                }
            }
            holder != null -> {
                val doc = holder!!
                val density = LocalDensity.current
                val renderScale = remember(zoom) {
                    when {
                        zoom > 2.2f -> 2.8f
                        zoom > 1.4f -> 2.0f
                        else -> 1.35f
                    }
                }

                var paneAt by remember { mutableStateOf(Offset.Zero) }
                BoxWithConstraints(
                    modifier = Modifier
                        .fillMaxSize()
                        .clipToBounds()
                        .onGloballyPositioned { paneAt = it.positionInRoot() }
                        .magnifier(
                            sourceCenter = { if (drag != null && moved) finger else Offset.Unspecified },
                            zoom = 1.5f,
                            size = DpSize(150.dp, 54.dp),
                            cornerRadius = 14.dp,
                            elevation = 6.dp,
                        )
                        .pointerInput(Unit) {
                            awaitEachGesture {
                                awaitFirstDown(requireUnconsumed = false)
                                do {
                                    val event = awaitPointerEvent()
                                    if (drag != null) continue     // the finger is selecting, not moving the page
                                    val pointers = event.changes.count { it.pressed }
                                    if (pointers >= 2 || zoom > 1.05f) {
                                        val zoomChange = event.calculateZoom()
                                        val panChange = event.calculatePan()
                                        val nextZoom = (zoom * zoomChange).coerceIn(1f, 3.5f)
                                        if (zoomChange != 1f || zoom > 1.05f) {
                                            zoom = nextZoom
                                            pan = if (nextZoom <= 1.02f) {
                                                Offset.Zero
                                            } else {
                                                val maxX = size.width * (nextZoom - 1f) / 2f
                                                val maxY = size.height * (nextZoom - 1f) / 2f
                                                Offset(
                                                    (pan.x + panChange.x).coerceIn(-maxX, maxX),
                                                    (pan.y + panChange.y).coerceIn(-maxY, maxY),
                                                )
                                            }
                                            if (pointers >= 2) {
                                                event.changes.forEach { it.consume() }
                                            }
                                        }
                                    }
                                } while (event.changes.any { it.pressed })
                            }
                        },
                ) {
                    val baseWidthPx = with(density) { (maxWidth - 20.dp).toPx().toInt().coerceAtLeast(320) }
                    val targetWidthPx = (baseWidthPx * renderScale).toInt()
                    val paneW = constraints.maxWidth.toFloat()
                    val paneH = constraints.maxHeight.toFloat()
                    val side = with(density) { 10.dp.toPx() }

                    /** Where the pages are on the screen right now. */
                    fun map(): ReaderMap {
                        val info = listState.layoutInfo
                        return ReaderMap(
                            paneW, paneH, side, paneW - 2 * side, zoom, pan,
                            info.visibleItemsInfo.map { PageSlot(it.index, (it.offset - info.viewportStartOffset).toFloat(), it.size.toFloat()) },
                            doc.pageSizes,
                        )
                    }

                    LazyColumn(
                        state = listState,
                        modifier = Modifier
                            .fillMaxSize()
                            .graphicsLayer(
                                scaleX = zoom,
                                scaleY = zoom,
                                translationX = pan.x,
                                translationY = pan.y,
                            ),
                        contentPadding = PaddingValues(start = 10.dp, end = 10.dp, top = 50.dp, bottom = 76.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(doc.pageCount, key = { idx -> "${activeVersion.id}-$idx" }) { idx ->
                            val (pw, ph) = doc.pageSizes[idx]
                            val aspect = pw.toFloat() / ph.coerceAtLeast(1).toFloat()
                            // Zooming in keeps the page on the screen until the sharper one is drawn.
                            var bitmap by remember(doc, idx) { mutableStateOf<Bitmap?>(null) }

                            LaunchedEffect(doc, idx, targetWidthPx) {
                                doc.render(idx, targetWidthPx)?.let { bitmap = it }
                            }

                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .aspectRatio(aspect)
                                    .clip(CardShape)
                                    .background(if (darkPages) Color(0xFF161A1E) else Color.White)
                                    .border(1.dp, p.line, CardShape)
                                    .pointerInput(doc, idx) {
                                        detectTapGestures(
                                            onTap = { selection = null },
                                            onDoubleTap = {
                                                if (zoom > 1.2f) {
                                                    zoom = 1f
                                                    pan = Offset.Zero
                                                } else {
                                                    zoom = 2.2f
                                                }
                                            },
                                            onLongPress = if (pressOpensSource) { at ->
                                                synctexMenu = Triple(idx + 1, at.x / size.width * pw, at.y / size.height * ph)
                                            } else null,
                                        )
                                    }
                                    .then(
                                        if (pressOpensSource) Modifier
                                        else Modifier.pointerInput(doc, idx) {
                                            fun place(at: Offset) = PagePoint(idx, at.x / size.width * pw, at.y / size.height * ph)
                                            detectDragGesturesAfterLongPress(
                                                onDragStart = { at ->
                                                    if (!doc.hasText) env.showSnack("This phone's Android can't read the text of a PDF")
                                                    else scope.launch {
                                                        val word = doc.word(place(at))
                                                        selection = word
                                                        if (word != null) {
                                                            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                                                            if (pressing) drag = SelectionDrag(word.start, word.pieces.first())
                                                        }
                                                    }
                                                    pressing = true
                                                    moved = false
                                                    map().toScreen(place(at))?.let { finger = it }
                                                },
                                                onDragEnd = { pressing = false; drag = null },
                                                onDragCancel = { pressing = false; drag = null },
                                                onDrag = { change, _ ->
                                                    change.consume()
                                                    moved = true
                                                    map().toScreen(place(change.position))?.let { finger = it }
                                                },
                                            )
                                        }
                                    ),
                                contentAlignment = Alignment.Center,
                            ) {
                                val bmp = bitmap
                                if (bmp != null) {
                                    Image(
                                        bitmap = bmp.asImageBitmap(),
                                        contentDescription = "Page ${idx + 1}",
                                        contentScale = ContentScale.FillBounds,
                                        colorFilter = if (darkPages) ColorFilter.colorMatrix(DarkPageMatrix) else null,
                                        modifier = Modifier.fillMaxSize(),
                                    )
                                } else {
                                    CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = p.accent)
                                }
                                Canvas(Modifier.fillMaxSize()) {
                                    selection?.on(idx)?.let { drawSelection(it, pw, darkPages) }
                                }
                            }
                        }
                    }

                    // The selection reaches from the end that stays to the finger.
                    val held = drag
                    LaunchedEffect(held, doc) {
                        held ?: return@LaunchedEffect
                        snapshotFlow { map().toPage(finger) }.filterNotNull().collect { at ->
                            val next = doc.stretch(held, at)
                            if (next != null && next != selection) {
                                selection = next
                                haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            }
                        }
                    }
                    // Near the top or the bottom of the screen the pages move along.
                    LaunchedEffect(held) {
                        held ?: return@LaunchedEffect
                        val edge = with(density) { 56.dp.toPx() }
                        while (true) {
                            withFrameNanos { }
                            val past = (finger.y - edge).coerceAtMost(0f) + (finger.y - paneH + edge).coerceAtLeast(0f)
                            if (moved && past != 0f) listState.scrollBy((past * .3f).coerceIn(-36f, 36f) / zoom)
                        }
                    }

                    selection?.let { sel ->
                        fun corner(start: Boolean): Offset? {
                            val piece = if (start) sel.pieces.first() else sel.pieces.last()
                            val line = if (start) piece.boxes.first() else piece.boxes.last()
                            return map().toScreen(PagePoint(piece.start.page, if (start) line.left else line.right, line.bottom))
                        }

                        val still = drag == null && !pressing && !listState.isScrollInProgress
                        LaunchedEffect(sel, still, zoom, pan) {
                            menu.hide()
                            if (!still) return@LaunchedEffect
                            delay(150)
                            val room = with(density) { 30.dp.toPx() }      // the handles hang under the text
                            val from = corner(true)
                            val to = corner(false)
                            val first = sel.pieces.first().boxes.first()
                            val lineHeight = (first.bottom - first.top) * (paneW - 2 * side) / doc.pageSizes[sel.start.page].first * zoom
                            val top = (from?.y?.minus(lineHeight) ?: 0f)
                            val bottom = (to?.y?.plus(room) ?: paneH)
                            if (bottom < 0 || top > paneH) return@LaunchedEffect
                            val oneLine = sel.pieces.size == 1 && sel.pieces[0].boxes.size == 1 && from != null && to != null
                            menu.show(
                                area = android.graphics.Rect(
                                    (paneAt.x + if (oneLine) from!!.x.coerceIn(0f, paneW) else 0f).roundToInt(),
                                    (paneAt.y + top.coerceAtLeast(0f)).roundToInt(),
                                    (paneAt.x + if (oneLine) to!!.x.coerceIn(0f, paneW) else paneW).roundToInt(),
                                    (paneAt.y + bottom.coerceAtMost(paneH)).roundToInt(),
                                ),
                                text = { sel.text },
                                onSelectAll = { scope.launch { doc.all()?.let { selection = it } } },
                                onDone = { selection = null },
                                onProblem = { env.showSnack(it) },
                            )
                        }
                        DisposableEffect(Unit) { onDispose { menu.hide() } }

                        listOf(true, false).forEach { start ->
                            SelectionHandle(
                                start = start,
                                at = { corner(start) },
                                onGrab = {
                                    map().toScreen(if (start) sel.start else sel.stop)?.let {
                                        finger = it
                                        moved = false
                                        drag = SelectionDrag(if (start) sel.stop else sel.start)
                                    }
                                },
                                onMove = { by ->
                                    moved = true
                                    finger += by
                                },
                                onRelease = { drag = null },
                            )
                        }
                    }
                }

                // Top floating reader bar: version flip + dark pages + zoom reset
                Row(
                    modifier = Modifier
                        .align(Alignment.TopCenter)
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box {
                        Row(
                            modifier = Modifier
                                .clip(CardShape)
                                .background(p.panel.copy(alpha = 0.94f))
                                .border(1.dp, p.line, CardShape)
                                .clickable(enabled = versions.size > 1) { showVersionMenu = true }
                                .padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Text(
                                activeVersion.label,
                                style = MaterialTheme.typography.labelMedium,
                                color = p.ink,
                            )
                            if (fromCache) {
                                Icon(Icons.Outlined.OfflinePin, "Offline copy", tint = p.success, modifier = Modifier.size(14.dp))
                            }
                            if (versions.size > 1) {
                                Icon(Icons.Outlined.SwapVert, "Switch version", tint = p.accent, modifier = Modifier.size(15.dp))
                            }
                        }
                        DropdownMenu(showVersionMenu, { showVersionMenu = false }) {
                            versions.forEach { v ->
                                DropdownMenuItem(
                                    text = { Text("${v.label} (${v.pdf})") },
                                    onClick = {
                                        showVersionMenu = false
                                        // Preserve current page when flipping to another version
                                        env.store.setLastReadPage(v.id, currentPage)
                                        onSelectVersion(v)
                                    },
                                )
                            }
                        }
                    }

                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (zoom > 1.05f) {
                            SmallFloatingActionButton(
                                onClick = { zoom = 1f; pan = Offset.Zero },
                                containerColor = p.panel,
                                contentColor = p.accent,
                                shape = CardShape,
                            ) {
                                Text("${String.format("%.1f", zoom)}×", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                        Row(
                            modifier = Modifier
                                .clip(CardShape)
                                .background(p.panel.copy(alpha = 0.94f))
                                .border(1.dp, p.line, CardShape)
                                .clickable {
                                    darkPages = !darkPages
                                    env.store.darkPages = darkPages
                                }
                                .padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Icon(
                                if (darkPages) Icons.Outlined.LightMode else Icons.Outlined.DarkMode,
                                contentDescription = "Toggle dark pages",
                                tint = p.accent,
                                modifier = Modifier.size(15.dp),
                            )
                            Text(
                                if (darkPages) "White page" else "Dark page",
                                style = MaterialTheme.typography.labelMedium,
                                color = p.ink,
                            )
                        }
                    }
                }

                // Bottom floating page pill (tap to jump to page)
                Row(
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .padding(bottom = 14.dp)
                        .clip(CardShape)
                        .background(p.panel.copy(alpha = 0.95f))
                        .border(1.dp, p.line, CardShape)
                        .clickable { showJumpDialog = true }
                        .padding(horizontal = 14.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        "Page ${currentPage + 1} / ${doc.pageCount}",
                        style = MaterialTheme.typography.labelLarge,
                        color = p.ink,
                    )
                    Text("· Jump", style = MaterialTheme.typography.labelMedium, color = p.accent)
                }
            }
        }
    }

    // Jump to page dialog
    val total = holder?.pageCount ?: 0
    if (showJumpDialog && total > 0) {
        var pageInput by remember { mutableStateOf((currentPage + 1).toString()) }
        AlertDialog(
            onDismissRequest = { showJumpDialog = false },
            title = { Text("Jump to page") },
            text = {
                OutlinedTextField(
                    value = pageInput,
                    onValueChange = { pageInput = it.filter(Char::isDigit) },
                    label = { Text("Page (1–$total)") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    val target = (pageInput.toIntOrNull() ?: 1).coerceIn(1, total) - 1
                    showJumpDialog = false
                    scope.launch { listState.scrollToItem(target) }
                }) { Text("Go", color = p.accent) }
            },
            dismissButton = { TextButton(onClick = { showJumpDialog = false }) { Text("Cancel") } },
        )
    }

    // Long-press SyncTeX "Go to source" sheet/dialog
    synctexMenu?.let { (pageNum, pdfX, pdfY) ->
        AlertDialog(
            onDismissRequest = { synctexMenu = null },
            title = { Text("Page $pageNum") },
            text = {
                Text(
                    if (synctexBusy) "Finding source line via SyncTeX…"
                    else "Jump to the LaTeX source line corresponding to this spot (SyncTeX)?",
                )
            },
            confirmButton = {
                TextButton(
                    enabled = !synctexBusy,
                    onClick = {
                        synctexBusy = true
                        scope.launch {
                            try {
                                val res = env.api.get(
                                    "versions/${activeVersion.id}/synctex/edit",
                                    mapOf(
                                        "page" to pageNum.toString(),
                                        "x" to String.format("%.1f", pdfX),
                                        "y" to String.format("%.1f", pdfY),
                                    ),
                                )
                                val path = res.str("path", activeVersion.root)
                                val line = res.optInt("line", 1)
                                synctexMenu = null
                                onJumpToSource(path, line)
                            } catch (e: Exception) {
                                synctexMenu = null
                                env.showSnack(e.localizedMessage ?: "SyncTeX unavailable — build here first")
                            } finally {
                                synctexBusy = false
                            }
                        }
                    },
                ) { Text("Go to source", color = p.accent) }
            },
            dismissButton = { TextButton(onClick = { synctexMenu = null }) { Text("Cancel") } },
        )
    }
}

/** The result of [block], or null when it fails. Being cancelled is not a failure. */
private suspend fun <T> attemptOrNull(block: suspend () -> T): T? =
    try {
        block()
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        null
    }
