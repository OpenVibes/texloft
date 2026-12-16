package com.openvibes.texloft

import androidx.compose.runtime.compositionLocalOf
import coil.ImageLoader

sealed class Route {
    data object Library : Route()
    data class Search(val initialQuery: String = "") : Route()
    data object CleanUp : Route()
    data object You : Route()
    data object Computers : Route()
    data object Suggestions : Route()
    data object ActivityLog : Route()
    data object Storage : Route()
    data object People : Route()
    data object Settings : Route()
    data class NewDocument(val importUri: String? = null, val importName: String? = null) : Route()
    data class ProjectView(
        val projectId: Int,
        val initialTab: String = "read",
        val versionId: Int? = null,
        val initialPage: Int? = null,
    ) : Route()
    data class EditorView(
        val projectId: Int,
        val versionId: Int,
        val path: String,
        val targetLine: Int? = null,
    ) : Route()
    data class CompareView(
        val projectId: Int,
        val aKey: String? = null,
        val bKey: String? = null,
    ) : Route()
}

data class TexloftEnv(
    val api: Api,
    val store: Store,
    val images: ImageLoader,
    val offlineMode: Boolean,
    val refreshTick: Int,
    val themeMode: String,
    val aiAvailable: Boolean,
    val activeBuilds: Map<Int, BuildInfo>,
    val buildLogs: Map<Int, String>,
    val scanningComputers: Map<Int, ScanInfo>,
    val navigate: (Route) -> Unit,
    val goBack: () -> Unit,
    val openProject: (projectId: Int, tab: String) -> Unit,
    val openEditor: (projectId: Int, versionId: Int, path: String, line: Int?) -> Unit,
    val openCompare: (projectId: Int, aKey: String?, bKey: String?) -> Unit,
    val startBuild: (versionId: Int, projectId: Int, title: String, engine: String?, clean: Boolean) -> Unit,
    val cancelBuild: (buildId: Int) -> Unit,
    val requestScan: (computerId: Int?) -> Unit,
    val setTheme: (String) -> Unit,
    val showSnack: (String) -> Unit,
    val triggerRefresh: () -> Unit,
    val syncDrafts: () -> Unit,
    val logout: () -> Unit,
)

val LocalEnv = compositionLocalOf<TexloftEnv> { error("TexloftEnv not provided") }
