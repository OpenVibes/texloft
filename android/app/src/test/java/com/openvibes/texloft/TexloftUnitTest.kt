package com.openvibes.texloft

import java.nio.file.Files
import java.time.LocalDate
import org.json.JSONObject
import androidx.compose.ui.geometry.Offset
import org.junit.Assert.*
import org.junit.Test

class TexloftUnitTest {
    private fun sample(name: String): JSONObject {
        val stream = javaClass.classLoader!!.getResourceAsStream(name)
            ?: error("Missing test sample $name")
        return JSONObject(stream.bufferedReader().readText())
    }

    // ------------------------------------------------------------------ 1. JSON models vs demo samples

    @Test
    fun parsesAllDemoJsonSamples() {
        val auth = AuthState.from(sample("auth_state.json"))
        assertTrue(auth.passwordMin >= 8)
        assertTrue(auth.version.isNotBlank())

        val home = HomeResponse.from(sample("home.json"))
        assertTrue(home.counts.projects > 0)
        assertTrue(home.recent.isNotEmpty())
        assertTrue(home.deadlines.isNotEmpty())
        assertTrue(home.attention.isNotEmpty())

        val projList = ProjectListResponse.from(sample("projects.json"))
        assertEquals(projList.total, projList.projects.size)
        assertTrue(projList.facets.kinds.isNotEmpty())

        val detail = ProjectDetail.from(sample("project_detail.json"))
        assertTrue(detail.project.title.isNotBlank())
        assertTrue(detail.versions.isNotEmpty())

        val version = Version.from(sample("version_detail.json").obj("version"))
        assertTrue(version.root.endsWith(".tex"))
        assertTrue(version.outline.isNotEmpty())

        val files = FilesResponse.from(sample("files.json"))
        assertTrue(files.files.isNotEmpty())
        assertTrue(files.used > 0)
        fun shared(kind: String, mime: String) = VersionFile.from(
            JSONObject("""{"path":"a","kind":"$kind","mime":"$mime","editable":false,"stored":true}"""),
        )
        assertTrue(shared("root", "text/x-tex").readable) // a viewer can read the source
        assertFalse(shared("figure", "image/png").readable)

        val refs = ReferencesResponse.from(sample("references.json"))
        assertTrue(refs.entries.isNotEmpty())
        assertEquals(refs.entries.size, refs.totalEntries)

        val checks = ChecksResponse.from(sample("checks.json"))
        assertTrue(checks.items.isNotEmpty())
        assertTrue(checks.ranAt.isNotBlank())

        val moments = sample("timeline.json").rows("moments").map(Moment::from)
        assertTrue(moments.size >= 2)

        val compare = CompareResult.from(sample("compare.json"))
        assertTrue(compare.files.isNotEmpty())
        assertTrue(compare.hunks.isNotEmpty())
        assertTrue(compare.hunks.any { h -> h.rows.any { it.spans.isNotEmpty() } })

        val search = SearchResponse.from(sample("search.json"))
        assertTrue(search.hits.isNotEmpty())

        val leftovers = LeftoversResponse.from(sample("leftovers.json"))
        assertTrue(leftovers.totalFiles > 0)
        assertTrue(leftovers.byComputer.isNotEmpty())

        val computers = sample("computers.json").rows("computers").map(Computer::from)
        assertTrue(computers.isNotEmpty())

        val suggestions = sample("suggestions.json").rows("suggestions").map(Suggestion::from)
        assertNotNull(suggestions)

        val activity = sample("activity.json").rows("activity").map(ActivityItem::from)
        assertNotNull(activity)

        val storage = StorageResponse.from(sample("storage.json"))
        assertTrue(storage.total >= 0)
        assertTrue(storage.biggest.isNotEmpty())

        val people = PeopleResponse.from(sample("people.json"))
        assertTrue(people.people.isNotEmpty())

        val templates = sample("templates.json").rows("templates").map(TemplateItem::from)
        assertTrue(templates.isNotEmpty())

        val builds = sample("builds.json").rows("builds").map(BuildInfo::from)
        assertTrue(builds.isNotEmpty())

        val buildDetail = BuildInfo.from(sample("build_detail.json").obj("build"))
        assertTrue(buildDetail.id > 0)
        assertTrue(buildDetail.engine.isNotBlank())
    }

    // ------------------------------------------------------------------ 2. Diff, Problem mapping, AI patch

