package com.openvibes.texloft

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import org.json.JSONArray
import org.json.JSONObject

// ------------------------------------------------------------------ JSON helpers

fun json(vararg pairs: Pair<String, Any?>): JSONObject =
    JSONObject().apply {
        for ((k, v) in pairs) {
            if (v != null) put(k, v)
        }
    }

fun JSONObject.str(key: String, default: String = ""): String =
    if (isNull(key)) default else optString(key, default)

fun JSONObject.optStr(key: String): String? =
    if (isNull(key) || !has(key)) null else optString(key, "").takeIf { it.isNotEmpty() }

fun JSONObject.intOrNull(key: String): Int? =
    if (isNull(key) || !has(key)) null else optInt(key)

fun JSONObject.longOrNull(key: String): Long? =
    if (isNull(key) || !has(key)) null else optLong(key)

fun JSONObject.doubleOrNull(key: String): Double? =
    if (isNull(key) || !has(key)) null else optDouble(key).takeIf { !it.isNaN() }

fun JSONObject.obj(key: String): JSONObject = optJSONObject(key) ?: JSONObject()

fun JSONObject.optObj(key: String): JSONObject? =
    if (isNull(key)) null else optJSONObject(key)

fun JSONObject.rows(key: String): List<JSONObject> {
    val arr = optJSONArray(key) ?: return emptyList()
    return List(arr.length()) { arr.getJSONObject(it) }
}

fun JSONObject.strings(key: String): List<String> {
    val arr = optJSONArray(key) ?: return emptyList()
    return List(arr.length()) { arr.optString(it) }
}

fun JSONObject.ints(key: String): List<Int> {
    val arr = optJSONArray(key) ?: return emptyList()
    return List(arr.length()) { arr.optInt(it) }
}

fun JSONObject.intMap(key: String): Map<String, Int> {
    val o = optJSONObject(key) ?: return emptyMap()
    val out = linkedMapOf<String, Int>()
    val keys = o.keys()
    while (keys.hasNext()) {
        val k = keys.next()
        out[k] = o.optInt(k)
    }
    return out
}

// ------------------------------------------------------------------ Auth & Accounts

data class AuthState(
    val needsOwner: Boolean,
    val registration: String,
    val passwordMin: Int,
    val version: String,
) {
    companion object {
        fun from(j: JSONObject) = AuthState(
            needsOwner = j.optBoolean("needs_owner"),
            registration = j.str("registration", "invite"),
            passwordMin = j.optInt("password_min", 10),
            version = j.str("version"),
        )
    }
}

data class User(
    val id: Int,
    val email: String,
    val name: String,
    val role: String,
    val disabled: Boolean,
    val createdAt: String,
    val lastSeenAt: String?,
) {
    val isAdmin: Boolean get() = role == "owner" || role == "admin"

    companion object {
        fun from(j: JSONObject) = User(
            id = j.optInt("id"),
            email = j.str("email"),
            name = j.str("name"),
            role = j.str("role", "member"),
            disabled = j.optBoolean("disabled"),
            createdAt = j.str("created_at"),
            lastSeenAt = j.optStr("last_seen_at"),
        )
    }
}

data class InviteInfo(
    val email: String?,
    val role: String,
    val invitedBy: String,
    val expiresAt: String,
) {
    companion object {
        fun from(j: JSONObject) = InviteInfo(
            email = j.optStr("email"),
            role = j.str("role", "member"),
            invitedBy = j.str("invited_by"),
            expiresAt = j.str("expires_at"),
        )
    }
}

// ------------------------------------------------------------------ Computers & Scans

data class TexInfo(
    val engines: List<String>,
    val latexmk: Boolean,
    val biber: Boolean,
    val synctex: Boolean,
    val latexdiff: Boolean,
    val distribution: String?,
    val sandbox: Boolean,
) {
    companion object {
        fun from(j: JSONObject) = TexInfo(
            engines = j.strings("engines"),
            latexmk = j.optBoolean("latexmk"),
            biber = j.optBoolean("biber"),
            synctex = j.optBoolean("synctex"),
            latexdiff = j.optBoolean("latexdiff"),
            distribution = j.optStr("distribution"),
            sandbox = j.optBoolean("sandbox"),
        )
    }
}

data class ScanCounts(
    val folders: Int = 0,
    val texFiles: Int = 0,
    val versions: Int = 0,
    val added: Int = 0,
    val changed: Int = 0,
    val removed: Int = 0,
    val files: Int = 0,
) {
    companion object {
        fun from(j: JSONObject) = ScanCounts(
            folders = j.optInt("folders"),
            texFiles = j.optInt("tex_files"),
            versions = j.optInt("versions"),
            added = j.optInt("added"),
            changed = j.optInt("changed"),
            removed = j.optInt("removed"),
            files = j.optInt("files"),
        )
    }
}

data class ScanInfo(
    val id: Int,
    val computerId: Int,
    val trigger: String,
    val status: String,
    val startedAt: String,
    val finishedAt: String?,
    val counts: ScanCounts,
    val error: String?,
) {
    companion object {
        fun from(j: JSONObject) = ScanInfo(
            id = j.optInt("id"),
            computerId = j.optInt("computer_id"),
            trigger = j.str("trigger"),
            status = j.str("status"),
            startedAt = j.str("started_at"),
            finishedAt = j.optStr("finished_at"),
            counts = ScanCounts.from(j.obj("counts")),
            error = j.optStr("error"),
        )
    }
}

data class ComputerCounts(
    val projects: Int,
    val versions: Int,
    val files: Int,
    val leftovers: Int,
    val leftoverBytes: Long,
    val trashBytes: Long,
) {
    companion object {
        fun from(j: JSONObject) = ComputerCounts(
            projects = j.optInt("projects"),
            versions = j.optInt("versions"),
            files = j.optInt("files"),
            leftovers = j.optInt("leftovers"),
            leftoverBytes = j.optLong("leftover_bytes"),
            trashBytes = j.optLong("trash_bytes"),
        )
    }
}

