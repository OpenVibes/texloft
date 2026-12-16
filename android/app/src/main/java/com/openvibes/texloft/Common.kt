package com.openvibes.texloft

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import coil.request.ImageRequest
import androidx.compose.ui.platform.LocalContext

val CardRadius = 8.dp
val CardShape = RoundedCornerShape(CardRadius)

@Composable
fun Panel(
    modifier: Modifier = Modifier,
    alt: Boolean = false,
    onClick: (() -> Unit)? = null,
    padding: Dp = 14.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    val p = LocalPalette.current
    val base = modifier
        .fillMaxWidth()
        .clip(CardShape)
        .background(if (alt) p.panelAlt else p.panel)
        .border(1.dp, p.line, CardShape)
        .let { if (onClick != null) it.clickable(onClick = onClick) else it }
    Column(
        modifier = base.padding(padding),
        verticalArrangement = Arrangement.spacedBy(8.dp),
        content = content,
    )
}

@Composable
fun SerifHeading(text: String, modifier: Modifier = Modifier, maxLines: Int = 2) {
    val p = LocalPalette.current
    Text(
        text = text,
        modifier = modifier,
        style = MaterialTheme.typography.headlineSmall,
        color = p.ink,
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
fun SectionLabel(text: String, modifier: Modifier = Modifier) {
    val p = LocalPalette.current
    Text(
        text = text.uppercase(),
        modifier = modifier,
        style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.8.sp),
        color = p.muted,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
fun MutedText(text: String, modifier: Modifier = Modifier, maxLines: Int = 3) {
    val p = LocalPalette.current
    Text(
        text = text,
        modifier = modifier,
        style = MaterialTheme.typography.bodySmall,
        color = p.muted,
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
fun StatusPill(
    text: String,
    color: Color,
    modifier: Modifier = Modifier,
) {
    val p = LocalPalette.current
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(4.dp))
            .background(color.copy(alpha = if (p.isDark) 0.16f else 0.12f))
            .border(1.dp, color.copy(alpha = 0.4f), RoundedCornerShape(4.dp))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall,
            color = color,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun PdfBadge(pdfState: String, modifier: Modifier = Modifier) {
    val p = LocalPalette.current
    val (label, col) = when (pdfState) {
        "fresh" -> "PDF fresh" to p.success
        "stale" -> "PDF stale" to p.warning
        "building" -> "Building…" to p.accent
        "failed" -> "Build failed" to p.error
        else -> "No PDF" to p.muted
    }
    StatusPill(label, col, modifier)
}

@Composable
fun OfflineQuietBanner(text: String = "Offline — showing saved library and documents") {
    val p = LocalPalette.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(p.panelAlt)
            .border(1.dp, p.line)
            .padding(horizontal = 14.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Icon(Icons.Outlined.CloudOff, contentDescription = null, tint = p.muted, modifier = Modifier.size(16.dp))
        Text(
            text = text,
            style = MaterialTheme.typography.bodySmall,
            color = p.muted,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun ErrorBanner(message: String, onRetry: (() -> Unit)? = null) {
    if (message.isBlank()) return
    val p = LocalPalette.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(CardShape)
            .background(p.error.copy(alpha = 0.12f))
            .border(1.dp, p.error.copy(alpha = 0.45f), CardShape)
            .padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Icon(Icons.Outlined.ErrorOutline, contentDescription = null, tint = p.error, modifier = Modifier.size(18.dp))
        Text(
            text = message,
            style = MaterialTheme.typography.bodySmall,
            color = p.ink,
            modifier = Modifier.weight(1f),
        )
        if (onRetry != null) {
            TextButton(onClick = onRetry, contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp)) {
                Text("Retry", color = p.accent)
            }
        }
    }
}

@Composable
fun EmptyBox(title: String, detail: String, actionLabel: String? = null, onAction: (() -> Unit)? = null) {
    val p = LocalPalette.current
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(CardShape)
            .background(p.panel)
            .border(1.dp, p.line, CardShape)
            .padding(20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(title, style = MaterialTheme.typography.titleMedium, color = p.ink)
        Text(detail, style = MaterialTheme.typography.bodySmall, color = p.muted)
        if (actionLabel != null && onAction != null) {
            Spacer(Modifier.height(6.dp))
            OutlinedButton(onClick = onAction, border = BorderStroke(1.dp, p.line), shape = CardShape) {
                Text(actionLabel, color = p.accent)
            }
        }
    }
}

/**
 * Texloft's signature **Stack**: real first page in warm paper with older versions
 * peeking out as sheets behind it. Flat, 8 dp radii, hairlines, no gradients/glows.
 */
@Composable
fun DocumentStackCover(
    title: String,
    coverUrl: String?,
    versionsCount: Int,
    modifier: Modifier = Modifier,
    aspectRatio: Float = 0.77f,
) {
    val p = LocalPalette.current
    val env = LocalEnv.current
    val context = LocalContext.current
    val sheets = (versionsCount - 1).coerceIn(0, 2)
    val sheetStep = 5.dp

    Box(modifier = modifier.aspectRatio(aspectRatio)) {
        // Back-most sheet (3rd layer)
        if (sheets >= 2) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(start = sheetStep * 2, bottom = sheetStep * 2)
                    .clip(CardShape)
                    .background(p.sheetBack1)
                    .border(1.dp, p.ground, CardShape)
            )
        }
        // Middle sheet (2nd layer)
        if (sheets >= 1) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(
                        start = sheetStep,
                        top = if (sheets >= 2) sheetStep else 0.dp,
                        end = if (sheets >= 2) sheetStep else 0.dp,
                        bottom = sheetStep,
                    )
                    .clip(CardShape)
                    .background(p.sheetBack2)
                    .border(1.dp, p.ground, CardShape)
            )
        }
        // Front sheet: paper page with real rendered cover or typographic placeholder
        val frontPadTop = sheetStep * sheets
        val frontPadEnd = sheetStep * sheets
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(top = frontPadTop, end = frontPadEnd)
                .clip(CardShape)
                .background(p.paper)
                .border(1.dp, p.line, CardShape),
        ) {
            val resolved = env.api.resolveUrl(coverUrl)
            if (resolved != null) {
                AsyncImage(
                    model = picture(context, resolved)
                        .crossfade(true)
                        .build(),
                    imageLoader = env.images,
                    contentDescription = title,
                    // A slide is wider than the sheet: show all of it, at the top, like a page.
                    contentScale = ContentScale.FillWidth,
                    alignment = Alignment.TopCenter,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                // Clean typographic paper cover fallback
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(10.dp),
                    verticalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Box(Modifier.width(24.dp).height(2.dp).background(p.accent))
                        Text(
                            text = title,
                            style = MaterialTheme.typography.titleSmall.copy(
                                fontFamily = SerifFont,
                                fontWeight = FontWeight.SemiBold,
                            ),
                            color = p.paperInk,
                            maxLines = 4,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Box(Modifier.fillMaxWidth(0.85f).height(2.dp).background(p.paperInk.copy(alpha = 0.16f)))
                        Box(Modifier.fillMaxWidth(0.70f).height(2.dp).background(p.paperInk.copy(alpha = 0.16f)))
                        Box(Modifier.fillMaxWidth(0.55f).height(2.dp).background(p.paperInk.copy(alpha = 0.16f)))
                    }
                }
            }
        }
    }
}

@Composable
fun InlineWordDiff(spans: List<DiffSpan>, modifier: Modifier = Modifier) {
    val p = LocalPalette.current
    val annotated = androidx.compose.ui.text.buildAnnotatedString {
        for (s in spans) {
            val start = length
            append(s.text)
            val end = length
            when (s.type) {
                "add" -> addStyle(
                    androidx.compose.ui.text.SpanStyle(
                        background = p.success.copy(alpha = if (p.isDark) 0.28f else 0.25f),
                        color = p.ink,
                    ),
                    start,
                    end,
                )
                "del" -> addStyle(
                    androidx.compose.ui.text.SpanStyle(
                        background = p.error.copy(alpha = if (p.isDark) 0.28f else 0.24f),
                        color = p.ink,
                        textDecoration = androidx.compose.ui.text.style.TextDecoration.LineThrough,
                    ),
                    start,
                    end,
                )
            }
        }
    }
    Text(
        text = annotated,
        modifier = modifier,
        style = MaterialTheme.typography.bodySmall.copy(fontFamily = MonoFont),
        color = p.ink,
    )
}

/** "1 error", "3 errors". */
/**
 * A picture from the server. Its address is signed and the signature changes, so on disk it is kept
 * under the part that names the content: covers stay visible offline.
 */
fun picture(context: android.content.Context, url: String?): ImageRequest.Builder =
    ImageRequest.Builder(context).data(url).apply {
        if (url != null && "v=" in url && "exp=" in url) diskCacheKey(url.substringBefore("exp=").trimEnd('&', '?'))
    }

fun count(n: Int, word: String) = "$n $word${if (n == 1) "" else "s"}"

/** "2 errors, 1 warning", leaving out whichever is zero. */
fun problemWords(errors: Int, warnings: Int): String =
    listOfNotNull(
        count(errors, "error").takeIf { errors > 0 },
        count(warnings, "warning").takeIf { warnings > 0 },
    ).joinToString(", ").ifEmpty { "No problems" }

private val RuleLine = Regex("applying rule '(\\w+)")
private val PageMark = Regex("\\[(\\d{1,4})(?=[\\]\\s{<])")

/** What a running build is doing, in words, read from TeX's own output. */
fun buildStep(log: String?): String {
    val text = log.orEmpty()
    val rule = RuleLine.findAll(text).lastOrNull()
    if (rule != null && rule.groupValues[1] in setOf("bibtex", "biber")) return "Sorting the references"
    if (rule != null && rule.groupValues[1] == "makeindex") return "Making the index"
    val page = PageMark.findAll(text, rule?.range?.last ?: 0).lastOrNull()?.groupValues?.get(1)?.toIntOrNull()
    return if (page != null && page > 0) "Setting page $page" else "Loading packages"
}
