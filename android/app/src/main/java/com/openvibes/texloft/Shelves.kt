package com.openvibes.texloft

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage

private val SheetShape = RoundedCornerShape(topStart = 2.dp, topEnd = 2.dp)
private val PlateShape = RoundedCornerShape(3.dp)
private val Settle = CubicBezierEasing(.16f, 1f, .3f, 1f)

/** What paper darkens towards, in either theme. */
private val Night = Color(0xFF0B0E11)

private val StandHeight = 60.dp
private val PlateHeight = 34.dp

/** The front edge of a board: things stand on its top line, name plates sit on its face. */
@Composable
fun Modifier.board(top: Dp = 0.dp, height: Dp): Modifier {
    val p = LocalPalette.current
    return drawBehind {
        val y = top.toPx()
        val h = height.toPx()
        drawRect(p.board, Offset(0f, y), Size(size.width, h))
        drawRect(p.boardTop, Offset(0f, y), Size(size.width, 1.dp.toPx()))
        drawRect(
            Brush.verticalGradient(listOf(p.boardShade, p.boardShade.copy(alpha = 0f)), y + h, y + h + 10.dp.toPx()),
            Offset(0f, y + h), Size(size.width, 10.dp.toPx()),
        )
    }
}

@Composable
private fun NamePlate(text: String, lit: Boolean, modifier: Modifier = Modifier) {
    val p = LocalPalette.current
    Text(
        text = text,
        modifier = modifier
            .clip(PlateShape)
            .then(if (lit) Modifier.background(p.paper) else Modifier)
            .padding(horizontal = 9.dp, vertical = 4.dp),
        style = MaterialTheme.typography.labelLarge.copy(
            fontSize = 13.sp,
            lineHeight = 16.sp,
            fontWeight = if (lit) FontWeight.SemiBold else FontWeight.Medium,
        ),
        color = if (lit) p.paperInk else p.muted,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
}

/** The shelves to pick from: one long board, each shelf's papers standing on it above its name. */
@Composable
fun ShelfBar(
    shelves: List<Shelf>,
    selected: Int?,
    allCovers: List<String>,
    allCount: Int,
    onPick: (Int?) -> Unit,
    onNew: () -> Unit,
) {
    val state = rememberLazyListState()
    LaunchedEffect(selected, shelves.size) {
        val at = if (selected == null) 0 else shelves.indexOfFirst { it.id == selected } + 1
        val shown = state.layoutInfo.visibleItemsInfo.find { it.index == at }
        val inView = shown != null && shown.offset >= 0 && shown.offset + shown.size <= state.layoutInfo.viewportEndOffset
        if (!inView) state.scrollToItem(at.coerceAtLeast(0))
    }
    LazyRow(
        state = state,
        modifier = Modifier.fillMaxWidth().board(StandHeight, PlateHeight),
        contentPadding = PaddingValues(horizontal = 6.dp),
    ) {
        item(key = "all") { ShelfTab("All documents", allCount, allCovers, selected == null) { onPick(null) } }
        itemsIndexed(shelves, key = { _, s -> s.id }) { _, s ->
            ShelfTab(s.name, s.projects, s.covers, selected == s.id) { onPick(s.id) }
        }
        item(key = "new") { NewShelfTab(onNew) }
    }
}

@Composable
private fun ShelfTab(name: String, count: Int, covers: List<String>, on: Boolean, onClick: () -> Unit) {
    val p = LocalPalette.current
    val env = LocalEnv.current
    val context = LocalContext.current
    val away by animateFloatAsState(if (on) 0f else if (p.isDark) .42f else .08f, tween(200), label = "away")
    Column(
        modifier = Modifier
            .widthIn(min = 106.dp, max = 190.dp)
            .clickable(remember { MutableInteractionSource() }, indication = null, role = Role.Tab, onClick = onClick)
            .semantics {
                this.selected = on
                contentDescription = "$name, ${count(count, "document")}"
            },
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Row(
            modifier = Modifier.height(StandHeight),
            horizontalArrangement = Arrangement.spacedBy((-11).dp),
            verticalAlignment = Alignment.Bottom,
        ) {
            repeat(count.coerceAtMost(3)) { i ->
                Box(
                    Modifier
                        .size(34.dp, listOf(45, 48, 43)[i].dp)
                        .drawWithContent {
                            drawContent()
                            drawRect(Night.copy(alpha = away))
                            drawRect(p.shadow, size = Size(1.dp.toPx(), size.height))
                        }
                        .background(p.paper, SheetShape),
                ) {
                    env.api.resolveUrl(covers.getOrNull(i))?.let { url ->
                        AsyncImage(
                            model = picture(context, url).build(),
                            imageLoader = env.images,
                            contentDescription = null,
                            contentScale = ContentScale.Crop,
                            alignment = Alignment.TopCenter,
                            modifier = Modifier.fillMaxSize().clip(SheetShape),
                        )
                    }
                }
            }
        }
        Box(Modifier.height(PlateHeight).padding(horizontal = 5.dp), contentAlignment = Alignment.Center) {
            NamePlate(name, on)
        }
    }
}

@Composable
private fun NewShelfTab(onClick: () -> Unit) {
    val p = LocalPalette.current
    Column(
        modifier = Modifier
            .width(106.dp)
            .clickable(remember { MutableInteractionSource() }, indication = null, role = Role.Button, onClick = onClick),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Box(Modifier.height(StandHeight), contentAlignment = Alignment.BottomCenter) {
            Box(
                Modifier.size(34.dp, 45.dp).border(1.dp, p.boardTop, SheetShape),
                contentAlignment = Alignment.Center,
            ) { Icon(Icons.Outlined.Add, null, Modifier.size(16.dp), tint = p.muted) }
        }
        Box(Modifier.height(PlateHeight), contentAlignment = Alignment.Center) { NamePlate("New shelf", false) }
    }
}

/** A first page, or the title on blank paper when there is no PDF. */
@Composable
fun PageFace(title: String, coverUrl: String?, modifier: Modifier = Modifier, foot: String? = null, small: Boolean = false) {
    val p = LocalPalette.current
    val env = LocalEnv.current
    val context = LocalContext.current
    val resolved = env.api.resolveUrl(coverUrl)
    Box(modifier.background(p.paper).then(if (p.isDark) Modifier else Modifier.border(.7.dp, p.boardLine, SheetShape))) {
        if (resolved != null) {
            AsyncImage(
                model = picture(context, resolved).crossfade(true).build(),
                imageLoader = env.images,
                contentDescription = null,
                // A slide is wider than the sheet: show all of it, at the top, like a page.
                contentScale = ContentScale.FillWidth,
                alignment = Alignment.TopCenter,
                modifier = Modifier.fillMaxSize(),
            )
        } else {
            val pad = if (small) 9.dp else 13.dp
            Column(Modifier.fillMaxSize().padding(pad), verticalArrangement = Arrangement.spacedBy(if (small) 6.dp else 8.dp)) {
                Box(Modifier.width(24.dp).height(2.dp).background(p.paperInk.copy(alpha = .22f)))
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleSmall.copy(
                        fontFamily = SerifFont,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = if (small) 11.sp else 14.sp,
                        lineHeight = if (small) 14.sp else 18.sp,
                    ),
                    color = p.paperInk,
                    modifier = Modifier.weight(1f),
                    overflow = TextOverflow.Ellipsis,
                )
                if (foot != null) {
                    Text(foot, style = MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp, lineHeight = 13.sp), color = p.paperInk.copy(alpha = .62f), maxLines = 1)
                }
            }
        }
    }
}