data class Computer(
    val id: Int,
    val name: String,
    val os: String,
    val mine: Boolean,
    val owner: String?,
    val roots: List<String>,
    val ignore: List<String>,
    val enabled: Boolean,
    val online: Boolean,
    val lastSeen: String?,
    val pressVersion: String?,
    val tex: TexInfo?,
    val autoScanHours: Double,
    val watch: Boolean,
    val autoClean: String,
    val pdfBeside: Boolean,
    val lent: Boolean,
    val scanning: Boolean,
    val lastScan: ScanInfo?,
    val counts: ComputerCounts,
    val keyPrefix: String,
) {
    companion object {
        fun from(j: JSONObject) = Computer(
            id = j.optInt("id"),
            name = j.str("name"),
            os = j.str("os", "linux"),
            mine = j.optBoolean("mine", true),
            owner = j.optStr("owner"),
            roots = j.strings("roots"),
            ignore = j.strings("ignore"),
            enabled = j.optBoolean("enabled", true),
            online = j.optBoolean("online"),
            lastSeen = j.optStr("last_seen"),
            pressVersion = j.optStr("press_version"),
            tex = j.optObj("tex")?.let(TexInfo::from),
            autoScanHours = j.optDouble("auto_scan_hours", 6.0),
            watch = j.optBoolean("watch", true),
            autoClean = j.str("auto_clean", "off"),
            pdfBeside = j.optBoolean("pdf_beside", true),
            lent = j.optBoolean("lent"),
            scanning = j.optBoolean("scanning"),
            lastScan = j.optObj("last_scan")?.let(ScanInfo::from),
            counts = ComputerCounts.from(j.obj("counts")),
            keyPrefix = j.str("key_prefix"),
        )
    }
}

// ------------------------------------------------------------------ Projects & Library

data class ProjectComputer(val id: Int, val name: String, val online: Boolean) {
    companion object {
        fun from(j: JSONObject) = ProjectComputer(
            id = j.optInt("id"),
            name = j.str("name"),
            online = j.optBoolean("online"),
        )
    }
}

data class PartOf(val projectId: Int, val title: String) {
    companion object {
        fun from(j: JSONObject) = PartOf(j.optInt("project_id"), j.str("title"))
    }
}

data class Project(
    val id: Int,
    val title: String,
    val kind: String,
    val kindBy: String,
    val summary: String?,
    val role: String,
    val ownerName: String?,
    val sharedWith: Int,
    val status: String,
    val deadline: String?,
    val venue: String?,
    val pageLimit: Int?,
    val blind: Boolean,
    val engine: String,
    val shellEscape: Boolean,
    val autoBuild: Boolean,
    val note: String,
    val tags: List<String>,
    val shelfIds: List<Int>,
    val starred: Boolean,
    val hidden: Boolean,
    val mainVersionId: Int?,
    val mainPinned: Boolean,
    val versionsCount: Int,
    val copiesCount: Int,
    val computers: List<ProjectComputer>,
    val path: String,
    val authors: List<String>,
    val partOf: PartOf?,
    val pages: Int?,
    val words: Int?,
    val figures: Int,
    val missing: Int,
    val errors: Int,
    val warnings: Int,
    val pdf: String,
    val coverUrl: String?,
    val updatedAt: String,
    val builtAt: String?,
    val createdAt: String,
    val suggestions: Int,
) {
    /** What the person signed in may do here: a shared document can be view-only. */
    val canEdit: Boolean get() = role != "viewer"
    val isOwner: Boolean get() = role == "owner"

    companion object {
        fun from(j: JSONObject) = Project(
            id = j.optInt("id"),
            title = j.str("title", "Untitled"),
            kind = j.str("kind", "other"),
            kindBy = j.str("kind_by", "rule"),
            summary = j.optStr("summary"),
            role = j.str("role", "owner"),
            ownerName = j.optStr("owner_name"),
            sharedWith = j.optInt("shared_with"),
            status = j.str("status", "none"),
            deadline = j.optStr("deadline"),
            venue = j.optStr("venue"),
            pageLimit = j.intOrNull("page_limit"),
            blind = j.optBoolean("blind"),
            engine = j.str("engine", "auto"),
            shellEscape = j.optBoolean("shell_escape"),
            autoBuild = j.optBoolean("auto_build"),
            note = j.str("note"),
            tags = j.strings("tags"),
            shelfIds = j.ints("shelf_ids"),
            starred = j.optBoolean("starred"),
            hidden = j.optBoolean("hidden"),
            mainVersionId = j.intOrNull("main_version_id"),
            mainPinned = j.optBoolean("main_pinned"),
            versionsCount = j.optInt("versions_count", 1),
            copiesCount = j.optInt("copies_count"),
            computers = j.rows("computers").map(ProjectComputer::from),
            path = j.str("path"),
            authors = j.strings("authors"),
            partOf = j.optObj("part_of")?.let(PartOf::from),
            pages = j.intOrNull("pages"),
            words = j.intOrNull("words"),
            figures = j.optInt("figures"),
            missing = j.optInt("missing"),
            errors = j.optInt("errors"),
            warnings = j.optInt("warnings"),
            pdf = j.str("pdf", "missing"),
            coverUrl = j.optStr("cover_url"),
            updatedAt = j.str("updated_at"),
            builtAt = j.optStr("built_at"),
            createdAt = j.str("created_at"),
            suggestions = j.optInt("suggestions"),
        )
    }
}

data class ProjectFacets(
    val kinds: Map<String, Int>,
    val statuses: Map<String, Int>,
    val tags: Map<String, Int>,
    val pdf: Map<String, Int>,
    val shared: Int,
    val hidden: Int,
) {
    companion object {
        fun from(j: JSONObject) = ProjectFacets(
            kinds = j.intMap("kinds"),
            statuses = j.intMap("statuses"),
            tags = j.intMap("tags"),
            pdf = j.intMap("pdf"),
            shared = j.optInt("shared"),
            hidden = j.optInt("hidden"),
        )
    }
}

data class ProjectListResponse(
    val projects: List<Project>,
    val nextCursor: String?,
    val total: Int,
    val facets: ProjectFacets,
) {
    companion object {
        fun from(j: JSONObject) = ProjectListResponse(
            projects = j.rows("projects").map(Project::from),
            nextCursor = j.optStr("next_cursor"),
            total = j.optInt("total"),
            facets = ProjectFacets.from(j.obj("facets")),
        )
    }
}

data class Shelf(
    val id: Int,
    val name: String,
    val color: String?,
    val projects: Int,
    val covers: List<String>,
) {
    companion object {
        fun from(j: JSONObject) = Shelf(
            id = j.optInt("id"),
            name = j.str("name"),
            color = j.optStr("color"),
            projects = j.optInt("projects"),
            covers = j.strings("covers"),
        )
    }
}

data class ProjectShare(val userId: Int, val name: String, val email: String, val role: String) {
    companion object {
        fun from(j: JSONObject) = ProjectShare(
            userId = j.optInt("user_id"),
            name = j.str("name"),
            email = j.str("email"),
            role = j.str("role", "viewer"),
        )
    }
}

data class ShareLink(
    val id: Int,
    val versionId: Int,
    val createdAt: String,
    val expiresAt: String,
    val opens: Int,
) {
    companion object {
        fun from(j: JSONObject) = ShareLink(
            id = j.optInt("id"),
            versionId = j.optInt("version_id"),
            createdAt = j.str("created_at"),
            expiresAt = j.str("expires_at"),
            opens = j.optInt("opens"),
        )
    }
}

