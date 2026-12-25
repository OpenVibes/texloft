package com.openvibes.texloft

import android.graphics.Bitmap
import android.graphics.Color as AndroidColor
import android.graphics.Point
import android.graphics.pdf.PdfRenderer
import android.graphics.pdf.PdfRendererPreV
import android.graphics.pdf.RenderParams
import android.graphics.pdf.models.selection.PageSelection
import android.graphics.pdf.models.selection.SelectionBoundary
import android.os.Build
import android.os.ParcelFileDescriptor
import android.os.ext.SdkExtensions
import androidx.annotation.RequiresApi
import java.io.File
import kotlin.math.abs
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

// ------------------------------------------------------------------ Selected text

/** A line of selected text on its page, in page points (72 to an inch, from the top left corner). */
data class TextBox(val left: Float, val top: Float, val right: Float, val bottom: Float) {
    val width: Float get() = right - left
}

/** A place on a page. */
data class PagePoint(val page: Int, val x: Float, val y: Float)

/** The selected part of one page: its text, a box for each line, and the points where it starts and stops. */
data class PagePiece(val text: String, val boxes: List<TextBox>, val start: PagePoint, val stop: PagePoint)

/** A selection, which can run over several pages. */
class PdfSelection(val pieces: List<PagePiece>) {
    val start: PagePoint get() = pieces.first().start
    val stop: PagePoint get() = pieces.last().stop
    private val byPage = pieces.associateBy { it.start.page }

    fun on(page: Int): PagePiece? = byPage[page]

    /** The text as you'd paste it: lines run on, paragraphs stay apart. */
    val text: String by lazy {
        val page = pieces.joinToString("\n") { it.text }
        pieces.joinToString("\n") { flowText(it.text, it.boxes, page) }.trim()
    }

    override fun equals(other: Any?) = other is PdfSelection && other.pieces == pieces
    override fun hashCode() = pieces.hashCode()
}

private val LineBreak = Regex("\r\n|\r|\n")
private val WordEnd = Regex("[\\p{L}\\p{M}]+-$")
private val WordStart = Regex("^[\\p{Ll}\\p{M}]+")

/**
 * Text taken from a page comes with a break after every printed line. This joins the lines of a paragraph
 * again and keeps the breaks that mean something: after a heading, the last line of a paragraph, a table row.
 * A line that stops well short of its column is taken as such an end. A word split over two lines is made
 * whole, unless the same word stands somewhere else in [around] with its hyphen.
 */
fun flowText(raw: String, boxes: List<TextBox>, around: String = raw): String {
    val lines = raw.split(LineBreak).toMutableList()
    while (lines.size > 1 && lines.last().isBlank()) lines.removeAt(lines.lastIndex)
    if (lines.size < 2) return raw.trim()
    val known = boxes.size == lines.size
    val out = StringBuilder(lines[0].trimEnd())
    for (i in 1 until lines.size) {
        val next = lines[i].trim()
        if (next.isEmpty()) continue
        val split = WordEnd.find(out)
        val rest = WordStart.find(next)
        when {
            known && endsShort(boxes, i - 1) -> out.append('\n')
            split != null && rest != null -> {
                val kept = split.value + rest.value
                if (!around.contains(kept, ignoreCase = true)) out.setLength(out.length - 1)
            }
            out.endsWith("-") || out.endsWith("–") || out.endsWith("—") -> Unit
            else -> out.append(' ')
        }
        out.append(next)
    }
    return out.toString()
}

/** Whether line [i] stops clearly before the right edge of the lines around it in the same column. */
private fun endsShort(boxes: List<TextBox>, i: Int): Boolean {
    val line = boxes[i]
    val near = (maxOf(0, i - 3)..minOf(boxes.lastIndex, i + 3)).map { boxes[it] }
        .filter { it.left < line.right && it.right > line.left && abs(it.top - line.top) < 90f }
    val right = near.maxOf { it.right }
    val left = near.minOf { it.left }
    return right - line.right > maxOf(14f, (right - left) * .12f)
}

// ------------------------------------------------------------------ The open file

/**
 * An open PDF. Android draws only one page at a time and must not be closed while it does, so all work
 * waits its turn here. Reading text needs Android 15, or 12 and newer with Google's system updates.
 */
class PdfDoc private constructor(private val pages: PdfPages) {
    private val turn = Mutex()
    private var closed = false

    val pageCount: Int = pages.count
    val pageSizes: List<Pair<Int, Int>> = (0 until pageCount).map(pages::size)
    val hasText: Boolean get() = pages.hasText

    /** Page [index] on white, [widthPx] wide, with no side longer than [maxPx]. */
    suspend fun render(index: Int, widthPx: Int, maxPx: Int = 3600): Bitmap? = withContext(Dispatchers.IO) {
        if (index !in 0 until pageCount) return@withContext null
        val (pw, ph) = pageSizes[index]
        val aspect = ph.coerceAtLeast(1).toFloat() / pw.coerceAtLeast(1)
        val w = widthPx.coerceIn(240, if (aspect > 1f) (maxPx / aspect).toInt().coerceAtLeast(240) else maxPx)
        turn.withLock {
            if (closed) return@withLock null
            Bitmap.createBitmap(w, (w * aspect).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888).also {
                it.eraseColor(AndroidColor.WHITE)
                pages.draw(index, it)
            }
        }
    }

    /** The word at a place, or null where there is no text. */
    suspend fun word(at: PagePoint): PdfSelection? = piece(at.page, at, at)?.let { PdfSelection(listOf(it)) }