/**
 * A document as the stack of its revisions: the main one in front, the edges of older ones behind it.
 * Every sheet stands on the board, so only their tops and right edges show.
 */
@Composable
fun DocumentStack(
    title: String,
    coverUrl: String?,
    versionsCount: Int,
    modifier: Modifier = Modifier,
    laidOut: Boolean = false,
    step: Dp = 3.5.dp,
) {
    val p = LocalPalette.current
    val behind = when {
        versionsCount < 5 -> versionsCount - 1
        versionsCount < 10 -> 4
        else -> 5
    }.coerceAtLeast(0)
    val room = step * 5
    val there by animateFloatAsState(if (laidOut) 0f else 1f, tween(240, easing = Settle), label = "stack")
    Box(modifier) {
        for (n in behind downTo 1) {
            Box(
                Modifier
                    .matchParentSize()
                    .padding(start = step * n, top = room - step * n, end = room - step * n)
                    .graphicsLayer { alpha = there; translationX = -(1f - there) * (step * n).toPx() }
                    .background(lerp(p.paper, Night, n * .07f), SheetShape)
                    .drawWithContent {
                        drawContent()
                        drawRect(p.shadow, Offset(size.width - 1.dp.toPx(), 0f), Size(1.dp.toPx(), size.height))
                    },
            )
        }
        Box(Modifier.padding(top = room, end = room).fillMaxWidth().aspectRatio(.75f).clip(SheetShape)) {
            PageFace(title, coverUrl, Modifier.fillMaxSize())
        }
        if (behind > 0 && there > .5f) {
            Box(
                Modifier.matchParentSize().padding(top = room, end = room - 1.dp).drawBehind {
                    drawRect(p.shadow, Offset(size.width - 1.dp.toPx(), 0f), Size(1.dp.toPx(), size.height))
                },
            )
        }
    }
}