// ------------------------------------------------------------------ Versions, Files, Icons

data class VersionCopy(val computerId: Int, val computer: String, val path: String, val modifiedAt: String) {
    companion object {
        fun from(j: JSONObject) = VersionCopy(
            computerId = j.optInt("computer_id"),
            computer = j.str("computer"),
            path = j.str("path"),
            modifiedAt = j.str("modified_at"),
        )
    }
}

data class GitInfo(val repo: String, val branch: String) {
    companion object {
        fun from(j: JSONObject) = GitInfo(j.str("repo"), j.str("branch"))
    }
}

data class OutlineItem(val level: Int, val title: String, val path: String, val line: Int, val number: String?) {
    companion object {
        fun from(j: JSONObject) = OutlineItem(
            level = j.optInt("level"),
            title = j.str("title"),
            path = j.str("path"),
            line = j.optInt("line", 1),
            number = j.optStr("number"),
        )
    }
}

data class TodoItem(val path: String, val line: Int, val text: String) {
    companion object {
        fun from(j: JSONObject) = TodoItem(j.str("path"), j.optInt("line", 1), j.str("text"))
    }
}

data class Version(
    val id: Int,
    val projectId: Int,
    val computerId: Int,
    val computer: String,
    val dir: String,
    val root: String,
    val path: String,
    val title: String,
    val authors: List<String>,
    val label: String,
    val labelBy: String,
    val relation: String,
    val ordinal: Int,
    val documentClass: String,
    val engine: String,
    val bib: String,
    val words: Int,
    val sections: Int,
    val figures: Int,
    val tables: Int,
    val equations: Int,
    val citations: Int,
    val pages: Int?,
    val files: Int,
    val missing: Int,
    val size: Long,
    val modifiedAt: String,
    val pdf: String,
    val pdfUrl: String?,
    val pdfSha: String?,
    val pdfAt: String?,
    val coverUrl: String?,
    val lastBuild: BuildInfo?,
    val changeNote: String?,
    val copies: List<VersionCopy>,
    val git: GitInfo?,
    val online: Boolean,
    val removed: Boolean,
    val outline: List<OutlineItem> = emptyList(),
    val abstractText: String? = null,
    val packages: List<String> = emptyList(),
    val todos: List<TodoItem> = emptyList(),
) {
    companion object {
        fun from(j: JSONObject) = Version(
            id = j.optInt("id"),
            projectId = j.optInt("project_id"),
            computerId = j.optInt("computer_id"),
            computer = j.str("computer"),
            dir = j.str("dir"),
            root = j.str("root"),
            path = j.str("path"),
            title = j.str("title"),
            authors = j.strings("authors"),
            label = j.str("label", "Current"),
            labelBy = j.str("label_by", "rule"),
            relation = j.str("relation", "draft"),
            ordinal = j.optInt("ordinal", 1),
            documentClass = j.str("document_class"),
            engine = j.str("engine", "pdflatex"),
            bib = j.str("bib", "none"),
            words = j.optInt("words"),
            sections = j.optInt("sections"),
            figures = j.optInt("figures"),
            tables = j.optInt("tables"),
            equations = j.optInt("equations"),
            citations = j.optInt("citations"),
            pages = j.intOrNull("pages"),
            files = j.optInt("files"),
            missing = j.optInt("missing"),
            size = j.optLong("size"),
            modifiedAt = j.str("modified_at"),
            pdf = j.str("pdf", "missing"),
            pdfUrl = j.optStr("pdf_url"),
            pdfSha = j.optStr("pdf_sha"),
            pdfAt = j.optStr("pdf_at"),
            coverUrl = j.optStr("cover_url"),
            lastBuild = j.optObj("last_build")?.let(BuildInfo::from),
            changeNote = j.optStr("change_note"),
            copies = j.rows("copies").map(VersionCopy::from),
            git = j.optObj("git")?.let(GitInfo::from),
            online = j.optBoolean("online"),
            removed = j.optBoolean("removed"),
            outline = j.rows("outline").map(OutlineItem::from),
            abstractText = j.optStr("abstract"),
            packages = j.strings("packages"),
            todos = j.rows("todos").map(TodoItem::from),
        )
    }
}

data class ProjectDetail(
    val project: Project,
    val versions: List<Version>,
    val suggestions: List<Suggestion>,
    val shelves: List<Shelf>,
    val shares: List<ProjectShare>,
) {
    companion object {
        fun from(j: JSONObject) = ProjectDetail(
            project = Project.from(j.obj("project")),
            versions = j.rows("versions").map(Version::from),
            suggestions = j.rows("suggestions").map(Suggestion::from),
            shelves = j.rows("shelves").map(Shelf::from),
            shares = j.rows("shares").map(ProjectShare::from),
        )
    }
}

data class FileUsedBy(val path: String, val line: Int, val command: String) {
    companion object {
        fun from(j: JSONObject) = FileUsedBy(j.str("path"), j.optInt("line", 1), j.str("command"))
    }
}

data class FileMeta(val width: Int?, val height: Int?, val pages: Int?, val format: String?) {
    companion object {
        fun from(j: JSONObject) = FileMeta(
            width = j.intOrNull("width"),
            height = j.intOrNull("height"),
            pages = j.intOrNull("pages"),
            format = j.optStr("format"),
        )
    }
}

data class VersionFile(
    val path: String,
    val kind: String,
    val size: Long?,
    val sha: String?,
    val modifiedAt: String?,
    val mime: String,
    val state: String,
    val editable: Boolean,
    val stored: Boolean,
    val usedBy: List<FileUsedBy>,
    val meta: FileMeta,
    val thumbUrl: String?,
    val found: List<String>,
) {
    /** Can be opened in the editor: to change it, or only to read it when it isn't yours to change. */
    val readable: Boolean get() = editable || stored && (mime.startsWith("text/") || kind in SOURCE_KINDS)

    /** A picture or a PDF, which the figure viewer can show. */
    val viewable: Boolean get() = kind == "figure" || mime.startsWith("image/") || mime == "application/pdf"

    companion object {
        private val SOURCE_KINDS = setOf("root", "tex", "bib", "class", "style", "bst", "listing")

        fun from(j: JSONObject) = VersionFile(
            path = j.str("path"),
            kind = j.str("kind", "other"),
            size = j.longOrNull("size"),
            sha = j.optStr("sha"),
            modifiedAt = j.optStr("modified_at"),
            mime = j.str("mime"),
            state = j.str("state", "used"),
            editable = j.optBoolean("editable"),
            stored = j.optBoolean("stored"),
            usedBy = j.rows("used_by").map(FileUsedBy::from),
            meta = FileMeta.from(j.obj("meta")),
            thumbUrl = j.optStr("thumb_url"),
            found = j.strings("found"),
        )
    }
}

