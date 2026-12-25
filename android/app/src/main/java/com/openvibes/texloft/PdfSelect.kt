package com.openvibes.texloft

import android.app.SearchManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ResolveInfo
import android.graphics.Rect
import android.view.ActionMode
import android.view.Menu
import android.view.MenuItem
import android.view.View
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import kotlin.math.roundToInt

private val SelectInk = Color(0xFF9ADCF0)
private val HandleInk = Color(0xFF1A7FA3)

// ------------------------------------------------------------------ Where things are

/** A page in the scrolling list: its top edge and height before the zoom. */
data class PageSlot(val page: Int, val top: Float, val height: Float)

/**
 * Turns places on a page into places on the screen and back, through the scroll, the zoom (around the
 * middle) and the pan. Pages are [pageWidth] wide and start at [side].
 */
class ReaderMap(
    private val width: Float,
    private val height: Float,
    private val side: Float,
    private val pageWidth: Float,
    private val zoom: Float,
    private val pan: Offset,
    private val slots: List<PageSlot>,
    private val sizes: List<Pair<Int, Int>>,
) {
    private fun scale(page: Int) = pageWidth / sizes[page].first.coerceAtLeast(1)

    /** Null while the page is scrolled out of the list. */
    fun toScreen(at: PagePoint): Offset? {
        val slot = slots.find { it.page == at.page } ?: return null
        val s = scale(at.page)
        return Offset(
            width / 2 + (side + at.x * s - width / 2) * zoom + pan.x,
            height / 2 + (slot.top + at.y * s - height / 2) * zoom + pan.y,
        )
    }

    /** The nearest place on the nearest page. */
    fun toPage(screen: Offset): PagePoint? {
        val x = (screen.x - pan.x - width / 2) / zoom + width / 2 - side
        val y = (screen.y - pan.y - height / 2) / zoom + height / 2
        val slot = slots.minByOrNull { maxOf(it.top - y, y - it.top - it.height, 0f) } ?: return null
        val (pw, ph) = sizes[slot.page]
        val s = scale(slot.page)
        return PagePoint(slot.page, (x / s).coerceIn(0f, pw - 1f), ((y - slot.top) / s).coerceIn(0f, ph - 1f))
    }
}

/** What a finger is holding on to: the end that stays, and the word the selection grew from, if any. */
class SelectionDrag(val fixed: PagePoint, val word: PagePiece? = null)

/** The selection between what the drag holds and the finger, whole words at a time when it grew from a word. */
suspend fun PdfDoc.stretch(drag: SelectionDrag, finger: PagePoint): PdfSelection? {
    val word = drag.word ?: return between(drag.fixed, finger)
    val under = word(finger)
    val on = between(word.start, under?.stop ?: finger)
    // Before the word it grew from, the selection runs the other way round.
    return if (on != null && on.start == word.start) on else between(under?.start ?: finger, word.stop)
}

// ------------------------------------------------------------------ Drawing

/** The marked lines, laid over the page like a highlighter: the letters stay as dark as they were. */
fun DrawScope.drawSelection(piece: PagePiece, pageWidth: Int, dark: Boolean) {
    val s = size.width / pageWidth.coerceAtLeast(1)
    piece.boxes.forEach { b ->
        drawRect(
            color = if (dark) SelectInk.copy(alpha = .34f) else SelectInk,
            topLeft = Offset((b.left - .6f) * s, (b.top - .8f) * s),
            size = Size((b.width + 1.2f) * s, (b.bottom - b.top + 1.6f) * s),
            blendMode = if (dark) BlendMode.SrcOver else BlendMode.Multiply,
        )
    }
}