    @Test
    fun wordDiffProducesExactReconstructionAndMinimalSpans() {
        val before = "We measure \\alpha tidal lag in six harbours."
        val after = "We measure \\beta tidal phase lag in seven harbours."
        val spans = wordDiff(before, after)
        val reconstructedBefore = spans.filter { it.type != "add" }.joinToString("") { it.text }
        val reconstructedAfter = spans.filter { it.type != "del" }.joinToString("") { it.text }
        assertEquals(before, reconstructedBefore)
        assertEquals(after, reconstructedAfter)
        assertTrue(spans.any { it.type == "del" && it.text.contains("\\alpha") })
        assertTrue(spans.any { it.type == "add" && it.text.contains("\\beta") })
    }

    @Test
    fun problemMappingAndAiPatchWorkAccurately() {
        val problems = listOf(
            Problem(0, "error", "./sections/intro.tex", 14, "Undefined control sequence", null, null, null, null),
            Problem(1, "warning", "sections/intro.tex", 14, "Overfull hbox", null, null, null, 7.2),
            Problem(2, "error", "other.tex", 5, "Missing $", null, null, null, null),
        )
        val mapped = mapProblemsToLines(problems, "sections/intro.tex")
        assertEquals(1, mapped.size)
        assertEquals(2, mapped[14]?.size)

        val src = "line1\n\\textbf{broken\nline3"
        val patch = AiPatch("main.tex", 2, 2, "\\textbf{broken", "\\textbf{fixed}")
        assertEquals("line1\n\\textbf{fixed}\nline3", applyAiPatch(src, patch))
    }

    // ------------------------------------------------------------------ 3. LRU disk cache

    @Test
    fun lruCacheEvictsLeastRecentlyUsedAndRespectsPins() {
        val dir = Files.createTempDirectory("texloft-lru").toFile()
        try {
            val cache = LruDiskCache(dir, maxBytes = 100L)
            cache.put("a", ByteArray(40) { 1 }, pinned = false, nowMs = 1000)
            cache.put("b", ByteArray(40) { 2 }, pinned = true, nowMs = 2000)
            // Touch "a" so it is newer than "b", then insert "c" (40 bytes) -> total 120 > 100
            // "a" is unpinned so it should be evicted before pinned "b"!
            cache.getBytes("a", nowMs = 3000)
            cache.put("c", ByteArray(40) { 3 }, pinned = false, nowMs = 4000)

            assertFalse(cache.has("a"))
            assertTrue(cache.has("b"))
            assertTrue(cache.has("c"))
            assertEquals(80L, cache.totalBytes())

            // Reload from disk preserves index
            val reloaded = LruDiskCache(dir, maxBytes = 100L)
            assertTrue(reloaded.has("b"))
            assertTrue(reloaded.has("c"))

            // Lowering limit evicts down to cap
            reloaded.setLimit(45L)
            assertTrue(reloaded.totalBytes() <= 45L)
        } finally {
            dir.deleteRecursively()
        }
    }

    // ------------------------------------------------------------------ 4. Offline draft rules

    @Test
    fun offlineDraftStoreAndConflictClassification() {
        val dir = Files.createTempDirectory("texloft-drafts").toFile()
        try {
            val store = OfflineDraftStore(dir)
            val draft = OfflineDraft(17, "tides.tex", "edited text", baseSha = "sha-old", updatedAtMs = 5000L)
            store.put(draft)
            assertEquals(draft, store.get(17, "tides.tex"))

            // Same base SHA on server -> safe to save
            assertEquals(DraftSyncAction.CAN_SAVE, classifyDraftSync(draft, "sha-old", "original text"))
            // Different SHA and different text -> conflict!
            assertEquals(DraftSyncAction.CONFLICT, classifyDraftSync(draft, "sha-new", "remote edit"))
            // Unknown starting point -> never overwrite silently
            assertEquals(DraftSyncAction.CONFLICT, classifyDraftSync(draft.copy(baseSha = null), "sha-new", "remote edit"))
            // Identical text already on server -> already synced
            assertEquals(DraftSyncAction.ALREADY_SYNCED, classifyDraftSync(draft, "sha-new", "edited text"))

            store.remove(17, "tides.tex")
            assertNull(store.get(17, "tides.tex"))
        } finally {
            dir.deleteRecursively()
        }
    }

    // ------------------------------------------------------------------ 5. LaTeX highlighting tokenizer