data class IconGlyph(
    val command: String,
    val name: String,
    val style: String?,
    val packageName: String,
    val usedBy: List<FileUsedBy>,
    val count: Int,
    val svgUrl: String?,
) {
    companion object {
        fun from(j: JSONObject) = IconGlyph(
            command = j.str("command"),
            name = j.str("name"),
            style = j.optStr("style"),
            packageName = j.str("package"),
            usedBy = j.rows("used_by").map(FileUsedBy::from),
            count = j.optInt("count", 1),
            svgUrl = j.optStr("svg_url"),
        )
    }
}

data class FilesResponse(
    val files: List<VersionFile>,
    val icons: List<IconGlyph>,
    val used: Int,
    val missing: Int,
    val unresolved: Int,
    val unused: Int,
    val bytes: Long,
) {
    companion object {
        fun from(j: JSONObject): FilesResponse {
            val t = j.obj("totals")
            return FilesResponse(
                files = j.rows("files").map(VersionFile::from),
                icons = j.rows("icons").map(IconGlyph::from),
                used = t.optInt("used"),
                missing = t.optInt("missing"),
                unresolved = t.optInt("unresolved"),
                unused = t.optInt("unused"),
                bytes = t.optLong("bytes"),
            )
        }
    }
}

// ------------------------------------------------------------------ Builds & Problems

data class Problem(
    val index: Int,
    val level: String,
    val path: String?,
    val line: Int?,
    val message: String,
    val hint: String?,
    val excerpt: String?,
    val pkg: String?,
    val overPt: Double?,
) {
    companion object {
        fun from(j: JSONObject, fallbackIndex: Int = 0) = Problem(
            index = if (j.has("i") && !j.isNull("i")) j.optInt("i") else fallbackIndex,
            level = j.str("level", "error"),
            path = j.optStr("path"),
            line = j.intOrNull("line"),
            message = j.str("message"),
            hint = j.optStr("hint"),
            excerpt = j.optStr("excerpt"),
            pkg = j.optStr("package"),
            overPt = j.doubleOrNull("over_pt"),
        )
    }
}

data class BuildInfo(
    val id: Int,
    val versionId: Int,
    val projectId: Int,
    val status: String,
    val trigger: String,
    val engine: String,
    val requestedBy: String,
    val queuedAt: String,
    val startedAt: String?,
    val seconds: Double?,
    val pages: Int?,
    val pdfUrl: String?,
    val pdfSha: String?,
    val sandboxed: Boolean,
    val errors: Int,
    val warnings: Int,
    val badboxes: Int,
    val leftoversRemoved: Int,
    val problems: List<Problem>,
) {
    val isActive: Boolean get() = status == "queued" || status == "running"

    companion object {
        fun from(j: JSONObject) = BuildInfo(
            id = j.optInt("id"),
            versionId = j.optInt("version_id"),
            projectId = j.optInt("project_id"),
            status = j.str("status"),
            trigger = j.str("trigger"),
            engine = j.str("engine"),
            requestedBy = j.str("requested_by"),
            queuedAt = j.str("queued_at"),
            startedAt = j.optStr("started_at"),
            seconds = j.doubleOrNull("seconds"),
            pages = j.intOrNull("pages"),
            pdfUrl = j.optStr("pdf_url"),
            pdfSha = j.optStr("pdf_sha"),
            sandboxed = j.optBoolean("sandboxed"),
            errors = j.optInt("errors"),
            warnings = j.optInt("warnings"),
            badboxes = j.optInt("badboxes"),
            leftoversRemoved = j.optInt("leftovers_removed"),
            problems = j.rows("problems").mapIndexed { idx, p -> Problem.from(p, idx) },
        )
    }
}

// ------------------------------------------------------------------ Timeline & Compare

data class Moment(
    val key: String,
    val type: String,
    val at: String,
    val title: String,
    val detail: String?,
    val versionId: Int,
    val by: String?,
    val sha: String?,
    val main: Boolean,
    val restorable: Boolean,
    val words: Int?,
    val added: Int?,
    val removed: Int?,
) {
    companion object {
        fun from(j: JSONObject) = Moment(
            key = j.str("key"),
            type = j.str("type"),
            at = j.str("at"),
            title = j.str("title"),
            detail = j.optStr("detail"),
            versionId = j.optInt("version_id"),
            by = j.optStr("by"),
            sha = j.optStr("sha"),
            main = j.optBoolean("main"),
            restorable = j.optBoolean("restorable"),
            words = j.intOrNull("words"),
            added = j.intOrNull("added"),
            removed = j.intOrNull("removed"),
        )
    }
}

data class CompareFile(val path: String, val status: String, val added: Int, val removed: Int) {
    companion object {
        fun from(j: JSONObject) = CompareFile(
            path = j.str("path"),
            status = j.str("status"),
            added = j.optInt("added"),
            removed = j.optInt("removed"),
        )
    }
}

data class DiffSpan(val type: String, val text: String) {
    companion object {
        fun from(j: JSONObject) = DiffSpan(j.str("t", "eq"), j.str("s"))
    }
}

data class DiffRow(val type: String, val a: String?, val b: String?, val spans: List<DiffSpan>) {
    companion object {
        fun from(j: JSONObject) = DiffRow(
            type = j.str("t", "eq"),
            a = if (j.has("a") && !j.isNull("a")) j.optString("a") else null,
            b = if (j.has("b") && !j.isNull("b")) j.optString("b") else null,
            spans = j.rows("spans").map(DiffSpan::from),
        )
    }
}

data class DiffHunk(val aLine: Int, val bLine: Int, val rows: List<DiffRow>) {
    companion object {
        fun from(j: JSONObject) = DiffHunk(
            aLine = j.optInt("a_line", 1),
            bLine = j.optInt("b_line", 1),
            rows = j.rows("rows").map(DiffRow::from),
        )
    }
}

data class CompareStats(val wordsAdded: Int, val wordsRemoved: Int, val sectionsChanged: List<String>) {
    companion object {
        fun from(j: JSONObject) = CompareStats(
            wordsAdded = j.optInt("words_added"),
            wordsRemoved = j.optInt("words_removed"),
            sectionsChanged = j.strings("sections_changed"),
        )
    }
}

data class CompareResult(
    val a: Moment,
    val b: Moment,
    val files: List<CompareFile>,
    val path: String,
    val hunks: List<DiffHunk>,
    val stats: CompareStats,
    val note: String?,
) {
    companion object {
        fun from(j: JSONObject) = CompareResult(
            a = Moment.from(j.obj("a")),
            b = Moment.from(j.obj("b")),
            files = j.rows("files").map(CompareFile::from),
            path = j.str("path"),
            hunks = j.rows("hunks").map(DiffHunk::from),
            stats = CompareStats.from(j.obj("stats")),
            note = j.optStr("note"),
        )
    }
}

