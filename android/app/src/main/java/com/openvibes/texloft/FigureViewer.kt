package com.openvibes.texloft

import android.graphics.Bitmap
import android.os.Build
import android.view.ViewGroup
import android.view.WindowManager
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.isSpecified
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import coil.compose.AsyncImagePainter
import coil.compose.rememberAsyncImagePainter
import coil.request.ImageRequest
import java.io.File
import kotlinx.coroutines.CancellationException

/** What the viewer shows: a PDF, a picture's file, or only the server's small preview. */
private sealed interface Shown {
    data class Pdf(val doc: PdfDoc) : Shown
    data class Picture(val data: Any, val small: Boolean = false) : Shown
}

/**
 * A figure over the whole screen, on white like the page it belongs to: many plots are dark ink on nothing,
 * which can't be seen on a dark screen. A tap hides the bars, a double tap fills the screen.
 */
@Composable
fun FigureViewer(
    versionId: Int,
    file: VersionFile,
    onJumpSource: (() -> Unit)?,
    onDismiss: () -> Unit,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current

    var shown by remember { mutableStateOf<Shown?>(null) }
    var problem by remember { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    var bars by remember { mutableStateOf(true) }
    var page by remember { mutableIntStateOf(0) }

    LaunchedEffect(versionId, file.path, file.sha, attempt) {
        problem = ""
        val cache = env.store.offline.cache
        val key = file.sha?.let { "figure:$it" }
        suspend fun download(): File =
            cache.put(key ?: "figure:latest", env.api.getBytes("versions/$versionId/raw", mapOf("path" to file.path)))

        suspend fun open(from: File): Shown =
            if (file.mime == "application/pdf" || file.path.endsWith(".pdf", ignoreCase = true)) Shown.Pdf(PdfDoc.open(from))
            else Shown.Picture(from)
        try {
            val kept = key?.let(cache::getFile)
            shown = if (kept != null) {
                try {
                    open(kept)
                } catch (e: java.io.IOException) {
                    open(download())        // a copy cut short while it was saved
                }
            } else open(download())
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            val small = env.api.resolveUrl(file.thumbUrl)
            if (small != null) shown = Shown.Picture(small, small = true)
            problem = e.localizedMessage ?: "Couldn't open this figure"
        }
    }
    DisposableEffect(Unit) { onDispose { (shown as? Shown.Pdf)?.doc?.close() } }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false),
    ) {
        val view = LocalView.current
        val window = (view.parent as? DialogWindowProvider)?.window
        LaunchedEffect(window) {
            window ?: return@LaunchedEffect
            // Over the whole screen, the camera cutout and the system bars included.
            window.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            window.attributes = window.attributes.apply {
                if (Build.VERSION.SDK_INT >= 30) {
                    layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                    fitInsetsTypes = 0
                } else {
                    layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
                }
            }
        }
        LaunchedEffect(window, bars) {
            window ?: return@LaunchedEffect
            WindowCompat.getInsetsController(window, view).apply {
                isAppearanceLightStatusBars = !p.isDark
                isAppearanceLightNavigationBars = !p.isDark
                systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                if (bars) show(WindowInsetsCompat.Type.systemBars()) else hide(WindowInsetsCompat.Type.systemBars())
            }
        }

        Box(Modifier.fillMaxSize().background(p.ground), contentAlignment = Alignment.Center) {
            when (val s = shown) {
                is Shown.Pdf -> key(page) { PdfFigure(s.doc, page, file.path) { bars = !bars } }
                is Shown.Picture -> PictureFigure(
                    s.data, file.path,
                    onTap = { bars = !bars },
                    onProblem = { if (problem.isEmpty()) problem = it },
                )
                null -> if (problem.isEmpty()) CircularProgressIndicator(color = p.accent)
            }

            if (problem.isNotEmpty()) {
                val small = (shown as? Shown.Picture)?.small == true
                Box(Modifier.align(if (small) Alignment.BottomCenter else Alignment.Center).navigationBarsPadding().padding(16.dp)) {
                    ErrorBanner(if (small) "Only a small preview: $problem" else problem, onRetry = { attempt++ })
                }
            }

            if (bars) Row(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .background(p.panel.copy(alpha = 0.92f))
                    .statusBarsPadding()
                    .padding(horizontal = 10.dp, vertical = 8.dp),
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
                if (onJumpSource != null) TextButton(onClick = onJumpSource) { Text("Source", color = p.accent) }
            }

            val pages = (shown as? Shown.Pdf)?.doc?.pageCount ?: 1
            if (bars && pages > 1) Row(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .navigationBarsPadding()
                    .padding(bottom = 14.dp)
                    .clip(CardShape)
                    .background(p.panel.copy(alpha = 0.95f)),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = { page-- }, enabled = page > 0) { Icon(Icons.Outlined.ChevronLeft, "Previous page", tint = if (page > 0) p.accent else p.muted) }
                Text("Page ${page + 1} / $pages", style = MaterialTheme.typography.labelLarge, color = p.ink)
                IconButton(onClick = { page++ }, enabled = page < pages - 1) { Icon(Icons.Outlined.ChevronRight, "Next page", tint = if (page < pages - 1) p.accent else p.muted) }
            }
        }
    }
}