    @Test
    fun latexTokenizerCoversWholeTextAndClassifiesConstructs() {
        val tex = """
            % A comment line
            \begin{equation}
              E = mc^2 \% not a comment
            \end{equation}
            Inline ${'$'}x_1 + y_2${'$'} and \textbf{bold}.
        """.trimIndent()
        val tokens = tokenizeLatex(tex)
        assertTrue(tokens.isNotEmpty())
        // Verify contiguous non-overlapping full coverage
        assertEquals(0, tokens.first().start)
        assertEquals(tex.length, tokens.last().end)
        for (i in 1 until tokens.size) {
            assertEquals(tokens[i - 1].end, tokens[i].start)
        }
        assertEquals(TexTokenKind.COMMENT, tokens.first().kind)
        assertTrue(tokens.any { it.kind == TexTokenKind.ENV && tex.substring(it.start, it.end) == "equation" })
        assertTrue(tokens.any { it.kind == TexTokenKind.COMMAND && tex.substring(it.start, it.end) == "\\textbf" })
        assertTrue(tokens.any { it.kind == TexTokenKind.MATH && tex.substring(it.start, it.end).contains("x_1") })
        // Escaped \% must NOT turn rest of line into COMMENT
        assertFalse(tokens.any { it.kind == TexTokenKind.COMMENT && tex.substring(it.start, it.end).contains("not a comment") })
    }

    // ------------------------------------------------------------------ 6. Deadlines & Invite parsing

    @Test
    fun deadlineTextsAndReminderWindows() {
        val today = LocalDate.of(2026, 12, 15)
        assertEquals("Due today", describeDeadline("2026-12-15", today)?.text)
        assertEquals("Due tomorrow", describeDeadline("2026-12-16", today)?.text)
        assertEquals("Due in 5 days", describeDeadline("2026-12-20", today)?.text)
        assertEquals("1 day overdue", describeDeadline("2026-12-14", today)?.text)
        assertEquals("3 days overdue", describeDeadline("2026-12-12", today)?.text)
        assertEquals(DeadlineUrgency.OVERDUE, describeDeadline("2026-12-12", today)?.urgency)
        assertEquals(DeadlineUrgency.SOON, describeDeadline("2026-12-22", today)?.urgency)
        assertTrue(isDeadlineReminderWindow(7))
        assertTrue(isDeadlineReminderWindow(1))
        assertFalse(isDeadlineReminderWindow(4))
        assertNull(describeDeadline(null, today))
        assertNull(describeDeadline("not-a-date", today))
    }

    @Test
    fun inviteLinkAndServerNormalization() {
        val parsed = parseInviteLink("http://100.64.0.1:8950/app/#/join/inv_abc12345")
        assertEquals("http://100.64.0.1:8950", parsed?.first)
        assertEquals("inv_abc12345", parsed?.second)

        val bare = parseInviteLink("inv_rawtoken99")
        assertNull(bare?.first)
        assertEquals("inv_rawtoken99", bare?.second)

        assertEquals("http://100.64.0.1:8950", Api.normalize("100.64.0.1:8950/"))
        assertEquals("https://texloft.example.com", Api.normalize("https://texloft.example.com/"))
    }

    @Test
    fun aRunningBuildIsDescribedInWords() {
        assertEquals("Loading packages", buildStep(null))
        assertEquals("Loading packages", buildStep("(/usr/share/texlive/texmf-dist/tex/generic/pgf/frontendlayer/tikz.code.tex)"))
        assertEquals("Setting page 12", buildStep("applying rule 'pdflatex'...\n[1{map}] [2] [11] [12 <./plot.pdf>]"))
        assertEquals("Sorting the references", buildStep("applying rule 'pdflatex'...\n[1] [2]\nLatexmk: applying rule 'bibtex tides'...\n"))
        assertEquals("Loading packages", buildStep("[7]\nLatexmk: applying rule 'pdflatex'...\n(./tides.aux)"))
        assertEquals("1 warning", problemWords(0, 1))
        assertEquals("2 errors, 3 warnings", problemWords(2, 3))
    }

    @Test
    fun undoPutsTheCursorWhereTheTextChanged() {
        assertEquals(4, changeEnd("one X two", "one two"))
        assertEquals(6, changeEnd("one two", "one X two"))
        assertEquals(0, changeEnd("", ""))
        assertEquals(3, changeEnd("aaaa", "aaa"))
        assertEquals(4, changeEnd("aaa", "aaaa"))
    }

    @Test
    fun aConflictListsOnlyThePlacesThatDiffer() {
        val base = (1..900).map { "line $it of the paper" }
        val theirs = base.toMutableList().also { it[3] = "line 4 of their paper"; it.add(500, "added there") }.joinToString("\n")
        val mine = base.toMutableList().also { it[2] = "line 3 of my paper" }.joinToString("\n")
        val d = differences(theirs, mine)
        assertEquals(2, d.size)
        assertEquals(3, d[0].line)
        assertTrue(d[0].spans.any { it.type == "add" && "my" in it.text })
        assertTrue(d[0].spans.any { it.type == "del" && "their" in it.text })
        assertEquals(listOf(DiffSpan("del", "added there")), d[1].spans)
        assertEquals(emptyList<Difference>(), differences(mine, mine))
        assertEquals(1, differences("", "new").size)
    }