// ------------------------------------------------------------------ Suggestions, References, Checks

data class SuggestionProject(val id: Int, val title: String, val path: String, val coverUrl: String?) {
    companion object {
        fun from(j: JSONObject) = SuggestionProject(
            id = j.optInt("id"),
            title = j.str("title"),
            path = j.str("path"),
            coverUrl = j.optStr("cover_url"),
        )
    }
}

data class Suggestion(
    val id: Int,
    val kind: String,
    val projects: List<SuggestionProject>,
    val versions: List<Int>,
    val score: Double,
    val reason: String,
    val by: String,
    val createdAt: String,
) {
    companion object {
        fun from(j: JSONObject) = Suggestion(
            id = j.optInt("id"),
            kind = j.str("kind", "merge"),
            projects = j.rows("projects").map(SuggestionProject::from),
            versions = j.ints("versions"),
            score = j.optDouble("score"),
            reason = j.str("reason"),
            by = j.str("by"),
            createdAt = j.str("created_at"),
        )
    }
}

data class ReferenceEntry(
    val key: String,
    val type: String,
    val title: String,
    val authors: String,
    val year: String,
    val venue: String,
    val doi: String?,
    val url: String?,
    val path: String,
    val line: Int,
    val cited: Int,
    val preprint: Boolean,
    val duplicateOf: String?,
) {
    companion object {
        fun from(j: JSONObject) = ReferenceEntry(
            key = j.str("key"),
            type = j.str("type"),
            title = j.str("title"),
            authors = j.str("authors"),
            year = j.str("year"),
            venue = j.str("venue"),
            doi = j.optStr("doi"),
            url = j.optStr("url"),
            path = j.str("path"),
            line = j.optInt("line", 1),
            cited = j.optInt("cited"),
            preprint = j.optBoolean("preprint"),
            duplicateOf = j.optStr("duplicate_of"),
        )
    }
}

data class MissingRef(val key: String, val usedBy: List<FileUsedBy>) {
    companion object {
        fun from(j: JSONObject) = MissingRef(j.str("key"), j.rows("used_by").map(FileUsedBy::from))
    }
}

data class ReferencesResponse(
    val entries: List<ReferenceEntry>,
    val missing: List<MissingRef>,
    val totalEntries: Int,
    val cited: Int,
    val uncited: Int,
    val missingCount: Int,
    val preprints: Int,
    val duplicates: Int,
) {
    companion object {
        fun from(j: JSONObject): ReferencesResponse {
            val t = j.obj("totals")
            return ReferencesResponse(
                entries = j.rows("entries").map(ReferenceEntry::from),
                missing = j.rows("missing").map(MissingRef::from),
                totalEntries = t.optInt("entries"),
                cited = t.optInt("cited"),
                uncited = t.optInt("uncited"),
                missingCount = t.optInt("missing"),
                preprints = t.optInt("preprints"),
                duplicates = t.optInt("duplicates"),
            )
        }
    }
}

data class CheckWhere(val path: String, val line: Int) {
    companion object {
        fun from(j: JSONObject) = CheckWhere(j.str("path"), j.optInt("line", 1))
    }
}

data class CheckItem(
    val id: String,
    val level: String,
    val title: String,
    val detail: String,
    val where: List<CheckWhere>,
) {
    companion object {
        fun from(j: JSONObject) = CheckItem(
            id = j.str("id"),
            level = j.str("level", "info"),
            title = j.str("title"),
            detail = j.str("detail"),
            where = j.rows("where").map(CheckWhere::from),
        )
    }
}

data class ChecksResponse(
    val ranAt: String,
    val built: Boolean,
    val items: List<CheckItem>,
    val errors: Int,
    val warnings: Int,
    val info: Int,
    val ok: Int,
) {
    companion object {
        fun from(j: JSONObject): ChecksResponse {
            val t = j.obj("totals")
            return ChecksResponse(
                ranAt = j.str("ran_at"),
                built = j.optBoolean("built"),
                items = j.rows("items").map(CheckItem::from),
                errors = t.optInt("error"),
                warnings = t.optInt("warning"),
                info = t.optInt("info"),
                ok = t.optInt("ok"),
            )
        }
    }
}

// ------------------------------------------------------------------ Search, Cleaning, Activity, Storage, Home, Admin

data class SearchHit(
    val projectId: Int,
    val project: String,
    val versionId: Int,
    val path: String,
    val line: Int,
    val text: String,
    val marks: List<Pair<Int, Int>>,
) {
    companion object {
        fun from(j: JSONObject): SearchHit {
            val arr = j.optJSONArray("marks") ?: JSONArray()
            val marks = (0 until arr.length()).mapNotNull { i ->
                val pair = arr.optJSONArray(i)
                if (pair != null && pair.length() >= 2) pair.optInt(0) to pair.optInt(1) else null
            }
            return SearchHit(
                projectId = j.optInt("project_id"),
                project = j.str("project"),
                versionId = j.optInt("version_id"),
                path = j.str("path"),
                line = j.optInt("line", 1),
                text = j.str("text"),
                marks = marks,
            )
        }
    }
}

data class SearchResponse(val projects: List<Project>, val hits: List<SearchHit>, val total: Int) {
    companion object {
        fun from(j: JSONObject) = SearchResponse(
            projects = j.rows("projects").map(Project::from),
            hits = j.rows("hits").map(SearchHit::from),
            total = j.optInt("total"),
        )
    }
}

data class Leftover(
    val path: String,
    val size: Long,
    val modifiedAt: String,
    val ext: String,
    val stem: String,
    val computerId: Int,
    val projectId: Int?,
) {
    companion object {
        fun from(j: JSONObject) = Leftover(
            path = j.str("path"),
            size = j.optLong("size"),
            modifiedAt = j.str("modified_at"),
            ext = j.str("ext"),
            stem = j.str("stem"),
            computerId = j.optInt("computer_id"),
            projectId = j.intOrNull("project_id"),
        )
    }
}

data class ComputerLeftovers(val id: Int, val name: String, val files: Int, val bytes: Long, val online: Boolean) {
    companion object {
        fun from(j: JSONObject) = ComputerLeftovers(
            id = j.optInt("id"),
            name = j.str("name"),
            files = j.optInt("files"),
            bytes = j.optLong("bytes"),
            online = j.optBoolean("online"),
        )
    }
}