    /** Everything between two places, in reading order, whichever comes first. */
    suspend fun between(a: PagePoint, b: PagePoint): PdfSelection? {
        if (a.page == b.page) return piece(a.page, a, b)?.let { PdfSelection(listOf(it)) }
        val (first, last) = if (a.page < b.page) a to b else b to a
        val found = (first.page..last.page).mapNotNull { page ->
            piece(page, first.takeIf { it.page == page }, last.takeIf { it.page == page })
        }
        return if (found.isEmpty()) null else PdfSelection(found)
    }

    suspend fun all(): PdfSelection? =
        (0 until pageCount).mapNotNull { piece(it, null, null) }.ifEmpty { null }?.let(::PdfSelection)

    /** Text of one page from [a] to [b]; null stands for the start or the end of the page. */
    private suspend fun piece(page: Int, a: PagePoint?, b: PagePoint?): PagePiece? = withContext(Dispatchers.IO) {
        turn.withLock { if (closed || !hasText || page !in 0 until pageCount) null else pages.text(page, a, b) }
    }

    /** Closes the file once the page being drawn is done. */
    fun close() {
        CoroutineScope(Dispatchers.IO).launch {
            turn.withLock {
                if (!closed) {
                    closed = true
                    runCatching { pages.close() }
                }
            }
        }
    }

    companion object {
        /** Whether this phone can read the text of a PDF. */
        val canReadText: Boolean
            get() = Build.VERSION.SDK_INT >= 35 || hasUpdatedReader

        private val hasUpdatedReader: Boolean
            get() = Build.VERSION.SDK_INT in 31..34 &&
                SdkExtensions.getExtensionVersion(Build.VERSION_CODES.S) >= 13

        // Not cancelled half way, so that an opened file always reaches the caller, who closes it.
        suspend fun open(file: File): PdfDoc = withContext(Dispatchers.IO + NonCancellable) {
            val fd = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
            try {
                PdfDoc(if (hasUpdatedReader) UpdatedPages(fd) else SystemPages(fd))
            } catch (e: Throwable) {
                runCatching { fd.close() }
                throw e
            }
        }
    }
}

private interface PdfPages {
    val count: Int
    val hasText: Boolean
    fun size(index: Int): Pair<Int, Int>
    fun draw(index: Int, onto: Bitmap)
    fun text(index: Int, a: PagePoint?, b: PagePoint?): PagePiece?
    fun close()
}

/** The renderer every Android has. It can also read text from Android 15 on. */
private class SystemPages(fd: ParcelFileDescriptor) : PdfPages {
    private val pdf = PdfRenderer(fd)
    override val count = pdf.pageCount
    override val hasText = Build.VERSION.SDK_INT >= 35
    override fun size(index: Int) = pdf.openPage(index).use { it.width to it.height }
    override fun draw(index: Int, onto: Bitmap) =
        pdf.openPage(index).use { it.render(onto, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY) }

    override fun text(index: Int, a: PagePoint?, b: PagePoint?): PagePiece? {
        if (Build.VERSION.SDK_INT < 35) return null
        return pdf.openPage(index).use { PdfText.piece(index, it.selectContent(PdfText.edge(a, 0), PdfText.edge(b, PdfText.LAST))) }
    }

    override fun close() = pdf.close()
}

/** The same reader for Android 12 to 14, where it arrives with system updates. */
@RequiresApi(31)
@android.annotation.SuppressLint("NewApi")
private class UpdatedPages(fd: ParcelFileDescriptor) : PdfPages {
    private val pdf = PdfRendererPreV(fd)
    override val count = pdf.pageCount
    override val hasText = true
    override fun size(index: Int) = pdf.openPage(index).use { it.width to it.height }
    override fun draw(index: Int, onto: Bitmap) = pdf.openPage(index).use {
        it.render(onto, null, null, RenderParams.Builder(RenderParams.RENDER_MODE_FOR_DISPLAY).build())
    }

    override fun text(index: Int, a: PagePoint?, b: PagePoint?): PagePiece? =
        pdf.openPage(index).use { PdfText.piece(index, it.selectContent(PdfText.edge(a, 0), PdfText.edge(b, PdfText.LAST))) }

    override fun close() = pdf.close()
}

@android.annotation.SuppressLint("NewApi")
private object PdfText {
    /** Further than the last letter of any page: Android stops at the end. */
    const val LAST = 9_999_999

    fun edge(at: PagePoint?, index: Int): SelectionBoundary =
        if (at == null) SelectionBoundary(index)
        else SelectionBoundary(Point(Math.round(at.x).coerceAtLeast(0), Math.round(at.y).coerceAtLeast(0)))

    fun piece(page: Int, found: PageSelection?): PagePiece? {
        found ?: return null
        val parts = found.selectedTextContents
        val text = parts.joinToString("") { it.text }
        val boxes = parts.flatMap { it.bounds }.map { TextBox(it.left, it.top, it.right, it.bottom) }
        if (text.isBlank() || boxes.isEmpty()) return null
        fun place(edge: SelectionBoundary, x: Float, y: Float) =
            edge.point?.let { PagePoint(page, it.x.toFloat(), it.y.toFloat()) } ?: PagePoint(page, x, y)
        val first = boxes.first()
        val last = boxes.last()
        return PagePiece(
            text, boxes,
            place(found.start, first.left, (first.top + first.bottom) / 2),
            place(found.stop, last.right, (last.top + last.bottom) / 2),
        )
    }
}