/** One of the two drops under a selection. [at] is the point its corner touches, on the screen. */
@Composable
fun SelectionHandle(
    start: Boolean,
    at: () -> Offset?,
    onGrab: () -> Unit,
    onMove: (Offset) -> Unit,
    onRelease: () -> Unit,
) {
    val grab by rememberUpdatedState(onGrab)
    val move by rememberUpdatedState(onMove)
    val release by rememberUpdatedState(onRelease)
    val touch = 44.dp
    Box(
        Modifier
            .offset {
                val p = at() ?: return@offset IntOffset(-10_000, -10_000)
                IntOffset((if (start) p.x - touch.toPx() else p.x).roundToInt(), p.y.roundToInt())
            }
            .size(touch)
            .semantics { contentDescription = if (start) "Start of selection" else "End of selection" }
            .pointerInput(Unit) {
                detectDragGestures(
                    onDragStart = { grab() },
                    onDragEnd = { release() },
                    onDragCancel = { release() },
                ) { change, by ->
                    change.consume()
                    move(by)
                }
            }
            .drawBehind {
                val r = 10.dp.toPx()
                val x = if (start) size.width - r else r
                drawCircle(HandleInk, r, Offset(x, r))
                drawRect(HandleInk, Offset(if (start) x else 0f, 0f), Size(r, r))
            },
    )
}

// ------------------------------------------------------------------ The menu

/** Android's own menu over selected text: copy, select all, share, search, and what other apps add, such as translating. */
class SelectionMenu(private val view: View) {
    private var mode: ActionMode? = null

    fun show(area: Rect, text: () -> String, onSelectAll: () -> Unit, onDone: () -> Unit, onProblem: (String) -> Unit) {
        hide()
        val context = view.context
        val others = context.packageManager.queryIntentActivities(processText(null), 0).filter { it.activityInfo.exported }
        fun open(intent: Intent, problem: String) {
            runCatching { context.startActivity(intent) }.onFailure { onProblem(problem) }
        }
        mode = view.startActionMode(object : ActionMode.Callback2() {
            override fun onCreateActionMode(mode: ActionMode, menu: Menu): Boolean {
                menu.add(Menu.NONE, COPY, 0, "Copy").setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS)
                menu.add(Menu.NONE, SHARE, 1, "Share").setShowAsAction(MenuItem.SHOW_AS_ACTION_IF_ROOM)
                menu.add(Menu.NONE, ALL, 2, "Select all").setShowAsAction(MenuItem.SHOW_AS_ACTION_IF_ROOM)
                menu.add(Menu.NONE, SEARCH, 3, "Web search").setShowAsAction(MenuItem.SHOW_AS_ACTION_IF_ROOM)
                others.forEachIndexed { i, app ->
                    menu.add(Menu.NONE, OTHERS + i, 10 + i, app.loadLabel(context.packageManager))
                        .setShowAsAction(MenuItem.SHOW_AS_ACTION_NEVER)
                }
                return true
            }

            override fun onPrepareActionMode(mode: ActionMode, menu: Menu) = false

            override fun onActionItemClicked(mode: ActionMode, item: MenuItem): Boolean {
                when (item.itemId) {
                    ALL -> return true.also { onSelectAll() }
                    COPY -> runCatching {
                        context.getSystemService(ClipboardManager::class.java)
                            .setPrimaryClip(ClipData.newPlainText("Text from a PDF", text()))
                    }.onFailure { onProblem("That is too much text to copy at once") }
                    SHARE -> open(
                        Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text()), null),
                        "Couldn't share this text",
                    )
                    SEARCH -> open(
                        Intent(Intent.ACTION_WEB_SEARCH).putExtra(SearchManager.QUERY, text().replace('\n', ' ').take(1000)),
                        "No app on this phone can search the web",
                    )
                    else -> others.getOrNull(item.itemId - OTHERS)?.let { open(processText(it).putExtra(Intent.EXTRA_PROCESS_TEXT, text()), "Couldn't open that app") }
                }
                onDone()
                return true
            }

            override fun onDestroyActionMode(ended: ActionMode) {
                if (mode === ended) mode = null
            }

            override fun onGetContentRect(mode: ActionMode, view: View, out: Rect) = out.set(area)
        }, ActionMode.TYPE_FLOATING)
    }

    fun hide() {
        mode?.finish()
        mode = null
    }

    private fun processText(app: ResolveInfo?) = Intent(Intent.ACTION_PROCESS_TEXT).setType("text/plain").apply {
        if (app != null) {
            setClassName(app.activityInfo.packageName, app.activityInfo.name)
            putExtra(Intent.EXTRA_PROCESS_TEXT_READONLY, true)
        }
    }

    private companion object {
        const val COPY = 1
        const val SHARE = 2
        const val ALL = 3
        const val SEARCH = 4
        const val OTHERS = 100
    }
}