data class LeftoversResponse(
    val items: List<Leftover>,
    val totalFiles: Int,
    val totalBytes: Long,
    val byComputer: List<ComputerLeftovers>,
) {
    companion object {
        fun from(j: JSONObject): LeftoversResponse {
            val t = j.obj("totals")
            return LeftoversResponse(
                items = j.rows("items").map(Leftover::from),
                totalFiles = t.optInt("files"),
                totalBytes = t.optLong("bytes"),
                byComputer = t.rows("by_computer").map(ComputerLeftovers::from),
            )
        }
    }
}

data class TrashEntry(
    val id: Int,
    val computerId: Int,
    val computer: String,
    val at: String,
    val files: Int,
    val bytes: Long,
    val reason: String,
    val why: String,
    val paths: List<String>,
    val expiresAt: String,
    val projectId: Int?,
    val kind: String,
) {
    companion object {
        fun from(j: JSONObject) = TrashEntry(
            id = j.optInt("id"),
            computerId = j.optInt("computer_id"),
            computer = j.str("computer"),
            at = j.str("at"),
            files = j.optInt("files"),
            bytes = j.optLong("bytes"),
            reason = j.str("reason"),
            why = j.str("why").ifBlank { j.str("reason") },
            paths = j.strings("paths"),
            expiresAt = j.str("expires_at"),
            projectId = j.intOrNull("project_id"),
            kind = j.str("kind", "leftovers"),
        )
    }
}

data class ActivityItem(
    val id: Int,
    val at: String,
    val who: String,
    val via: String,
    val action: String,
    val label: String,
    val target: String,
    val projectId: Int?,
    val canUndo: Boolean,
    val undone: Boolean,
) {
    companion object {
        fun from(j: JSONObject) = ActivityItem(
            id = j.optInt("id"),
            at = j.str("at"),
            who = j.str("who"),
            via = j.str("via"),
            action = j.str("action"),
            label = j.str("label").ifBlank { j.str("action") },
            target = j.str("target"),
            projectId = j.intOrNull("project_id"),
            canUndo = j.optBoolean("can_undo"),
            undone = j.optBoolean("undone"),
        )
    }
}

data class StorageComputer(
    val id: Int,
    val name: String,
    val projectsBytes: Long,
    val figuresBytes: Long,
    val leftoversBytes: Long,
    val trashBytes: Long,
    val buildCacheBytes: Long,
) {
    companion object {
        fun from(j: JSONObject) = StorageComputer(
            id = j.optInt("id"),
            name = j.str("name"),
            projectsBytes = j.optLong("projects_bytes"),
            figuresBytes = j.optLong("figures_bytes"),
            leftoversBytes = j.optLong("leftovers_bytes"),
            trashBytes = j.optLong("trash_bytes"),
            buildCacheBytes = j.optLong("build_cache_bytes"),
        )
    }
}

data class StorageBiggest(val projectId: Int, val title: String, val bytes: Long) {
    companion object {
        fun from(j: JSONObject) = StorageBiggest(j.optInt("project_id"), j.str("title"), j.optLong("bytes"))
    }
}

data class StorageResponse(
    val sources: Long,
    val states: Long,
    val pdfs: Long,
    val thumbs: Long,
    val total: Long,
    val computers: List<StorageComputer>,
    val biggest: List<StorageBiggest>,
) {
    companion object {
        fun from(j: JSONObject): StorageResponse {
            val s = j.obj("server")
            return StorageResponse(
                sources = s.optLong("sources"),
                states = s.optLong("states"),
                pdfs = s.optLong("pdfs"),
                thumbs = s.optLong("thumbs"),
                total = s.optLong("total"),
                computers = j.rows("computers").map(StorageComputer::from),
                biggest = j.rows("biggest").map(StorageBiggest::from),
            )
        }
    }
}

data class HomeCounts(
    val projects: Int,
    val versions: Int,
    val copies: Int,
    val computersOnline: Int,
    val computers: Int,
    val missing: Int,
    val stalePdfs: Int,
    val leftovers: Int,
    val leftoverBytes: Long,
    val suggestions: Int,
) {
    companion object {
        fun from(j: JSONObject) = HomeCounts(
            projects = j.optInt("projects"),
            versions = j.optInt("versions"),
            copies = j.optInt("copies"),
            computersOnline = j.optInt("computers_online"),
            computers = j.optInt("computers"),
            missing = j.optInt("missing"),
            stalePdfs = j.optInt("stale_pdfs"),
            leftovers = j.optInt("leftovers"),
            leftoverBytes = j.optLong("leftover_bytes"),
            suggestions = j.optInt("suggestions"),
        )
    }
}

data class AttentionItem(
    val kind: String,
    val text: String,
    val projectId: Int?,
    val computerId: Int?,
    val count: Int,
) {
    companion object {
        fun from(j: JSONObject) = AttentionItem(
            kind = j.str("kind"),
            text = j.str("text"),
            projectId = j.intOrNull("project_id"),
            computerId = j.intOrNull("computer_id"),
            count = j.optInt("count", 1),
        )
    }
}

data class HomeResponse(
    val counts: HomeCounts,
    val recent: List<Project>,
    val deadlines: List<Project>,
    val attention: List<AttentionItem>,
    val building: List<BuildInfo>,
    val lastScan: ScanInfo?,
) {
    companion object {
        fun from(j: JSONObject) = HomeResponse(
            counts = HomeCounts.from(j.obj("counts")),
            recent = j.rows("recent").map(Project::from),
            deadlines = j.rows("deadlines").map(Project::from),
            attention = j.rows("attention").map(AttentionItem::from),
            building = j.rows("building").map(BuildInfo::from),
            lastScan = j.optObj("last_scan")?.let(ScanInfo::from),
        )
    }
}

data class TemplateItem(
    val id: String,
    val name: String,
    val description: String,
    val kind: String,
    val engine: String,
    val builtin: Boolean,
    val versionId: Int?,
    val coverUrl: String?,
) {
    companion object {
        fun from(j: JSONObject) = TemplateItem(
            id = j.str("id"),
            name = j.str("name"),
            description = j.str("description"),
            kind = j.str("kind"),
            engine = j.str("engine", "pdflatex"),
            builtin = j.optBoolean("builtin", true),
            versionId = j.intOrNull("version_id"),
            coverUrl = j.optStr("cover_url"),
        )
    }
}

data class PersonAdmin(
    val id: Int,
    val email: String,
    val name: String,
    val role: String,
    val disabled: Boolean,
    val computers: Int,
    val projects: Int,
    val versions: Int,
    val bytes: Long,
    val guestBytes: Long,
    val keys: Int,
    val quotaMb: Int,
) {
    companion object {
        fun from(j: JSONObject) = PersonAdmin(
            id = j.optInt("id"),
            email = j.str("email"),
            name = j.str("name"),
            role = j.str("role", "member"),
            disabled = j.optBoolean("disabled"),
            computers = j.optInt("computers"),
            projects = j.optInt("projects"),
            versions = j.optInt("versions"),
            bytes = j.optLong("bytes"),
            guestBytes = j.optLong("guest_bytes"),
            keys = j.optInt("keys"),
            quotaMb = j.optInt("quota_mb"),
        )
    }
}