    @Test
    fun onAShelfPapersForOneConferenceStandTogether() {
        val base = ProjectListResponse.from(sample("projects.json")).projects.first()
        fun paper(id: Int, venue: String?) = base.copy(id = id, venue = venue)
        val docs = standTogether(listOf(paper(1, "PerCom 2027"), paper(2, null), paper(3, "WONS 2027"), paper(4, "percom 2027 "), paper(5, "")))
        assertEquals(listOf(1, 4, 2, 3, 5), docs.map { it.project.id })
        assertEquals(listOf("PerCom 2027", null, null, "WONS 2027", null), docs.map { it.plate })
    }

    @Test
    fun onlyACloseDeadlineAheadIsWorthAWord() {
        val today = LocalDate.of(2026, 12, 25)
        assertEquals("Due in 11 days", dueSoon("2027-01-05", today))
        assertEquals("Due today", dueSoon("2026-12-25", today))
        assertEquals(null, dueSoon("2026-12-19", today))
        assertEquals(null, dueSoon("2027-02-05", today))
        assertEquals(null, dueSoon(null, today))
    }

    // ------------------------------------------------------------------ Selected PDF text

    /** Lines 12 points apart, each from [left] to the given right edge. */
    private fun lines(vararg rights: Int, left: Float = 48f) =
        rights.mapIndexed { i, r -> TextBox(left, 100f + 12 * i, r.toFloat(), 110f + 12 * i) }

    @Test
    fun copiedLinesRunOnAndSplitWordsAreWhole() {
        val raw = "crews\r\nworking inside harbours depend on hull inspec-\r\ntions. National tide tables"
        assertEquals(
            "crews working inside harbours depend on hull inspections. National tide tables",
            flowText(raw, lines(300, 300, 190)),
        )
        assertEquals("one line", flowText("one line\r\n", lines(100)))
    }

    @Test
    fun copiedTextKeepsTheBreaksThatMeanSomething() {
        // The first paragraph ends half way across the column, so the next line starts a new one.
        val raw = "We measure the tide\r\nin six harbours.\r\nThe second paragraph\r\ngoes on here"
        assertEquals("We measure the tide in six harbours.\nThe second paragraph goes on here", flowText(raw, lines(300, 150, 300, 200)))
    }

    @Test
    fun hyphenStaysWhenTheWordIsWrittenWithOneElsewhere() {
        val boxes = lines(300, 300)
        assertEquals("a low-cost sensor", flowText("a low-\r\ncost sensor", boxes, "Low-Cost Pressure Arrays"))
        assertEquals("a lowcost sensor", flowText("a low-\r\ncost sensor", boxes))
        assertEquals("pages 12-14", flowText("pages 12-\r\n14", boxes))
    }

    @Test
    fun readerMapGoesToThePageAndBack() {
        val sizes = listOf(612 to 792, 612 to 792)
        val slots = listOf(PageSlot(0, -400f, 1320f), PageSlot(1, 930f, 1320f))
        for ((zoom, pan) in listOf(1f to Offset.Zero, 2.2f to Offset(-150f, 90f))) {
            val map = ReaderMap(1080f, 1600f, 30f, 1020f, zoom, pan, slots, sizes)
            val at = PagePoint(1, 200f, 300f)
            val back = map.toPage(map.toScreen(at)!!)!!
            assertEquals(1, back.page)
            assertEquals(at.x, back.x, .05f)
            assertEquals(at.y, back.y, .05f)
        }
        val plain = ReaderMap(1080f, 1600f, 30f, 1020f, 1f, Offset.Zero, slots, sizes)
        assertEquals(null, plain.toScreen(PagePoint(5, 0f, 0f)))
        assertEquals(PagePoint(0, 0f, 791f), plain.toPage(Offset(0f, 921f)))      // the gap belongs to the nearer page
    }

    @Test
    fun anOldPdfIsNeverTakenForTheNewestOne() {
        val dir = Files.createTempDirectory("texloft-pdf").toFile()
        try {
            val repo = OfflineRepo(dir, 1_000_000L)
            repo.putPdf(7, "old", byteArrayOf(1))
            assertEquals(null, repo.getPdf(7, "new"))
            assertEquals(1, repo.latestPdf(7)!!.readBytes()[0].toInt())
            repo.putPdf(7, "new", byteArrayOf(2))
            assertEquals(2, repo.getPdf(7, "new")!!.readBytes()[0].toInt())
            assertEquals(2, repo.latestPdf(7)!!.readBytes()[0].toInt())
        } finally {
            dir.deleteRecursively()
        }
    }
}