@Composable
private fun PdfFigure(doc: PdfDoc, page: Int, name: String, onTap: () -> Unit) {
    val p = LocalPalette.current
    val (w, h) = doc.pageSizes[page]
    Zoomable(w.toFloat() / h.coerceAtLeast(1), onTap) { widthPx, zoom ->
        // Drawn again, sharper, as you zoom in.
        val sharpness = if (zoom > 3f) 4f else if (zoom > 1.4f) 2.5f else 1.2f
        var bitmap by remember { mutableStateOf<Bitmap?>(null) }
        LaunchedEffect(widthPx, sharpness) { doc.render(page, (widthPx * sharpness).toInt(), maxPx = 4000)?.let { bitmap = it } }
        val drawn = bitmap
        if (drawn != null) Image(drawn.asImageBitmap(), name, Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds)
        else CircularProgressIndicator(Modifier.align(Alignment.Center).size(24.dp), color = p.accent, strokeWidth = 2.dp)
    }
}

@Composable
private fun PictureFigure(data: Any, name: String, onTap: () -> Unit, onProblem: (String) -> Unit) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val request = remember(data) { (if (data is String) picture(context, data) else ImageRequest.Builder(context).data(data)).size(3000).build() }
    val painter = rememberAsyncImagePainter(request, imageLoader = env.images)
    when (val state = painter.state) {
        is AsyncImagePainter.State.Success -> {
            val size = state.painter.intrinsicSize
            val aspect = if (size.isSpecified && size.width > 0 && size.height > 0) size.width / size.height else 1f
            Zoomable(aspect, onTap) { _, _ ->
                Image(painter as Painter, name, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            }
        }
        is AsyncImagePainter.State.Error -> LaunchedEffect(data) { onProblem("This kind of picture can't be shown on a phone") }
        else -> CircularProgressIndicator(color = p.accent)
    }
}

/** Content on white that fits the screen, and can be pinched, dragged and double tapped. */
@Composable
private fun Zoomable(aspect: Float, onTap: () -> Unit, content: @Composable BoxScope.(widthPx: Float, zoom: Float) -> Unit) {
    var zoom by remember { mutableFloatStateOf(1f) }
    var pan by remember { mutableStateOf(Offset.Zero) }
    BoxWithConstraints(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        val w = constraints.maxWidth.toFloat()
        val h = constraints.maxHeight.toFloat()
        val fitW = minOf(w, h * aspect)
        val fitH = fitW / aspect
        val fill = maxOf(w / fitW, h / fitH, 2f).coerceAtMost(6f)

        fun move(to: Float, around: Offset, by: Offset) {
            val next = to.coerceIn(1f, 8f)
            val from = around - Offset(w / 2, h / 2)
            val moved = from - (from - pan) * (next / zoom) + by
            val x = maxOf(0f, (fitW * next - w) / 2)
            val y = maxOf(0f, (fitH * next - h) / 2)
            zoom = next
            pan = Offset(moved.x.coerceIn(-x, x), moved.y.coerceIn(-y, y))
        }
        Box(
            Modifier
                .fillMaxSize()
                .pointerInput(aspect, w, h) {
                    awaitEachGesture {
                        awaitFirstDown(requireUnconsumed = false)
                        do {
                            val event = awaitPointerEvent()
                            if (event.changes.count { it.pressed } > 1 || zoom > 1f) {
                                move(zoom * event.calculateZoom(), event.calculateCentroid(useCurrent = false).takeIf { it.isSpecified } ?: Offset(w / 2, h / 2), event.calculatePan())
                                event.changes.forEach { if (it.positionChanged()) it.consume() }
                            }
                        } while (event.changes.any { it.pressed })
                    }
                }
                .pointerInput(aspect, w, h) {
                    detectTapGestures(
                        onTap = { onTap() },
                        onDoubleTap = { at -> if (zoom > 1.1f) move(1f, at, Offset.Zero) else move(fill, at, Offset.Zero) },
                    )
                },
        )
        val density = androidx.compose.ui.platform.LocalDensity.current
        Box(
            Modifier
                .size(with(density) { fitW.toDp() }, with(density) { fitH.toDp() })
                .graphicsLayer(scaleX = zoom, scaleY = zoom, translationX = pan.x, translationY = pan.y)
                .background(Color.White),
        ) { content(fitW, zoom) }
    }
}
