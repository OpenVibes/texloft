package com.openvibes.texloft

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import coil.ImageLoader
import coil.decode.SvgDecoder
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.retryWhen
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private var pendingIntent by mutableStateOf<Intent?>(null)

    override fun onStart() {
        super.onStart()
        Notify.appInFront = true
    }

    override fun onStop() {
        Notify.appInFront = false
        super.onStop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) pendingIntent = intent

        setContent {
            val store = remember { Store(this) }
            var themeMode by remember {
                mutableStateOf(
                    if (BuildConfig.DEBUG) {
                        intent?.getStringExtra("test_theme")?.takeIf { it in listOf("dark", "paper", "system") }
                            ?: store.themeMode
                    } else store.themeMode
                )
            }

            // React to new intent test_theme override in debug builds
            LaunchedEffect(pendingIntent) {
                if (BuildConfig.DEBUG) {
                    pendingIntent?.getStringExtra("test_theme")?.let { t ->
                        if (t in listOf("dark", "paper", "system")) themeMode = t
                    }
                }
            }

            TexloftTheme(themeMode) {
                val p = LocalPalette.current
                Surface(modifier = Modifier.fillMaxSize(), color = p.ground) {
                    var api by remember { mutableStateOf(store.api()) }
                    // In debug builds, if test_server/test_email points to a different server/account, re-authenticate cleanly
                    LaunchedEffect(pendingIntent) {
                        if (BuildConfig.DEBUG && api != null && pendingIntent?.hasExtra("test_server") == true) {
                            val ts = runCatching { Api.normalize(pendingIntent?.getStringExtra("test_server").orEmpty()) }.getOrNull()
                            val te = pendingIntent?.getStringExtra("test_email").orEmpty().trim()
                            if ((ts != null && ts != store.server) || (te.isNotEmpty() && te != store.email)) {
                                store.clearSession()
                                api = null
                            }
                        }
                    }
                    if (api == null) {
                        SignInScreen(store, pendingIntent) { base, result ->
                            store.saveSession(base, result)
                            api = store.api()
                        }
                    } else {
                        key(api) {
                            TexloftShell(
                                api = api!!,
                                store = store,
                                themeMode = themeMode,
                                setTheme = {
                                    themeMode = it
                                    store.themeMode = it
                                },
                                incomingIntent = pendingIntent,
                                onIntentConsumed = { pendingIntent = null },
                                onLogout = {
                                    Notify.cancelAllWork(this)
                                    store.clearSession()
                                    api = null
                                    pendingIntent = null
                                },
                            )
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pendingIntent = intent
    }
}

private fun topTab(name: String): Route = when (name) {
    "search" -> Route.Search("")
    "clean" -> Route.CleanUp
    "you" -> Route.You
    else -> Route.Library
}

private fun tabName(route: Route): String = when (route) {
    is Route.Search -> "search"
    Route.CleanUp -> "clean"
    Route.You -> "you"
    else -> "library"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TexloftShell(
    api: Api,
    store: Store,
    themeMode: String,
    setTheme: (String) -> Unit,
    incomingIntent: Intent?,
    onIntentConsumed: () -> Unit,
    onLogout: () -> Unit,
) {
    val context = LocalContext.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val snackbar = remember { SnackbarHostState() }

    val images = remember(api) {
        ImageLoader.Builder(context)
            .okHttpClient(api.mediaClient)
            .components { add(SvgDecoder.Factory()) }
            .respectCacheHeaders(false)     // the address carries the content's hash: what is kept stays right
            .build()
    }
    DisposableEffect(images) { onDispose { images.shutdown() } }
    fun signOut() {
        images.memoryCache?.clear()
        runCatching { images.diskCache?.clear() }
        onLogout()
    }

    // The tab open last opens again.
    val backStack = remember { mutableStateListOf(topTab(store.lastTab)) }
    val currentRoute = backStack.lastOrNull() ?: Route.Library

    var offlineMode by remember { mutableStateOf(false) }
    var refreshTick by remember { mutableIntStateOf(0) }
    var aiAvailable by remember { mutableStateOf(false) }

    val activeBuilds = remember { mutableStateMapOf<Int, BuildInfo>() }
    val buildLogs = remember { mutableStateMapOf<Int, String>() }
    val scanningComputers = remember { mutableStateMapOf<Int, ScanInfo>() }

    // Ask for POST_NOTIFICATIONS the first time the user starts a build
    val notifPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {}

    fun showSnack(msg: String) {
        scope.launch { snackbar.showSnackbar(msg, duration = SnackbarDuration.Short) }
    }

    fun navigate(route: Route) {
        when (route) {
            Route.Library, is Route.Search, Route.CleanUp, Route.You -> {
                backStack.clear()
                backStack.add(route)
                store.lastTab = tabName(route)
            }
            else -> {
                if (backStack.lastOrNull() != route) backStack.add(route)
            }
        }
    }

    fun goBack() {
        if (backStack.size > 1) {
            backStack.removeAt(backStack.lastIndex)
        } else if (currentRoute != Route.Library) {
            navigate(Route.Library)
        }
    }

    fun startBuild(versionId: Int, projectId: Int, title: String, engine: String?, clean: Boolean) {
        if (!store.askedNotifications && Build.VERSION.SDK_INT >= 33 && !Notify.hasPermission(context)) {
            store.askedNotifications = true
            notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        scope.launch {
            try {
                val res = api.post(
                    "versions/$versionId/build",
                    json("engine" to engine, "clean" to clean, "trigger" to "button"),
                )
                val b = BuildInfo.from(res.obj("build"))
                activeBuilds[versionId] = b
                buildLogs[b.id] = ""
                Notify.followBuild(context, b.id, projectId, title)
            } catch (e: Exception) {
                showSnack(e.localizedMessage ?: "Couldn't start build")
            }
        }
    }

    fun cancelBuild(buildId: Int) {
        scope.launch {
            try {
                val b = BuildInfo.from(api.post("builds/$buildId/cancel", JSONObject()).obj("build"))
                activeBuilds[b.versionId] = b
                showSnack("Build cancelled")
            } catch (e: Exception) {
                showSnack(e.localizedMessage ?: "Cancel failed")
            }
        }
    }

    fun requestScan(computerId: Int?) {
        scope.launch {
            try {
                val body = if (computerId != null) json("computer_ids" to JSONArray(listOf(computerId))) else JSONObject()
                val res = api.post("scan", body)
                val reqCount = res.ints("requested").size
                val offCount = res.ints("offline").size
                showSnack(
                    when {
                        reqCount > 0 -> "Scan requested on $reqCount computer${if (reqCount == 1) "" else "s"}"
                        offCount > 0 -> "Computer is offline"
                        else -> "No computers to scan"
                    }
                )
                refreshTick++
            } catch (e: Exception) {
                showSnack(e.localizedMessage ?: "Scan failed")
            }
        }
    }

    // Auto-sync any pending offline drafts once connection returns
    suspend fun trySyncOfflineDrafts() {
        val pending = store.offline.drafts.all()
        if (pending.isEmpty()) return
        var synced = 0
        var conflicts = 0
        for (draft in pending) {
            if (OpenEditors.key(draft.versionId, draft.path) in OpenEditors.keys) continue
            try {
                val current = api.get("versions/${draft.versionId}/file", mapOf("path" to draft.path))
                val serverSha = current.optStr("sha")
                val serverText = current.str("text")
                when (classifyDraftSync(draft, serverSha, serverText)) {
                    DraftSyncAction.ALREADY_SYNCED -> {
                        store.offline.drafts.remove(draft.versionId, draft.path)
                    }
                    DraftSyncAction.CAN_SAVE -> {
                        api.put(
                            "versions/${draft.versionId}/file",
                            json("path" to draft.path, "text" to draft.text, "base_sha" to draft.baseSha),
                        )
                        store.offline.drafts.remove(draft.versionId, draft.path)
                        synced++
                    }
                    DraftSyncAction.CONFLICT -> {
                        conflicts++
                    }
                }
            } catch (_: ApiError) {
                continue        // this one can't be saved right now (its computer is off, say): it stays a draft
            } catch (_: Exception) {
                break
            }
        }
        if (synced > 0) showSnack("Saved $synced draft${if (synced == 1) "" else "s"}")
        if (conflicts > 0) showSnack("$conflicts draft${if (conflicts == 1) " differs" else "s differ"} from the file on disk. Open it to choose.")
    }

    // Setup channels, WorkManager deadlines, AI check, and live SSE event stream
    LaunchedEffect(api) {
        Notify.ensureChannels(context)
        Notify.scheduleDeadlines(context)
        runCatching { aiAvailable = AiState.from(api.get("ai")).available }

        var connectedBefore = false
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            launch {
                trySyncOfflineDrafts()
            }
            api.stream()
                .retryWhen { cause, _ ->
                    if (cause is ApiError && cause.code == 401) {
                        signOut()
                        false
                    } else {
                        offlineMode = true
                        delay(3000)
                        true
                    }
                }
                .catch { }          // signed out: onLogout has already taken over the screen
                .collect { ev ->
                    if (offlineMode) {
                        offlineMode = false
                        launch { trySyncOfflineDrafts() }
                    }
                    when (ev.str("type")) {
                        // Back from the background: nobody told us about builds that ended meanwhile.
                        "connected" -> if (connectedBefore) {
                            refreshTick++
                            activeBuilds.values.filter { it.isActive }.forEach { b ->
                                launch {
                                    runCatching { BuildInfo.from(api.get("builds/${b.id}").obj("build")) }
                                        .onSuccess { if (activeBuilds[it.versionId]?.id == it.id) activeBuilds[it.versionId] = it }
                                }
                            }
                        } else connectedBefore = true
                        "build.queued", "build.started", "build.finished" -> {
                            val b = BuildInfo.from(ev.obj("build"))
                            activeBuilds[b.versionId] = b
                            if (ev.str("type") == "build.finished") {
                                refreshTick++
                                // Started here, but looking at something else by now: say how it went.
                                val route = backStack.lastOrNull()
                                val inView = (route as? Route.ProjectView)?.projectId == b.projectId ||
                                    (route as? Route.EditorView)?.versionId == b.versionId
                                if (b.id in buildLogs && !inView) showSnack(
                                    if (b.status == "ok") "Built in ${String.format("%.1f", b.seconds ?: 0.0)} s"
                                    else if (b.status == "cancelled") "Build cancelled"
                                    else "Build failed: ${problemWords(b.errors, b.warnings)}"
                                )
                            }
                        }
                        "build.log" -> {
                            val bid = ev.optInt("build_id")
                            val chunk = ev.str("text")
                            val prev = buildLogs[bid].orEmpty()
                            val combined = (prev + chunk).takeLast(4000)
                            buildLogs[bid] = combined
                        }
                        "scan.started", "scan.progress" -> {
                            val s = ScanInfo.from(ev.obj("scan"))
                            scanningComputers[s.computerId] = s
                        }
                        "scan.finished" -> {
                            val s = ScanInfo.from(ev.obj("scan"))
                            scanningComputers.remove(s.computerId)
                            refreshTick++
                            if (store.notifyLibrary && s.status == "done") {
                                val added = s.counts.added
                                if (added > 0) {
                                    Notify.post(
                                        context,
                                        Notify.CHANNEL_LIBRARY,
                                        6000 + s.id,
                                        "Scan finished",
                                        "$added new version${if (added == 1) "" else "s"} found",
                                    )
                                }
                            }
                        }
                        "library.changed", "project.changed", "version.changed",
                        "computer.changed", "trash.changed", "suggestion.new", "activity", "people.changed" -> {
                            refreshTick++
                            if (ev.str("type") == "computer.changed") launch { trySyncOfflineDrafts() }
                        }
                    }
                }
        }
    }

    // Handle incoming intents: notification tap, Open with Texloft (.tex/.zip), and Debug test_open hooks
    LaunchedEffect(incomingIntent, api) {
        val intent = incomingIntent ?: return@LaunchedEffect

        // Notification open
        val openPid = intent.getIntExtra("open_project_id", -1)
        if (openPid > 0) {
            navigate(Route.ProjectView(openPid, "read"))
            onIntentConsumed()
            return@LaunchedEffect
        }

        // Open with Texloft (ACTION_VIEW or ACTION_SEND with .tex / .zip)
        if (intent.action == Intent.ACTION_VIEW || intent.action == Intent.ACTION_SEND) {
            val uri: Uri? = if (intent.action == Intent.ACTION_VIEW) {
                intent.data
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(Intent.EXTRA_STREAM)
            }
            if (uri != null) {
                val fileName = context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                    val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (c.moveToFirst() && idx >= 0) c.getString(idx) else null
                } ?: uri.lastPathSegment ?: "import.zip"
                navigate(Route.NewDocument(uri.toString(), fileName))
                onIntentConsumed()
                return@LaunchedEffect
            }
        }

        // Debug-only test hooks
        if (BuildConfig.DEBUG) {
            val target = intent.getStringExtra("test_open")
            if (!target.isNullOrBlank()) {
                suspend fun resolveProjectId(raw: String): Int? {
                    if (raw == "first" || raw.isBlank()) {
                        return runCatching {
                            ProjectListResponse.from(api.get("projects", mapOf("limit" to "5"))).projects.firstOrNull()?.id
                        }.getOrNull()
                    }
                    return raw.toIntOrNull()
                }

                when {
                    target == "library" -> navigate(Route.Library)
                    target == "search" -> navigate(Route.Search(""))
                    target.startsWith("search:") -> navigate(Route.Search(target.substringAfter(':')))
                    target == "clean" -> navigate(Route.CleanUp)
                    target == "you" -> navigate(Route.You)
                    target == "computers" -> navigate(Route.Computers)
                    target == "activity" -> navigate(Route.ActivityLog)
                    target == "people" -> navigate(Route.People)
                    target == "settings" -> navigate(Route.Settings)
                    target == "suggestions" -> navigate(Route.Suggestions)
                    target == "new" -> navigate(Route.NewDocument())
                    target.startsWith("compare:") -> {
                        val raw = target.substringAfter(':')
                        val pid = if (raw == "first" || raw.isBlank()) {
                            runCatching {
                                val list = ProjectListResponse.from(api.get("projects", mapOf("limit" to "20"))).projects
                                list.firstOrNull { it.versionsCount >= 2 }?.id ?: list.firstOrNull()?.id
                            }.getOrNull()
                        } else raw.toIntOrNull()
                        if (pid != null) navigate(Route.CompareView(pid))
                    }
                    target.startsWith("edit:") -> {
                        val rest = target.substringAfter(':')
                        val pidRaw = rest.substringBefore(':')
                        val pathArg = rest.substringAfter(':', "")
                        val pid = resolveProjectId(pidRaw)
                        if (pid != null) {
                            val detail = runCatching { ProjectDetail.from(api.get("projects/$pid")) }.getOrNull()
                            val v = detail?.versions?.find { it.id == detail.project.mainVersionId }
                                ?: detail?.versions?.firstOrNull()
                            if (v != null) {
                                val filePath = pathArg.ifBlank { v.root }
                                navigate(Route.EditorView(pid, v.id, filePath, null))
                            }
                        }
                    }
                    else -> {
                        val prefix = target.substringBefore(':')
                        val idPart = target.substringAfter(':', "first")
                        val tabMap = mapOf(
                            "project" to "read",
                            "read" to "read",
                            "versions" to "versions",
                            "files" to "files",
                            "figures" to "figures",
                            "references" to "references",
                            "check" to "check",
                            "notes" to "notes",
                        )
                        val mappedTab = tabMap[prefix]
                        if (mappedTab != null) {
                            val pid = resolveProjectId(idPart)
                            if (pid != null) navigate(Route.ProjectView(pid, mappedTab))
                        }
                    }
                }
            }
        }
        onIntentConsumed()
    }

    BackHandler(enabled = backStack.size > 1 || currentRoute != Route.Library) {
        goBack()
    }

    val env = remember(
        api, store, images, offlineMode, refreshTick, themeMode, aiAvailable,
        activeBuilds.toMap(), buildLogs.toMap(), scanningComputers.toMap(),
    ) {
        TexloftEnv(
            api = api,
            store = store,
            images = images,
            offlineMode = offlineMode,
            refreshTick = refreshTick,
            themeMode = themeMode,
            aiAvailable = aiAvailable,
            activeBuilds = activeBuilds.toMap(),
            buildLogs = buildLogs.toMap(),
            scanningComputers = scanningComputers.toMap(),
            navigate = ::navigate,
            goBack = ::goBack,
            openProject = { pid, tab -> navigate(Route.ProjectView(pid, tab)) },
            openEditor = { pid, vid, path, line -> navigate(Route.EditorView(pid, vid, path, line)) },
            openCompare = { pid, a, b -> navigate(Route.CompareView(pid, a, b)) },
            startBuild = ::startBuild,
            cancelBuild = ::cancelBuild,
            requestScan = ::requestScan,
            setTheme = setTheme,
            showSnack = ::showSnack,
            triggerRefresh = { refreshTick++ },
            syncDrafts = { scope.launch { trySyncOfflineDrafts() } },
            logout = ::signOut,
        )
    }

    val isTopTab = currentRoute is Route.Library || currentRoute is Route.Search || currentRoute is Route.CleanUp || currentRoute is Route.You
    val isFullCanvas = currentRoute is Route.ProjectView || currentRoute is Route.EditorView || currentRoute is Route.CompareView

    CompositionLocalProvider(LocalEnv provides env) {
        Scaffold(
            containerColor = p.ground,
            snackbarHost = { SnackbarHost(snackbar) },
            topBar = {
                if (!isFullCanvas) {
                    TopAppBar(
                        colors = TopAppBarDefaults.topAppBarColors(
                            containerColor = if (currentRoute == Route.Library) p.ground else p.panel,
                            titleContentColor = p.ink,
                        ),
                        navigationIcon = {
                            if (!isTopTab) {
                                IconButton(onClick = ::goBack) {
                                    Icon(Icons.Outlined.ArrowBack, "Back", tint = p.ink)
                                }
                            }
                        },
                        title = {
                            Text(
                                when (currentRoute) {
                                    Route.Library -> "Texloft"
                                    is Route.Search -> "Search"
                                    Route.CleanUp -> "Clean-up"
                                    Route.You -> "You"
                                    Route.Computers -> "Computers"
                                    Route.Suggestions -> "Suggestions"
                                    Route.ActivityLog -> "Activity"
                                    Route.Storage -> "Storage"
                                    Route.People -> "People & invites"
                                    Route.Settings -> "Settings"
                                    is Route.NewDocument -> "New document"
                                    else -> "Texloft"
                                },
                                style = MaterialTheme.typography.titleLarge,
                            )
                        },
                        actions = {
                            if (currentRoute == Route.Library) {
                                IconButton(onClick = { requestScan(null) }) {
                                    if (scanningComputers.isNotEmpty()) {
                                        CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = p.accent)
                                    } else {
                                        Icon(Icons.Outlined.DocumentScanner, "Scan", tint = p.ink)
                                    }
                                }
                                IconButton(onClick = { navigate(Route.NewDocument()) }) {
                                    Icon(Icons.Outlined.Add, "New document", tint = p.accent)
                                }
                            }
                        },
                    )
                }
            },
            bottomBar = {
                if (isTopTab) {
                    NavigationBar(containerColor = p.panel, tonalElevation = 0.dp) {
                        val navItems = listOf(
                            Triple(Route.Library, "Library", Icons.Outlined.AutoStories),
                            Triple(Route.Search(""), "Search", Icons.Outlined.Search),
                            Triple(Route.CleanUp, "Clean-up", Icons.Outlined.CleaningServices),
                            Triple(Route.You, "You", Icons.Outlined.PersonOutline),
                        )
                        navItems.forEach { (r, label, icon) ->
                            val selected = when (r) {
                                Route.Library -> currentRoute is Route.Library
                                is Route.Search -> currentRoute is Route.Search
                                Route.CleanUp -> currentRoute is Route.CleanUp
                                Route.You -> currentRoute is Route.You
                                else -> false
                            }
                            NavigationBarItem(
                                selected = selected,
                                onClick = { navigate(r) },
                                icon = { Icon(icon, contentDescription = label) },
                                label = { Text(label, maxLines = 1, softWrap = false, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis) },
                                colors = NavigationBarItemDefaults.colors(
                                    selectedIconColor = p.accent,
                                    selectedTextColor = p.accent,
                                    unselectedIconColor = p.muted,
                                    unselectedTextColor = p.muted,
                                    indicatorColor = p.accentDim,
                                ),
                            )
                        }
                    }
                }
            },
        ) { padding ->
            val contentModifier = if (isFullCanvas) {
                Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()
            } else {
                Modifier.fillMaxSize().padding(padding)
            }
            Box(modifier = contentModifier) {
                when (val r = currentRoute) {
                    Route.Library -> LibraryScreen()
                    is Route.Search -> SearchScreen(r.initialQuery)
                    Route.CleanUp -> CleanUpScreen()
                    Route.You -> YouScreen()
                    Route.Computers -> ComputersScreen()
                    Route.Suggestions -> SuggestionsScreen()
                    Route.ActivityLog -> ActivityScreen()
                    Route.Storage -> StorageScreen()
                    Route.People -> PeopleScreen()
                    Route.Settings -> SettingsScreen()
                    is Route.NewDocument -> NewDocumentScreen(r.importUri, r.importName)
                    is Route.ProjectView -> DocumentScreen(r.projectId, r.initialTab, r.versionId, r.initialPage)
                    is Route.EditorView -> key(r.versionId, r.path) {     // a file's text and undo stay its own
                        EditorScreen(r.projectId, r.versionId, r.path, r.targetLine)
                    }
                    is Route.CompareView -> CompareScreen(r.projectId, r.aKey, r.bKey)
                }
            }
        }
    }
}