data class InviteAdmin(
    val id: Int,
    val email: String?,
    val role: String,
    val createdAt: String,
    val expiresAt: String,
    val invitedBy: String,
) {
    companion object {
        fun from(j: JSONObject) = InviteAdmin(
            id = j.optInt("id"),
            email = j.optStr("email"),
            role = j.str("role", "member"),
            createdAt = j.str("created_at"),
            expiresAt = j.str("expires_at"),
            invitedBy = j.str("invited_by"),
        )
    }
}

data class PeopleResponse(val people: List<PersonAdmin>, val invites: List<InviteAdmin>) {
    companion object {
        fun from(j: JSONObject) = PeopleResponse(
            people = j.rows("people").map(PersonAdmin::from),
            invites = j.rows("invites").map(InviteAdmin::from),
        )
    }
}

data class AiState(
    val enabled: Boolean,
    val reachable: Boolean?,
    val urlSet: Boolean,
    val model: String,
    val modelReady: Boolean,
) {
    val available: Boolean get() = enabled && (reachable != false)

    companion object {
        fun from(j: JSONObject) = AiState(
            enabled = j.optBoolean("enabled"),
            reachable = if (j.isNull("reachable") || !j.has("reachable")) null else j.optBoolean("reachable"),
            urlSet = j.optBoolean("url_set"),
            model = j.str("model"),
            modelReady = j.optBoolean("model_ready"),
        )
    }
}

data class AiPatch(
    val path: String,
    val startLine: Int,
    val endLine: Int,
    val before: String,
    val after: String,
) {
    companion object {
        fun from(j: JSONObject) = AiPatch(
            path = j.str("path"),
            startLine = j.optInt("start_line", 1),
            endLine = j.optInt("end_line", 1),
            before = j.str("before"),
            after = j.str("after"),
        )
    }
}

data class AiExplainResult(val explanation: String, val patch: AiPatch?, val model: String) {
    companion object {
        fun from(j: JSONObject) = AiExplainResult(
            explanation = j.str("explanation"),
            patch = j.optObj("patch")?.let(AiPatch::from),
            model = j.str("model"),
        )
    }
}

data class AiAskPlace(val path: String, val line: Int, val text: String) {
    companion object {
        fun from(j: JSONObject) = AiAskPlace(j.str("path"), j.optInt("line", 1), j.str("text"))
    }
}

data class AiAskResult(val answer: String, val places: List<AiAskPlace>, val model: String) {
    companion object {
        fun from(j: JSONObject) = AiAskResult(
            answer = j.str("answer"),
            places = j.rows("places").map(AiAskPlace::from),
            model = j.str("model"),
        )
    }
}

// ------------------------------------------------------------------ Pure logic helpers

enum class DeadlineUrgency { NONE, OVERDUE, SOON, UPCOMING }

data class DeadlineDisplay(val text: String, val daysLeft: Long, val urgency: DeadlineUrgency)

fun describeDeadline(deadline: String?, today: LocalDate = LocalDate.now()): DeadlineDisplay? {
    if (deadline.isNullOrBlank()) return null
    val date = runCatching { LocalDate.parse(deadline.trim()) }.getOrNull() ?: return null
    val days = ChronoUnit.DAYS.between(today, date)
    return when {
        days < -1 -> DeadlineDisplay("${-days} days overdue", days, DeadlineUrgency.OVERDUE)
        days == -1L -> DeadlineDisplay("1 day overdue", days, DeadlineUrgency.OVERDUE)
        days == 0L -> DeadlineDisplay("Due today", 0, DeadlineUrgency.SOON)
        days == 1L -> DeadlineDisplay("Due tomorrow", 1, DeadlineUrgency.SOON)
        days <= 7L -> DeadlineDisplay("Due in $days days", days, DeadlineUrgency.SOON)
        days <= 30L -> DeadlineDisplay("Due in $days days", days, DeadlineUrgency.UPCOMING)
        else -> {
            val fmt = if (date.year == today.year) "d MMM" else "d MMM yyyy"
            DeadlineDisplay("Due ${date.format(DateTimeFormatter.ofPattern(fmt))}", days, DeadlineUrgency.UPCOMING)
        }
    }
}

/** "Due in 5 days", but only for a deadline that is close and still ahead: the library doesn't nag about the rest. */
fun dueSoon(deadline: String?, today: LocalDate = LocalDate.now()): String? =
    describeDeadline(deadline, today)?.takeIf { it.daysLeft in 0..14 }?.text

fun statusWord(status: String): String = when (status) {
    "review" -> "In review"
    else -> status.replaceFirstChar { it.uppercase() }
}

/** A document on a board. [plate] is the conference it is for, on the first of that conference's papers only. */
data class ShelvedDoc(val project: Project, val plate: String?)

/** On a shelf, papers for the same conference or journal stand together; otherwise the order stays as it was. */
fun standTogether(projects: List<Project>): List<ShelvedDoc> =
    projects.groupBy { it.venue?.trim()?.lowercase()?.ifEmpty { null } ?: "#${it.id}" }.values
        .flatMap { group -> group.mapIndexed { i, p -> ShelvedDoc(p, p.venue?.trim()?.ifEmpty { null }.takeIf { i == 0 }) } }

fun isDeadlineReminderWindow(daysLeft: Long): Boolean = daysLeft == 7L || daysLeft == 1L || daysLeft == 0L

fun formatBytes(bytes: Long): String {
    if (bytes < 0) return "0 B"
    if (bytes < 1024) return "$bytes B"
    val kb = bytes / 1024.0
    if (kb < 1024) return String.format("%.1f KB", kb)
    val mb = kb / 1024.0
    if (mb < 1024) return String.format("%.1f MB", mb)
    return String.format("%.2f GB", mb / 1024.0)
}

fun relativeTime(iso: String?, now: Instant = Instant.now()): String {
    if (iso.isNullOrBlank()) return ""
    val t = runCatching { Instant.parse(iso) }.getOrNull() ?: return iso
    val secs = ChronoUnit.SECONDS.between(t, now)
    return when {
        secs < 45 -> "just now"
        secs < 3600 -> "${secs / 60}m ago"
        secs < 86400 -> "${secs / 3600}h ago"
        secs < 86400 * 7 -> "${secs / 86400}d ago"
        else -> DateTimeFormatter.ofPattern("d MMM").withZone(ZoneId.systemDefault()).format(t)
    }
}

