package com.openvibes.texloft

import androidx.compose.animation.core.animate
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.Velocity
import androidx.compose.ui.unit.dp

/**
 * A header lying over the page that leaves with it as you scroll down and comes back as you scroll up, so
 * that a PDF gets the whole screen. The page keeps its place: only the header moves.
 */
@Stable
class SlidingHeader : NestedScrollConnection {
    /** Its full height, once measured. */
    var height by mutableIntStateOf(0)

    /** 0 when it is fully there, minus its height when it is gone. */
    var offset by mutableFloatStateOf(0f)
        private set

    /** The part of the screen it covers now. */
    val covers: Float get() = height + offset
    val shown: Boolean by derivedStateOf { offset > -height / 2f }
    val gone: Boolean by derivedStateOf { height > 0 && offset <= -height }

    override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
        offset = (offset + consumed.y).coerceIn(-height.toFloat(), 0f)
        return Offset.Zero
    }

    /** Never left half way. */
    override suspend fun onPostFling(consumed: Velocity, available: Velocity): Velocity {
        slide(shown)
        return Velocity.Zero
    }

    suspend fun slide(show: Boolean) {
        val to = if (show) 0f else -height.toFloat()
        if (to != offset) animate(offset, to, animationSpec = tween(160)) { at, _ -> offset = at.coerceIn(-height.toFloat(), 0f) }
    }
}

/** A row of sections, slimmer than Material's. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun SlimTabs(tabs: List<Pair<String, String>>, selected: String, onSelect: (String) -> Unit) {
    val p = LocalPalette.current
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 6.dp)) {
        tabs.forEach { (key, label) ->
            val on = key == selected
            val seen = remember { BringIntoViewRequester() }
            LaunchedEffect(on) { if (on) seen.bringIntoView() }
            Box(
                Modifier
                    .height(36.dp)
                    .bringIntoViewRequester(seen)
                    .selectable(on, role = Role.Tab) { onSelect(key) }
                    .padding(horizontal = 10.dp),
            ) {
                Text(
                    label,
                    style = MaterialTheme.typography.labelLarge,
                    color = if (on) p.accent else p.muted,
                    modifier = Modifier.align(Alignment.Center),
                )
                if (on) Box(Modifier.align(Alignment.BottomCenter).matchParentSize().wrapContentHeight(Alignment.Bottom).height(2.dp).background(p.accent))
            }
        }
    }
}