/** One board with up to [columns] documents on it, and what they are written below. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun BoardRow(
    row: List<ShelvedDoc>,
    columns: Int,
    plates: Boolean,
    openId: Int?,
    onOpen: (Project) -> Unit,
    onToggle: (Project) -> Unit,
) {
    val boardHeight = if (plates) 32.dp else 8.dp
    Column(Modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Bottom) {
            row.forEach { doc ->
                DocumentStack(
                    title = doc.project.title,
                    coverUrl = doc.project.coverUrl,
                    versionsCount = doc.project.versionsCount,
                    laidOut = openId == doc.project.id,
                    modifier = Modifier
                        .weight(1f)
                        .combinedClickable(
                            remember { MutableInteractionSource() }, indication = null,
                            onLongClick = { if (doc.project.versionsCount > 1) onToggle(doc.project) },
                            onClick = { onOpen(doc.project) },
                        )
                        .padding(start = 14.dp, end = 6.dp),
                )
            }
            repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
        }
        Row(Modifier.fillMaxWidth().height(boardHeight).board(height = boardHeight), verticalAlignment = Alignment.CenterVertically) {
            if (plates) {
                row.forEach { doc ->
                    Box(Modifier.weight(1f).padding(horizontal = 8.dp)) {
                        if (doc.plate != null) NamePlate(doc.plate, true)
                    }
                }
                repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
        Row(Modifier.fillMaxWidth()) {
            row.forEach { doc ->
                DocumentCaption(
                    doc.project,
                    open = openId == doc.project.id,
                    onToggle = { onToggle(doc.project) },
                    modifier = Modifier
                        .weight(1f)
                        .clickable(remember { MutableInteractionSource() }, indication = null) { onOpen(doc.project) }
                        .padding(start = 14.dp, end = 10.dp, top = 11.dp),
                )
            }
            repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DocumentCaption(project: Project, open: Boolean, onToggle: () -> Unit, modifier: Modifier = Modifier) {
    val p = LocalPalette.current
    Column(modifier, verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            if (project.starred) Icon(Icons.Outlined.Star, "Starred", Modifier.padding(top = 2.dp).size(14.dp), tint = p.accent)
            Text(
                project.title,
                style = MaterialTheme.typography.titleSmall.copy(fontFamily = SerifFont, fontWeight = FontWeight.SemiBold, fontSize = 15.sp),
                color = p.ink,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.Center) {
            val due = dueSoon(project.deadline)
            val word = Modifier.align(Alignment.CenterVertically)
            when {
                due != null -> Fact(due, p.warning, word)
                project.pdf == "building" -> Fact("Building", p.accent, word)
                project.pdf == "failed" -> Fact("Build failed", p.error, word)
                project.status != "none" -> Fact(statusWord(project.status), statusColor(project.status), word)
            }
            if (project.versionsCount > 1) {
                val turn by animateFloatAsState(if (open) 180f else 0f, tween(220, easing = Settle), label = "chevron")
                Row(
                    modifier = Modifier
                        .clip(RoundedCornerShape(5.dp))
                        .clickable(onClickLabel = if (open) "Put the revisions back" else "Lay out the revisions", onClick = onToggle)
                        .heightIn(min = 32.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Fact(count(project.versionsCount, "revision"), if (open) p.ink else p.muted)
                    Icon(Icons.Outlined.ExpandMore, null, Modifier.size(16.dp).graphicsLayer { rotationZ = turn }, tint = p.muted)
                }
            } else {
                Fact(relativeTime(project.updatedAt), p.muted, word)
            }
        }
    }
}

@Composable
private fun Fact(text: String, color: Color, modifier: Modifier = Modifier) {
    Text(text, modifier, style = MaterialTheme.typography.bodySmall.copy(fontSize = 13.sp), color = color, maxLines = 1)
}

@Composable
fun statusColor(status: String) = LocalPalette.current.let { p ->
    when (status) {
        "accepted", "published" -> p.success
        "review", "submitted" -> p.accent
        "rejected" -> p.error
        else -> p.muted
    }
}

/** The stack taken apart: every revision side by side, the latest first. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun RevisionTray(project: Project, versions: List<Version>?, onOpen: (Version) -> Unit, onCompare: () -> Unit, onClose: () -> Unit) {
    val p = LocalPalette.current
    val spot = remember { BringIntoViewRequester() }
    LaunchedEffect(versions != null) { if (versions != null) { withFrameNanos {}; spot.bringIntoView() } }
    Column(Modifier.fillMaxWidth().bringIntoViewRequester(spot).background(p.panel).padding(top = 6.dp, bottom = 14.dp)) {
        Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(
                project.title,
                Modifier.weight(1f),
                style = MaterialTheme.typography.titleSmall.copy(fontFamily = SerifFont, fontWeight = FontWeight.SemiBold, fontSize = 15.sp),
                color = p.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            TextButton(onClick = onCompare) { Text("Compare", color = p.accent) }
            IconButton(onClick = onClose) { Icon(Icons.Outlined.Close, "Put the revisions back", tint = p.muted, modifier = Modifier.size(20.dp)) }
        }
        if (versions == null) {
            LinearProgressIndicator(Modifier.fillMaxWidth().padding(14.dp), color = p.accent, trackColor = p.line)
        } else {
            LazyRow(
                contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(14.dp),
                verticalAlignment = Alignment.Bottom,
            ) {
                itemsIndexed(versions, key = { _, v -> v.id }) { i, v ->
                    val main = v.id == project.mainVersionId
                    val dealt = remember { Animatable(if (i < 6) 0f else 1f) }
                    LaunchedEffect(Unit) { dealt.animateTo(1f, tween(380, delayMillis = i * 32, easing = Settle)) }
                    Column(
                        Modifier
                            .width(if (main) 124.dp else 100.dp)
                            .graphicsLayer {
                                alpha = dealt.value
                                translationX = -(1f - dealt.value) * (i * 40 + 20).dp.toPx()
                            }
                            .clickable(remember { MutableInteractionSource() }, indication = null, role = Role.Button) { onOpen(v) },
                    ) {
                        PageFace(
                            v.title, v.coverUrl,
                            Modifier.fillMaxWidth().aspectRatio(.75f).clip(RoundedCornerShape(2.dp)),
                            foot = if (v.words > 0) "%,d words".format(v.words) else null,
                            small = true,
                        )
                        Spacer(Modifier.height(7.dp))
                        Text(
                            if (main && v.label == "Current") "Latest" else v.label,
                            style = MaterialTheme.typography.labelLarge, color = p.ink, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            listOfNotNull(v.pages?.let { "$it pp" }, relativeTime(v.modifiedAt).takeIf { it.isNotEmpty() }).joinToString(" · "),
                            style = MaterialTheme.typography.bodySmall, color = p.muted, maxLines = 1,
                        )
                    }
                }
            }
        }
    }
}