fun parseInviteLink(input: String): Pair<String?, String>? {
    val s = input.trim()
    if (s.isEmpty()) return null
    val marker = "/#/join/"
    val idx = s.indexOf(marker)
    if (idx >= 0) {
        val before = s.substring(0, idx).removeSuffix("/app").trimEnd('/')
        val tok = s.substring(idx + marker.length).substringBefore('?').substringBefore('/').trim()
        if (tok.isEmpty()) return null
        return (before.takeIf { it.startsWith("http://") || it.startsWith("https://") }) to tok
    }
    if (!s.contains("://") && !s.contains(" ") && s.length >= 8) {
        return null to s
    }
    return null
}

/** Map build problems to 1-based line numbers for a given file path. */
fun mapProblemsToLines(problems: List<Problem>, currentPath: String): Map<Int, List<Problem>> {
    val normalized = currentPath.removePrefix("./")
    val out = linkedMapOf<Int, MutableList<Problem>>()
    for (p in problems) {
        val pPath = p.path?.removePrefix("./") ?: continue
        val matches = pPath == normalized || normalized.endsWith("/$pPath") || pPath.endsWith("/$normalized")
        if (matches && p.line != null && p.line > 0) {
            out.getOrPut(p.line) { mutableListOf() }.add(p)
        }
    }
    return out
}

/** Apply an AI patch to source text, validating the before snippet or line window. */
fun applyAiPatch(source: String, patch: AiPatch): String? {
    if (patch.before.isNotEmpty() && source.contains(patch.before)) {
        return source.replaceFirst(patch.before, patch.after)
    }
    val lines = source.split("\n")
    val startIdx = (patch.startLine - 1).coerceIn(0, lines.size)
    val endIdx = patch.endLine.coerceIn(startIdx, lines.size)
    if (startIdx >= lines.size && patch.startLine > lines.size + 1) return null
    val replacement = if (patch.after.isEmpty()) emptyList() else patch.after.split("\n")
    val merged = buildList {
        addAll(lines.subList(0, startIdx))
        addAll(replacement)
        if (endIdx < lines.size) addAll(lines.subList(endIdx, lines.size))
    }
    return merged.joinToString("\n")
}

/** One place where two copies of a file differ: the line it starts at in [mine], and the words. */
data class Difference(val line: Int, val spans: List<DiffSpan>)

/** The places where the computer's copy and mine differ, line by line; the unchanged rest is left out. */
fun differences(theirs: String, mine: String): List<Difference> {
    if (theirs == mine) return emptyList()
    val a = theirs.split("\n")
    val b = mine.split("\n")
    var head = 0
    while (head < a.size && head < b.size && a[head] == b[head]) head++
    var tail = 0
    while (tail < a.size - head && tail < b.size - head && a[a.size - 1 - tail] == b[b.size - 1 - tail]) tail++
    val n = a.size - head - tail
    val m = b.size - head - tail
    fun place(i0: Int, i1: Int, j0: Int, j1: Int) = Difference(
        head + j0 + 1,
        wordDiff(a.subList(head + i0, head + i1).joinToString("\n"), b.subList(head + j0, head + j1).joinToString("\n")),
    )
    if (n.toLong() * m > 4_000_000L) return listOf(place(0, n, 0, m))
    val dp = Array(n + 1) { IntArray(m + 1) }
    for (i in n - 1 downTo 0) for (j in m - 1 downTo 0) {
        dp[i][j] = if (a[head + i] == b[head + j]) dp[i + 1][j + 1] + 1 else maxOf(dp[i + 1][j], dp[i][j + 1])
    }
    val out = mutableListOf<Difference>()
    var i = 0
    var j = 0
    while (i < n || j < m) {
        if (i < n && j < m && a[head + i] == b[head + j]) { i++; j++; continue }
        val i0 = i
        val j0 = j
        while ((i < n || j < m) && !(i < n && j < m && a[head + i] == b[head + j])) {
            if (j < m && (i == n || dp[i][j + 1] >= dp[i + 1][j])) j++ else i++
        }
        out += place(i0, i, j0, j)
    }
    return out
}

/** Token-level word diff for AI rewrite and conflict previews. */
fun wordDiff(before: String, after: String): List<DiffSpan> {
    if (before == after) return if (before.isEmpty()) emptyList() else listOf(DiffSpan("eq", before))
    val tokRegex = Regex("""\\[A-Za-z]+|\s+|\w+|[^\s\w\\]""")
    val a = tokRegex.findAll(before).map { it.value }.toList()
    val b = tokRegex.findAll(after).map { it.value }.toList()
    if (a.size.toLong() * b.size > 2_000_000L) {
        return buildList {
            if (before.isNotEmpty()) add(DiffSpan("del", before))
            if (after.isNotEmpty()) add(DiffSpan("add", after))
        }
    }
    val n = a.size
    val m = b.size
    val dp = Array(n + 1) { IntArray(m + 1) }
    for (i in n - 1 downTo 0) {
        for (j in m - 1 downTo 0) {
            dp[i][j] = if (a[i] == b[j]) dp[i + 1][j + 1] + 1 else maxOf(dp[i + 1][j], dp[i][j + 1])
        }
    }
    val raw = mutableListOf<DiffSpan>()
    var i = 0
    var j = 0
    while (i < n || j < m) {
        when {
            i < n && j < m && a[i] == b[j] -> {
                raw.add(DiffSpan("eq", a[i]))
                i++; j++
            }
            j < m && (i == n || dp[i][j + 1] >= dp[i + 1][j]) -> {
                raw.add(DiffSpan("add", b[j]))
                j++
            }
            else -> {
                raw.add(DiffSpan("del", a[i]))
                i++
            }
        }
    }
    // Read like an edit, not like a shredder: a run of changed words is one removal followed by one addition,
    // with the spaces between them inside it.
    val merged = mutableListOf<DiffSpan>()
    val del = StringBuilder()
    val add = StringBuilder()
    fun flush() {
        if (del.isNotEmpty()) merged.add(DiffSpan("del", del.toString()))
        if (add.isNotEmpty()) merged.add(DiffSpan("add", add.toString()))
        del.clear()
        add.clear()
    }
    for ((k, span) in raw.withIndex()) {
        when (span.type) {
            "del" -> del.append(span.text)
            "add" -> add.append(span.text)
            else -> {
                val between = del.isNotEmpty() && add.isNotEmpty() && span.text.isBlank() && raw.getOrNull(k + 1)?.type in setOf("del", "add")
                if (between) {
                    del.append(span.text)
                    add.append(span.text)
                } else {
                    flush()
                    val last = merged.lastOrNull()
                    if (last?.type == "eq") merged[merged.lastIndex] = DiffSpan("eq", last.text + span.text) else merged.add(span)
                }
            }
        }
    }
    flush()
    return merged
}
