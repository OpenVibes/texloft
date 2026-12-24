"""Tests for texloft_server.grouping covering all real-world shapes (a-i) and scale."""

from datetime import datetime, timezone
import hashlib
import time

from texloft_server.grouping import (
    Doc,
    Pair,
    Rules,
    Verdict,
    core_name,
    group,
    looks_like_template,
    pair_score,
    title_for,
)


def _sha(text: str, salt: str = "") -> str:
    return hashlib.sha256((salt + text).encode("utf-8")).hexdigest()


def _make_doc(
    doc_id: int,
    path: str,
    text: str,
    *,
    title: str = "",
    kind: str = "paper",
    document_class: str = "article",
    modified_at: float = 1_700_000_000.0,
    sections: list[str] | None = None,
    abstract: str = "",
    project_id: int | None = None,
    used_as_figure: bool = False,
    computer_id: int = 1,
    sha: str | None = None,
) -> Doc:
    return Doc(
        id=doc_id,
        computer_id=computer_id,
        path=path,
        closure_sha=sha if sha is not None else _sha(text, salt=path),
        modified_at=modified_at,
        title=title,
        authors=["Mira Solberg"],
        kind=kind,
        document_class=document_class,
        abstract=abstract,
        sections=sections or [],
        text=text,
        words=len(text.split()),
        git_repo=None,
        project_id=project_id,
        used_as_figure=used_as_figure,
    )


def _paragraphs(topic_words: list[str], count: int) -> list[str]:
    """Generate distinct topic-specific paragraphs without cross-topic 5-gram collisions."""
    out: list[str] = []
    n = len(topic_words)
    for i in range(count):
        w = [topic_words[(i + k) % n] for k in range(8)]
        out.append(
            f"Section {i + 1} {w[0]} {w[1]} measurements across {w[2]} sites "
            f"show {w[3]} variance under {w[4]} conditions while {w[5]} records "
            f"track {w[6]} stability and {w[7]} calibration index {i + 10}."
        )
    return out


# --- Core name & labels ---


def test_core_name_and_labels():
    c, m = core_name("papers/wave2027_draft12.tex")
    assert c == "wave2027"
    assert m["draft"] == 12
    assert m["backup"] is False

    c, m = core_name("papers/main_v4_before_ai_rewrite.tex")
    assert c == "main"
    assert m["version"] == 4
    assert m["note"] == "before ai rewrite"

    c, m = core_name("paper/v4backup/paper.tex")
    assert c == "paper"
    assert m["backup"] is True
    assert m["folder_version"] == 4
    assert m["base_dir"] == "paper"

    c, m = core_name("docs/report.committed.tex")
    assert c == "report"
    assert m["committed"] is True

    c, m = core_name("docs/notes (1).tex")
    assert c == "notes"
    assert m["copy_num"] == 1


# --- Shape (a): one folder with wave2027 drafts + main_v* family + telemetry-v5 ---


def test_shape_a_drafts_main_family_and_judge():
    wave_vocab = [
        "tidal", "harbour", "breakwater", "pressure", "transducer",
        "estuary", "harmonic", "bathymetry", "resonance", "mooring",
    ]
    wave_paras = _paragraphs(wave_vocab, 24)
    base_time = 1_700_000_000.0
    docs: list[Doc] = []
    next_id = 1

    # wave2027_draft1 .. draft15 growing progressively
    for dnum in range(1, 16):
        body = "\n".join(wave_paras[: 4 + dnum])
        # Deliberately perturb mtime of draft10 to be slightly earlier than draft9
        # to prove explicit draft numbers order draft10 after draft9.
        mt = base_time + dnum * 86400
        if dnum == 10:
            mt = base_time + 8.5 * 86400
        docs.append(
            _make_doc(
                next_id,
                f"Papers/wave/wave2027_draft{dnum}.tex",
                body,
                title="Wave Spectral Modelling in Sheltered Basins",
                modified_at=mt,
            )
        )
        next_id += 1

    # Final wave2027.tex
    final_wave_id = next_id
    docs.append(
        _make_doc(
            final_wave_id,
            "Papers/wave/wave2027.tex",
            "\n".join(wave_paras),
            title="Wave Spectral Modelling in Sheltered Basins",
            modified_at=base_time + 20 * 86400,
        )
    )
    next_id += 1

    # main* family: earlier title, ~35% shared text with wave2027
    early_vocab = [
        "coastal", "channel", "barometer", "salinity", "current",
        "siltation", "pier", "float", "calibrator", "gauge",
    ]
    early_paras = _paragraphs(early_vocab, 16)
    shared_slice = wave_paras[:8]  # ~35% of the combined 24 paragraphs
    main_family_specs = [
        ("main.tex", 1.0, early_paras[:10] + shared_slice[:6]),
        ("main_v2.tex", 2.0, early_paras[:11] + shared_slice[:7]),
        ("main_v3.tex", 3.0, early_paras[:12] + shared_slice[:8]),
        ("main_v4_before_ai_rewrite.tex", 4.0, early_paras[:13] + shared_slice[:8]),
        ("main_v4.tex", 5.0, early_paras[:14] + shared_slice[:8]),
    ]
    main_ids: dict[str, int] = {}
    for fname, day, paras in main_family_specs:
        main_ids[fname] = next_id
        docs.append(
            _make_doc(
                next_id,
                f"Papers/wave/{fname}",
                "\n".join(paras),
                title="Preliminary Coastal Gauge Notes",
                modified_at=base_time + day * 3600,
            )
        )
        next_id += 1

    # Unrelated telemetry-v5.tex in the same folder
    telem_vocab = [
        "satellite", "uplink", "packet", "antenna", "downlink",
        "transponder", "orbital", "beacons", "checksum", "payload",
    ]
    telem_id = next_id
    docs.append(
        _make_doc(
            telem_id,
            "Papers/wave/telemetry-v5.tex",
            "\n".join(_paragraphs(telem_vocab, 15)),
            title="Autonomous Buoy Telemetry Protocol",
            modified_at=base_time + 12 * 86400,
        )
    )

    # 1. Without a judge: wave drafts+final are one project, main* is separate with a merge suggestion
    res_no_judge = group(docs, Rules())
    assert len(res_no_judge.clusters) == 3

    wave_cluster = next(c for c in res_no_judge.clusters if final_wave_id in c["doc_ids"])
    assert len(wave_cluster["doc_ids"]) == 16
    assert wave_cluster["main"] == final_wave_id
    # Verify draft10 comes after draft9 and final is last
    labels_in_order = [wave_cluster["labels"][did] for did in wave_cluster["order"]]
    assert labels_in_order[8] == "Draft 9"
    assert labels_in_order[9] == "Draft 10"
    assert labels_in_order[11] == "Draft 12"
    assert labels_in_order[-1] == "Current"

    main_cluster = next(c for c in res_no_judge.clusters if main_ids["main_v4.tex"] in c["doc_ids"])
    assert len(main_cluster["doc_ids"]) == 5
    assert main_cluster["labels"][main_ids["main_v4.tex"]] == "v4"
    assert main_cluster["labels"][main_ids["main_v4_before_ai_rewrite.tex"]] == "v4, before ai rewrite"
    assert main_cluster["order"].index(main_ids["main_v4_before_ai_rewrite.tex"]) < main_cluster["order"].index(main_ids["main_v4.tex"])

    # Suggestion exists between wave family and main family
    assert len(res_no_judge.suggestions) == 1
    sugg = res_no_judge.suggestions[0]
    assert sugg["kind"] == "merge"
    assert sugg["by"] == "rule"
    sugg_set = set(sugg["doc_ids"])
    assert (sugg_set & set(wave_cluster["doc_ids"])) and (sugg_set & set(main_cluster["doc_ids"]))

    # 2. With a confident judge saying same=True -> wave and main families join
    seen_pairs: list[Pair] = []

    def yes_judge(pairs: list[Pair]) -> list[Verdict]:
        seen_pairs.extend(pairs)
        return [Verdict(same=True, confidence=0.92, relation="draft", reason="Earlier draft under old title") for _ in pairs]

    res_yes = group(docs, Rules(), judge=yes_judge)
    assert len(seen_pairs) == 1
    assert len(res_yes.clusters) == 2
    merged = next(c for c in res_yes.clusters if final_wave_id in c["doc_ids"])
    assert main_ids["main_v4.tex"] in merged["doc_ids"]
    assert telem_id not in merged["doc_ids"]


# --- Shape (b): tree copied to another folder ---


def test_shape_b_copied_tree_identical_vs_modified():
    base_text = "\n".join(_paragraphs(["kelp", "lagoon", "current", "drift", "tide", "sonar", "buoy", "reef"], 18))
    draft_text = "\n".join(_paragraphs(["kelp", "lagoon", "current", "drift", "tide", "sonar", "buoy", "reef"], 12))
    slightly_edited = base_text + "\nFinal proofread sentence added on the laptop before boarding."

    sha_base = _sha(base_text)
    sha_draft = _sha(draft_text)
    sha_edited = _sha(slightly_edited)

    docs = [
        _make_doc(1, "Papers/kelp/kelp_draft1.tex", draft_text, title="Kelp Lagoon Currents", modified_at=100, sha=sha_draft),
        _make_doc(2, "Papers/kelp/kelp.tex", base_text, title="Kelp Lagoon Currents", modified_at=200, sha=sha_base),
        # Exact copy in Archive/
        _make_doc(3, "Archive/old-laptop/kelp/kelp_draft1.tex", draft_text, title="Kelp Lagoon Currents", modified_at=100, sha=sha_draft),
        _make_doc(4, "Archive/old-laptop/kelp/kelp.tex", base_text, title="Kelp Lagoon Currents", modified_at=200, sha=sha_base),
        # Slightly modified file in another folder -> version, not copy
        _make_doc(5, "Sync/kelp/kelp_revised.tex", slightly_edited, title="Kelp Lagoon Currents", modified_at=300, sha=sha_edited),
    ]

    res = group(docs, Rules())
    assert len(res.clusters) == 1
    c = res.clusters[0]
    # Identical copies (3 and 4) are folded into copies, NOT in doc_ids
    assert set(c["doc_ids"]) == {1, 2, 5}
    assert c["copies"][1] == [3]
    assert c["copies"][2] == [4]


# --- Shape (c): v4backup subfolder + committed file ---


def test_shape_c_backup_folder_and_committed():
    text1 = "\n".join(_paragraphs(["granite", "jetty", "surge", "sensor", "datum", "wave", "slope", "deck"], 14))
    text2 = text1 + "\nAdded calibration appendix for the winter deployment."
    rep1 = "\n".join(_paragraphs(["quarter", "budget", "ledger", "harbour", "berth", "crane", "cargo", "dock"], 14))
    rep2 = rep1 + "\nAdded fourth quarter maintenance summary table."

    docs = [
        _make_doc(1, "paper/v4backup/paper.tex", text1, title="Jetty Surge Loads", modified_at=100),
        _make_doc(2, "paper/paper.tex", text2, title="Jetty Surge Loads", modified_at=200),
        _make_doc(3, "reports/report.committed.tex", rep1, title="Quarterly Harbour Report", modified_at=150),
        _make_doc(4, "reports/report.tex", rep2, title="Quarterly Harbour Report", modified_at=250),
    ]

    res = group(docs, Rules())
    assert len(res.clusters) == 2

    paper_c = next(c for c in res.clusters if 2 in c["doc_ids"])
    assert paper_c["main"] == 2
    assert paper_c["relations"][1] == "backup"
    assert paper_c["relations"][2] == "main"
    assert paper_c["labels"][1] == "Backup of v4"

    rep_c = next(c for c in res.clusters if 4 in c["doc_ids"])
    assert rep_c["main"] == 4
    assert rep_c["labels"][3] == "Committed"


# --- Shape (d): slides vs paper on the same topic ---


def test_shape_d_slides_and_paper_never_merge():
    shared = "\n".join(_paragraphs(["estuary", "salinity", "plume", "acoustic", "doppler", "velocity", "shelf", "channel"], 12))
    docs = [
        _make_doc(1, "talk/slides/main.tex", shared, title="Estuary Salinity Plumes", kind="slides", document_class="beamer"),
        _make_doc(2, "talk/paper/main.tex", shared + "\nExtra derivation.", title="Estuary Salinity Plumes", kind="paper", document_class="article"),
    ]
    res = group(docs, Rules())
    assert len(res.clusters) == 2
    assert res.suggestions == []

    score, reason = pair_score(docs[0], docs[1])
    assert score == 0.0
    assert "kind" in reason.lower()


# --- Shape (e): 10 unrelated main.tex + 5 unrelated papers sharing conference template ---


def test_shape_e_generic_names_and_conference_boilerplate():
    docs: list[Doc] = []
    next_id = 1

    # 10 unrelated projects all called main.tex
    topics = [
        ["glacier", "moraine", "albedo", "firn", "ablation", "iceberg", "crevasse", "meltwater"],
        ["orchard", "pollen", "blossom", "grafting", "canopy", "pruning", "nectar", "harvest"],
        ["ceramic", "kiln", "glaze", "stoneware", "porcelain", "feldspar", "kaolin", "vitrification"],
        ["compiler", "register", "liveness", "bytecode", "inline", "cfg", "dominator", "ssa"],
        ["violin", "spruce", "varnish", "soundpost", "tailpiece", "rosin", "harmonics", "bowing"],
        ["railway", "ballast", "sleeper", "signalling", "cantilever", "viaduct", "switchgear", "bogie"],
        ["lichen", "substrate", "thallus", "symbiosis", "bark", "spore", "bryophyte", "tundra"],
        ["clockwork", "escapement", "mainspring", "pendulum", "balance", "pinion", "jewel", "chime"],
        ["textile", "shuttle", "warp", "weft", "indigo", "mordant", "spindle", "tapestry"],
        ["observatory", "refractor", "ephemeris", "parallax", "zenith", "azimuth", "nebula", "transit"],
    ]
    for i, vocab in enumerate(topics):
        docs.append(
            _make_doc(
                next_id,
                f"projects/proj{i}/main.tex",
                "\n".join(_paragraphs(vocab, 12)),
                title=f"Independent Study on {vocab[0].title()} Systems",
                sections=["Introduction", "Methods", "Results", "Conclusion"],
            )
        )
        next_id += 1

    res10 = group(docs, Rules())
    assert len(res10.clusters) == 10
    assert res10.suggestions == []

    # 5 unrelated papers sharing heavy conference template boilerplate
    boilerplate = "\n".join(
        [
            "This paper is formatted according to the International Conference Template Guidelines version four.",
            "Authors must preserve two column margins and ten point serif typography throughout submission.",
            "Camera ready manuscripts should include digital object identifiers and uniform citation keys.",
            "Please do not modify page geometry or header spacing when preparing your final upload.",
            "All submissions undergo rigorous double blind peer review by the programme committee members.",
            "Figures must remain legible in grayscale printing and use embedded vector fonts everywhere.",
            "Copyright clearance forms are collected electronically upon acceptance by the conference office.",
        ]
    )
    conf_topics = [
        ["catalysis", "zeolite", "adsorption", "reactor", "isotherm", "kinetics", "desorption", "pore"],
        ["seismology", "faultline", "tremor", "borehole", "shearwave", "epicentre", "mantle", "crust"],
        ["cryptography", "lattice", "modulus", "polynomial", "ciphertext", "signature", "hash", "nonce"],
        ["beekeeping", "honeycomb", "propolis", "forager", "brood", "hive", "apiary", "swarm"],
        ["cartography", "meridian", "projection", "contour", "isobar", "geodesic", "graticule", "datum"],
    ]
    conf_docs = [
        _make_doc(
            100 + i,
            f"conf/paper{i}/submission.tex",
            boilerplate + "\n" + "\n".join(_paragraphs(vocab, 8)),
            title=f"Advances in {vocab[0].title()} Analysis",
            sections=["Introduction", "Methodology", "Evaluation", "Conclusion"],
        )
        for i, vocab in enumerate(conf_topics)
    ]
    res5 = group(conf_docs, Rules())
    assert len(res5.clusters) == 5
    assert res5.suggestions == []


# --- Shape (f): 15 cheat-sheet-* variants and theme-* variants ---


def test_shape_f_variants():
    sample_sheet = "\n".join(_paragraphs(["derivative", "integral", "matrix", "eigenvalue", "series", "vector", "gradient", "tensor"], 10))
    styles = [
        "classic", "compact", "nord", "slate", "serif", "mono", "grid",
        "minimal", "editorial", "blueprint", "chalk", "poster", "pocket", "wide", "dark",
    ]
    cs_docs = [
        _make_doc(
            i + 1,
            f"Teaching/sheets/cheat-sheet-{st}.tex",
            f"Style preamble variant {st}.\n" + sample_sheet,
            title="Linear Algebra Cheat Sheet",
            kind="cheatsheet",
        )
        for i, st in enumerate(styles)
    ]
    res_cs = group(cs_docs, Rules())
    assert len(res_cs.clusters) == 1
    c = res_cs.clusters[0]
    assert len(c["doc_ids"]) == 15
    assert all(rel == "variant" for rel in c["relations"].values())
    assert "Compact" in c["labels"].values()

    # theme-*.tex with distinct titles and same slide skeleton
    theme_docs = [
        _make_doc(
            50 + i,
            f"Slides/themes/theme-{st}.tex",
            f"Theme {st} colour palette definition.\n" + sample_sheet[:450],
            title=f"Theme Showcase {st.title()}",
            kind="slides",
            document_class="beamer",
            sections=["Overview", "Typography", "Blocks", "Figures"],
        )
        for i, st in enumerate(styles[:6])
    ]
    res_th = group(theme_docs, Rules())
    assert len(res_th.clusters) == 1
    assert all(rel == "variant" for rel in res_th.clusters[0]["relations"].values())


# --- Shape (g): one unfilled template copied to 3 places ---


def test_shape_g_unfilled_template_copies():
    tpl = "Insert title here. Insert abstract text describing your contribution and methodology."
    sha = _sha(tpl)
    docs = [
        _make_doc(1, "Templates/journal/template.tex", tpl, title="Template", kind="template", sha=sha),
        _make_doc(2, "Papers/new1/template.tex", tpl, title="Template", kind="template", sha=sha),
        _make_doc(3, "Archive/backup/template.tex", tpl, title="Template", kind="template", sha=sha),
    ]
    res = group(docs, Rules())
    assert len(res.clusters) == 1
    c = res.clusters[0]
    assert len(c["doc_ids"]) == 1
    main_id = c["main"]
    assert len(c["copies"][main_id]) == 2


# --- Shape (h): rules (together, apart transitive block, pinned main, stable IDs) ---


def test_shape_h_rules_and_id_stability():
    t1 = "\n".join(_paragraphs(["fjord", "glacier", "ice", "tide", "salinity", "depth", "buoy", "wind"], 12))
    t2 = t1 + "\nSecond revision paragraph."
    t3 = t2 + "\nThird revision paragraph."
    t_other = "\n".join(_paragraphs(["copper", "smelter", "alloy", "furnace", "ingot", "slag", "crucible", "ore"], 12))

    # Apart pair (1, 3) must NOT be joined transitively through doc 2!
    docs = [
        _make_doc(1, "p/study_draft1.tex", t1, title="Fjord Study", modified_at=100, project_id=42),
        _make_doc(2, "p/study_draft2.tex", t2, title="Fjord Study", modified_at=200, project_id=42),
        _make_doc(3, "p/study.tex", t3, title="Fjord Study", modified_at=300, project_id=42),
        _make_doc(4, "other/metallurgy.tex", t_other, title="Copper Metallurgy", modified_at=400, project_id=99),
    ]

    rules = Rules(
        together=[(1, 4)],
        apart=[(1, 3)],
        pinned_main={42: 1},
    )
    res = group(docs, rules)
    c1 = next(c for c in res.clusters if 1 in c["doc_ids"])
    c3 = next(c for c in res.clusters if 3 in c["doc_ids"])
    # 1 and 3 are strictly separated even though 2 matches both
    assert c1 is not c3
    assert 3 not in c1["doc_ids"]
    # together rule joined 1 and 4
    assert 4 in c1["doc_ids"]
    # pinned_main keeps 1 as main of project 42
    assert c1["project_id"] == 42
    assert c1["main"] == 1

    # Stability: adding a draft or deleting the main keeps project_id=42
    base_docs = [
        _make_doc(10, "p/harbour_draft1.tex", t1, title="Harbour Study", modified_at=100, project_id=42),
        _make_doc(11, "p/harbour_draft2.tex", t2, title="Harbour Study", modified_at=200, project_id=42),
        _make_doc(12, "p/harbour.tex", t3, title="Harbour Study", modified_at=300, project_id=42),
    ]
    res_add = group(
        base_docs + [_make_doc(13, "p/harbour_draft3.tex", t3 + " Extra.", title="Harbour Study", modified_at=350, project_id=None)],
        Rules(),
    )
    assert len(res_add.clusters) == 1
    assert res_add.clusters[0]["project_id"] == 42

    # Delete main (doc 12) -> remaining drafts still keep project_id=42
    res_del = group(base_docs[:2], Rules())
    assert len(res_del.clusters) == 1
    assert res_del.clusters[0]["project_id"] == 42


# --- Shape (i): judge cap (40), hash caching, fault tolerance, embeddings ---


def test_shape_i_judge_cap_cache_faults_and_embed():
    # Build 50 unclear pairs (each pair in its own folder with different stems and ~45% shared text)
    docs: list[Doc] = []
    did = 1
    for p in range(50):
        v_shared = [f"shared{p}a", f"shared{p}b", f"shared{p}c", f"shared{p}d", f"shared{p}e", f"shared{p}f", f"shared{p}g", f"shared{p}h"]
        v_left = [f"left{p}a", f"left{p}b", f"left{p}c", f"left{p}d", f"left{p}e", f"left{p}f", f"left{p}g", f"left{p}h"]
        v_right = [f"right{p}a", f"right{p}b", f"right{p}c", f"right{p}d", f"right{p}e", f"right{p}f", f"right{p}g", f"right{p}h"]
        shared_p = _paragraphs(v_shared, 6)
        docs.append(_make_doc(did, f"f{p}/alpha.tex", "\n".join(shared_p + _paragraphs(v_left, 8)), title=f"Early Notes {p}"))
        did += 1
        docs.append(_make_doc(did, f"f{p}/beta.tex", "\n".join(shared_p + _paragraphs(v_right, 8)), title=f"Final Report {p}"))
        did += 1

    calls: list[int] = []
    cache: dict = {}

    def counting_judge(pairs: list[Pair]) -> list[dict]:
        calls.append(len(pairs))
        return [{"same": True, "confidence": 0.9, "relation": "draft", "reason": "Same study"} for _ in pairs]

    res1 = group(docs, Rules(), judge=counting_judge, cache=cache)
    # Capped at 40 per run
    assert calls == [40]
    assert len(cache) == 40

    # Second run reuses the 40 cached verdicts and only asks judge for the remaining 10
    res2 = group(docs, Rules(), judge=counting_judge, cache=cache)
    assert calls == [40, 10]
    assert len(res2.clusters) == 50

    # Judge that raises changes nothing (same as no judge)
    res_no = group(docs[:4], Rules())

    def raising_judge(_pairs: list[Pair]):
        raise RuntimeError("Ollama offline")

    res_err = group(docs[:4], Rules(), judge=raising_judge)
    assert res_err.clusters == res_no.clusters
    assert res_err.suggestions == res_no.suggestions

    # Judge returning junk changes nothing
    def junk_judge(pairs: list[Pair]):
        return ["not a verdict", {"same": "maybe", "confidence": 999}][: len(pairs)]

    res_junk = group(docs[:4], Rules(), judge=junk_judge)
    assert res_junk.clusters == res_no.clusters
    assert res_junk.suggestions == res_no.suggestions

    # Embed callable surfaces a full rewrite that shares almost no words
    d_orig = _make_doc(
        901,
        "rewrites/early.tex",
        "Acoustic pressure logs from three northern stone breakwaters measured tidal swell.",
        title="Northern Breakwater Pressure",
        abstract="We deploy pressure gauges in sheltered harbours.",
    )
    d_rewrite = _make_doc(
        902,
        "rewrites/polish.tex",
        "Submerged hydrophone arrays quantify harmonic oscillation inside rocky coves.",
        title="Harmonic Oscillation in Rocky Coves",
        abstract="Hydrophone arrays record sea level cycles inside small inlets.",
    )
    assert len(group([d_orig, d_rewrite], Rules()).suggestions) == 0

    def mock_embed(texts: list[str]) -> list[list[float]]:
        assert len(texts) == 2
        return [[0.9, 0.435], [0.89, 0.455]]  # cosine ~ 0.999

    res_emb = group([d_orig, d_rewrite], Rules(), embed=mock_embed)
    assert len(res_emb.clusters) == 1 or len(res_emb.suggestions) == 1


# --- Scale test: 2,000 documents finish in a few seconds ---


def test_scale_2000_documents():
    docs: list[Doc] = []
    # 500 projects x 4 versions each = 2,000 docs
    did = 1
    for p in range(500):
        vocab = [f"term{p}x{k}" for k in range(10)]
        base = _paragraphs(vocab, 8)
        for v in range(1, 5):
            docs.append(
                _make_doc(
                    did,
                    f"lib/proj{p}/paper_v{v}.tex",
                    "\n".join(base[: 4 + v]),
                    title=f"Study {p} on {vocab[0]}",
                    modified_at=1_700_000_000.0 + v * 1000,
                )
            )
            did += 1

    t0 = time.perf_counter()
    res = group(docs, Rules())
    elapsed = time.perf_counter() - t0
    assert elapsed < 6.0, f"Grouping 2,000 docs took {elapsed:.2f}s"
    assert len(res.clusters) == 500
    assert all(len(c["doc_ids"]) == 4 for c in res.clusters)


def test_plain_reason_format():
    base = "\n".join(_paragraphs(["harbour", "tidal", "gauge", "sensor", "crest", "basin", "wave", "buoy"], 14))
    a = _make_doc(1, "p/tides_draft1.tex", base, title="Harbour Tides")
    b = _make_doc(2, "p/tides.tex", base + "\nOne extra sentence.", title="Harbour Tides")
    score, reason = pair_score(a, b)
    assert score > 0.9
    assert reason.startswith("Same name and ")
    assert "% of the text" in reason


def test_standalone_figure_guard_copy_label_and_determinism():
    base = "\n".join(_paragraphs(["harbour", "tidal", "gauge", "sensor", "crest", "basin", "wave", "buoy"], 10))
    docs = [
        _make_doc(1, "p/fig_diagram.tex", base, title="Harbour Diagram", used_as_figure=True, document_class="standalone"),
        _make_doc(2, "p/paper.tex", base + "\nMain paper text.", title="Harbour Paper", modified_at=200),
        _make_doc(3, "p/paper (1).tex", base + "\nEdited copy.", title="Harbour Paper", modified_at=150),
    ]
    r1 = group(docs, Rules())
    r2 = group(docs, Rules())
    assert r1 == r2
    assert len(r1.clusters) == 1
    paper_c = r1.clusters[0]
    assert paper_c["labels"][3] == "Copy (1)"
    assert 1 not in paper_c["doc_ids"]
    assert r1.parts == [{"doc_id": 1, "parent_doc_id": 2}]


# --- Follow-up fix 1: Variants across sibling folders ---


def test_followup_1_variants_across_sibling_folders():
    sample_slides = "\n".join(
        _paragraphs(["agenda", "bullet", "callout", "chart", "slide", "footer", "header", "column"], 10)
    )
    subfolders = {
        "basic": [
            "burnt-orange", "ocean-slate", "moss-green", "warm-sand",
            "charcoal-ink", "pale-sky", "deep-plum",
        ],
        "fonts": [
            "avant-garde", "palatino-serif", "fira-mono", "source-sans",
            "garamond-classic", "plex-clean", "inter-modern",
        ],
        "top": [
            "bold-header", "thin-rule", "split-bar", "centered-band",
            "minimal-crumb", "wide-title", "accent-tab",
        ],
        "typography": [
            "editorial-grid", "swiss-column", "quiet-margin", "large-numeral",
            "book-spread", "mono-caption", "compact-deck",
        ],
    }
    docs: list[Doc] = []
    did = 1
    for sub, names in subfolders.items():
        for name in names:
            pretty = name.replace("-", " ").title()
            docs.append(
                _make_doc(
                    did,
                    f"Presentation-templates/{sub}/{name}.tex",
                    f"Theme sample {pretty}.\n" + sample_slides,
                    title=f"Presentation — {pretty}",
                    kind="slides",
                    document_class="beamer",
                    modified_at=1_700_000_000.0 + did * 60,
                )
            )
            did += 1

    assert len(docs) == 28
    res = group(docs, Rules())
    assert len(res.clusters) == 1
    c = res.clusters[0]
    assert len(c["doc_ids"]) == 28
    assert all(rel == "variant" for rel in c["relations"].values())
    assert c["title"] == "Presentation templates"
    assert c["kind"] == "template"
    labels = set(c["labels"].values())
    assert "Burnt Orange" in labels
    assert "Avant Garde" in labels
    assert "Bold Header" in labels
    assert "v1" not in labels
    assert "Final" not in labels


# --- Follow-up fix 2: Labels never invent v1 or Final ---


def test_followup_2_labels_and_backup_v5():
    base = "\n".join(_paragraphs(["harbour", "mooring", "tide", "buoy", "pressure", "barometer", "crest", "datum"], 14))
    nov3 = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc).timestamp()
    nov10 = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc).timestamp()

    docs = [
        _make_doc(1, "proj/report.tex", base + "\nLatest edits.", title="Coastal Report", modified_at=nov10),
        _make_doc(2, "proj/report.committed.tex", base + "\nCommitted edits.", title="Coastal Report", modified_at=nov3),
        _make_doc(3, "proj/referenced-images/report.tex", base + "\nReferenced copy.", title="Coastal Report", modified_at=nov3),
        _make_doc(4, "proj/report_template.tex", base + "\nTemplate copy.", title="Coastal Report", modified_at=nov3),
        _make_doc(5, "proj/report-2026-04-19/report.tex", base + "\nApril snapshot.", title="Coastal Report", modified_at=nov3),
        _make_doc(6, "proj/v4backup/report_v5.tex", base + "\nBacked up v5.", title="Coastal Report", modified_at=nov3),
    ]
    res = group(docs, Rules())
    assert len(res.clusters) == 1
    c = res.clusters[0]
    assert c["main"] == 1
    assert c["labels"][1] == "Current"
    assert c["labels"][2] == "Committed"
    assert c["labels"][3] == "Referenced images"
    assert c["labels"][4] == "Template"
    assert c["labels"][5] == "19 Apr 2026"
    # paper_v5.tex inside v4backup/ -> label "v5" with relation "backup"
    assert c["labels"][6] == "v5"
    assert c["relations"][6] == "backup"
    assert "v1" not in c["labels"].values()
    assert "Final" not in c["labels"].values()

    # Fallback to last-changed date ("3 Nov") when no stem/folder distinguishes it
    plain_docs = [
        _make_doc(10, "p/notes.tex", base, title="Field Notes", modified_at=nov3),
        _make_doc(11, "p/notes_v2.tex", base + "\nUpdated.", title="Field Notes", modified_at=nov10),
    ]
    res2 = group(plain_docs, Rules())
    assert len(res2.clusters) == 1
    c2 = res2.clusters[0]
    assert c2["main"] == 11
    assert c2["labels"][11] == "v2"
    assert c2["labels"][10] == "3 Nov"

    # Explicit "final" and "v1" in filenames are respected
    explicit_docs = [
        _make_doc(20, "q/essay_v1.tex", base, title="Coastal Essay", modified_at=nov3),
        _make_doc(21, "q/essay_final.tex", base + "\nPolished.", title="Coastal Essay", modified_at=nov10),
    ]
    res3 = group(explicit_docs, Rules())
    c3 = res3.clusters[0]
    assert c3["labels"][20] == "v1"
    assert c3["labels"][21] == "Final"


# --- Follow-up fix 3: Numbered note styles & resume styles vs distinct chapter notes ---


def test_followup_3_numbered_styles_vs_distinct_chapters():
    # 10 numbered note styles with low text overlap, same skeleton, partly shared title
    style_names = [
        "dark-neon", "ocean-blue", "warm-paper", "minimal-ink", "slate-grid",
        "chalk-board", "nordic-ice", "amber-type", "mono-clean", "forest",
    ]
    note_docs = []
    for i, st in enumerate(style_names, start=1):
        vocab = [f"style{i}a", f"style{i}b", f"style{i}c", f"style{i}d", f"style{i}e", f"style{i}f", f"style{i}g", f"style{i}h"]
        note_docs.append(
            _make_doc(
                i,
                f"MyNotes/comp-{i}-{st}.tex",
                "\n".join(_paragraphs(vocab, 8)),
                title=f"Study Notes — {st.replace('-', ' ').title()}",
                kind="notes",
                document_class="article",
                sections=["Overview", "Key Formulas", "Worked Example"],
            )
        )
    res_notes = group(note_docs, Rules())
    assert len(res_notes.clusters) == 1
    cn = res_notes.clusters[0]
    assert len(cn["doc_ids"]) == 10
    assert all(r == "variant" for r in cn["relations"].values())
    assert "Dark Neon" in cn["labels"].values()
    assert "Forest" in cn["labels"].values()

    # 3 resume styles in one folder with low text overlap, same skeleton & sections
    resume_docs = [
        _make_doc(
            51, "Resumes/resume-header.tex",
            "\n".join(_paragraphs(["alpha", "beta", "gamma", "delta", "eps", "zeta", "eta", "theta"], 6)),
            title="Resume Header Style", kind="resume", document_class="article",
            sections=["Education", "Experience", "Skills"],
        ),
        _make_doc(
            52, "Resumes/resume-sidebar.tex",
            "\n".join(_paragraphs(["iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi"], 6)),
            title="Resume Sidebar Style", kind="resume", document_class="article",
            sections=["Education", "Experience", "Skills"],
        ),
        _make_doc(
            53, "Resumes/resume-creative.tex",
            "\n".join(_paragraphs(["rho", "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega"], 6)),
            title="Resume Creative Style", kind="resume", document_class="article",
            sections=["Education", "Experience", "Skills"],
        ),
    ]
    res_cv = group(resume_docs, Rules())
    assert len(res_cv.clusters) == 1
    assert all(r == "variant" for r in res_cv.clusters[0]["relations"].values())
    assert set(res_cv.clusters[0]["labels"].values()) == {"Header", "Sidebar", "Creative"}

    # 5 distinct chapter notes in one folder must STAY 5 separate projects
    chapter_specs = [
        ("09_rnn_theory.tex", "Recurrent Neural Networks", ["recurrent", "hidden", "bptt", "vanishing", "lstm", "gate", "sequence", "cell"], ["Unrolling", "Gradient Flow", "Gating"]),
        ("13_encoder_theory.tex", "Autoencoder Architectures", ["bottleneck", "latent", "reconstruction", "variational", "kl", "manifold", "sparse", "decoder"], ["Latent Space", "ELBO", "Regularization"]),
        ("20_embeddings_theory.tex", "Distributional Word Embeddings", ["skipgram", "cbow", "cooccurrence", "negative", "cosine", "subword", "corpus", "vector"], ["Word2Vec", "Negative Sampling", "Analogies"]),
        ("24_attention_theory.tex", "Scaled Dot-Product Attention", ["query", "key", "value", "softmax", "multihead", "positional", "causal", "mask"], ["Self-Attention", "Multi-Head", "Positional Coding"]),
        ("31_decoding_theory.tex", "Beam Search and Sampling", ["beam", "nucleus", "temperature", "topp", "topk", "entropy", "perplexity", "prefix"], ["Greedy Search", "Beam Pruning", "Temperature"]),
    ]
    chap_docs = [
        _make_doc(
            100 + i, f"CourseNotes/{fname}",
            "\n".join(_paragraphs(vocab, 10)),
            title=title, kind="notes", document_class="article", sections=secs,
        )
        for i, (fname, title, vocab, secs) in enumerate(chapter_specs)
    ]
    res_ch = group(chap_docs, Rules())
    assert len(res_ch.clusters) == 5
    assert res_ch.suggestions == []


# --- Follow-up fix 4: Loose standalone drawings & Result.parts ---


def test_followup_4_loose_drawings_and_parts():
    docs = [
        _make_doc(
            i, f"drawings/FIG{i}.tex",
            f"\\begin{{tikzpicture}} \\draw (0,0) -- ({i},{i}); \\end{{tikzpicture}}",
            title="", kind="figure", document_class="standalone",
            modified_at=1_700_000_000.0 + (10 - i) * 100,
        )
        for i in range(1, 8)
    ]
    # Add a paper and a used_as_figure diagram inside paper/figures/
    paper_text = "\n".join(_paragraphs(["tidal", "harbour", "basin", "buoy", "gauge", "pier", "surge", "crest"], 10))
    docs.append(_make_doc(20, "Papers/coastal/paper.tex", paper_text, title="Coastal Paper", kind="paper"))
    docs.append(
        _make_doc(
            21, "Papers/coastal/figures/basin_schematic.tex",
            "\\begin{tikzpicture}\\draw (0,0) rectangle (2,2);\\end{tikzpicture}",
            title="", kind="figure", document_class="standalone", used_as_figure=True,
        )
    )
    docs.append(
        _make_doc(
            22, "orphan/plot.tex",
            "\\begin{tikzpicture}\\draw (0,0) circle (1);\\end{tikzpicture}",
            title="", kind="figure", document_class="standalone", used_as_figure=True,
        )
    )

    res = group(docs, Rules())
    # 2 clusters: drawings (7 loose figures) and coastal paper; parts 21 & 22 are NOT clusters
    assert len(res.clusters) == 2
    fig_c = next(c for c in res.clusters if 1 in c["doc_ids"])
    assert fig_c["kind"] == "figure"
    assert fig_c["title"] == "Drawings"
    assert fig_c["main"] == 1
    assert fig_c["order"] == [1, 2, 3, 4, 5, 6, 7]
    assert all(r == "variant" for r in fig_c["relations"].values())
    assert [fig_c["labels"][i] for i in range(1, 8)] == [f"FIG{i}" for i in range(1, 8)]

    assert res.parts == [
        {"doc_id": 21, "parent_doc_id": 20},
        {"doc_id": 22, "parent_doc_id": None},
    ]


# --- Follow-up fix 5: Suggestion noise, dedup, and no template-to-template suggestions ---


def test_followup_5_suggestions_filtering():
    shared = _paragraphs(["coastal", "harbour", "breakwater", "tide", "buoy", "gauge", "sensor", "datum"], 6)
    left = _paragraphs(["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"], 8)
    right = _paragraphs(["india", "juliet", "kilo", "lima", "mike", "november", "oscar", "papa"], 8)

    # Two templates sharing ~40% text must NOT produce a suggestion
    tpl_docs = [
        _make_doc(1, "Templates/journal_a/main.tex", "\n".join(shared + left), title="Paper Title", kind="paper"),
        _make_doc(2, "Templates/journal_b/main.tex", "\n".join(shared + right), title="Article Title", kind="paper"),
    ]
    res_tpl = group(tpl_docs, Rules())
    assert len(res_tpl.clusters) == 2
    assert res_tpl.suggestions == []

    # Real pair in same folder with ~40% overlap produces at most one suggestion and never "Low similarity"
    real_docs = [
        _make_doc(10, "work/early.tex", "\n".join(shared + left), title="Early Coastal Notes"),
        _make_doc(11, "work/final.tex", "\n".join(shared + right), title="Harbour Buoy Study"),
        _make_doc(12, "work/final_v2.tex", "\n".join(shared + right + ["Extra closing sentence."]), title="Harbour Buoy Study"),
    ]
    res_real = group(real_docs, Rules())
    assert len(res_real.suggestions) == 1
    assert res_real.suggestions[0]["reason"] != "Low similarity"


# --- Follow-up fix 6: Which copy is shown ---


def test_followup_6_copy_selection_newest_folder_wins():
    draft1 = "\n".join(_paragraphs(["kelp", "lagoon", "current", "drift", "tide", "sonar", "buoy", "reef"], 12))
    sha1 = _sha(draft1)
    # Folder A has a longer path, but another file inside Folder A was edited more recently -> Folder A wins!
    docs = [
        _make_doc(1, "short/draft1.tex", draft1, title="Kelp Study", modified_at=100, sha=sha1),
        _make_doc(2, "very/long/active/folder/draft1.tex", draft1, title="Kelp Study", modified_at=100, sha=sha1),
        _make_doc(3, "very/long/active/folder/draft2.tex", draft1 + "\nWorked on today.", title="Kelp Study", modified_at=500),
    ]
    res = group(docs, Rules())
    assert len(res.clusters) == 1
    c = res.clusters[0]
    # Doc 2 (from the more recently worked-on folder) is shown; Doc 1 is folded as its copy
    assert 2 in c["doc_ids"]
    assert 1 not in c["doc_ids"]
    assert c["copies"][2] == [1]

    # When folder mtimes tie, non-archive beats archive; if both non-archive, shortest path wins
    tie_docs = [
        _make_doc(10, "Archive/old/paper.tex", draft1, title="Kelp Study", modified_at=200, sha=sha1),
        _make_doc(11, "deep/work/dir/paper.tex", draft1, title="Kelp Study", modified_at=200, sha=sha1),
        _make_doc(12, "work/paper.tex", draft1, title="Kelp Study", modified_at=200, sha=sha1),
    ]
    res_tie = group(tie_docs, Rules())
    assert res_tie.clusters[0]["main"] == 12
    assert set(res_tie.clusters[0]["copies"][12]) == {10, 11}


# --- Follow-up fixes 7 & 8: title_for and looks_like_template ---


def test_followup_7_and_8_title_for_and_looks_like_template():
    assert title_for(_make_doc(1, "Papers/tides/main.tex", "", title="Reading the Tides")) == "Reading the Tides"
    assert title_for(_make_doc(2, "Papers/tides/main.tex", "", title="")) == "Tides"
    assert title_for(_make_doc(3, "Papers/harbour-study/v4backup/paper.tex", "", title="")) == "Harbour study"
    assert title_for(_make_doc(4, "Teaching/flume_lab_report.tex", "", title="")) == "Flume lab report"
    assert title_for(_make_doc(5, "drawings/FIG1.tex", "", title="")) == "FIG1"

    assert looks_like_template(_make_doc(10, "Templates/cv.tex", "Regular body", title="CV")) is True
    assert looks_like_template(_make_doc(11, "tex-templates/article.tex", "Regular body", title="Notes")) is True
    assert looks_like_template(_make_doc(12, "Notes-Templates/comp-1.tex", "Regular body", title="Notes")) is True
    assert looks_like_template(_make_doc(13, "Presentation-templates/basic/orange.tex", "Slides", title="Orange")) is True
    assert looks_like_template(_make_doc(14, "Papers/draft/main.tex", "Lorem ipsum dolor sit amet.", title="Test")) is True
    assert looks_like_template(_make_doc(15, "Papers/draft/main.tex", "Body text.", title="Paper Title")) is True
    doc_johndoe = _make_doc(16, "Papers/draft/main.tex", "Body text.", title="My Work")
    doc_johndoe.authors = ["John Doe"]
    assert looks_like_template(doc_johndoe) is True
    assert looks_like_template(_make_doc(17, "Papers/tides/tides.tex", "Real harbour tide measurements.", title="Reading the Tides")) is False




def test_same_prefix_but_each_its_own_subject_stays_apart():
    subjects = [
        ("Seagrass Mapping from Low Altitude Kites", "seagrass kite camera mosaic meadow canopy drone density"),
        ("Acoustic Telemetry for Mooring Networks", "acoustic modem mooring packet retry battery burst channel"),
        ("Predicting Ice Break-Up in River Mouths", "ice thaw river discharge albedo frazil breakup gauge"),
        ("Historic Tide Staffs as Survey Benchmarks", "granite staff benchmark datum enamel archive survey mark"),
    ]
    docs = [
        _make_doc(i, f"Proposals/proposal_project{i}_{t.split()[0].lower()}.tex", "\n".join(_paragraphs(w.split(), 12)),
                  title=f"Doctoral Research Proposal: {t}", kind="proposal", sections=["Introduction", "Methodology", "Timeline", "References"])
        for i, (t, w) in enumerate(subjects, 1)
    ]
    assert len(group(docs, Rules()).clusters) == 4


def test_drawings_in_a_backup_folder_belong_to_the_document_there():
    body = "\n".join(_paragraphs("harbour tide gauge basin wave pressure sensor datum".split(), 14))
    docs = [
        _make_doc(1, "paper/tides.tex", body + "\nA last paragraph.", title="Tides of Small Harbours", modified_at=2e9),
        _make_doc(2, "paper/v4backup/tides.tex", body, title="Tides of Small Harbours"),
        _make_doc(3, "paper/v4backup/figA.tex", "gauge", kind="figure", document_class="standalone"),
        _make_doc(4, "paper/v4backup/figB.tex", "basin", kind="figure", document_class="standalone"),
    ]
    res = group(docs, Rules())
    assert [sorted(c["doc_ids"]) for c in res.clusters] == [[1, 2]]
    assert {p["doc_id"]: p["parent_doc_id"] for p in res.parts} == {3: 1, 4: 1}


def test_a_backup_of_a_numbered_draft_sits_after_that_draft():
    words = ["tidal", "harbour", "breakwater", "pressure", "transducer", "estuary", "harmonic", "bathymetry"]
    paras = _paragraphs(words, 12)
    day = 86400.0
    docs = [_make_doc(i, f"~/P/tides/tides_draft{i}.tex", "\n".join(paras[:4 + 2 * i]), title="Tides",
                      modified_at=1_700_000_000.0 + i * day) for i in range(1, 5)]
    docs.append(_make_doc(5, "~/P/tides/tides.tex", "\n".join(paras + ["One closing remark about buoys."]), title="Tides",
                          modified_at=1_700_000_000.0 + 9 * day))
    docs.append(_make_doc(6, "~/P/tides/v3backup/tides.tex", "\n".join(paras[:10] + ["A stray note."]), title="Tides",
                          modified_at=1_700_000_000.0 + 3.5 * day))
    clusters = group(docs, Rules()).clusters
    assert len(clusters) == 1
    assert clusters[0]["doc_ids"] == [1, 2, 3, 6, 4, 5]


def test_drawings_of_two_projects_stay_apart_and_get_a_name():
    tikz = "\\begin{tikzpicture} \\draw (0,0) -- (1,1); \\end{tikzpicture}"
    docs = [_make_doc(i, f"~/Projects/valve/patent_filing/drawings/FIG{i}.tex", tikz, kind="figure", document_class="standalone")
            for i in range(1, 4)]
    docs += [_make_doc(10 + i, f"~/Papers/gauge/sketches/fig{c}.tex", tikz, kind="figure", document_class="standalone")
             for i, c in enumerate("ABC")]
    res = group(docs, Rules())
    got = {c["title"]: sorted(c["doc_ids"]) for c in res.clusters}
    assert got == {"Patent filing drawings": [1, 2, 3], "Sketches": [10, 11, 12]}


def test_variants_with_one_title_are_named_by_it():
    words = "harbour tide gauge basin wave pressure sensor datum".split()
    body = "\n".join(_paragraphs(words, 14))
    title = "Catching Surges Before the Gate Opens"
    docs = [_make_doc(1, "~/Work/surge/paper/journal/surge.tex", body, title=title),
            _make_doc(2, "~/Work/surge/paper/journal/surge_template.tex", body + "\nMore.", title=title),
            _make_doc(3, "~/Work/surge/paper/conference/surge_conf.tex", body + "\nLess.", title=title)]
    res = group(docs, Rules())
    assert [c["title"] for c in res.clusters] == [title]


def test_an_older_numbering_comes_before_the_drafts():
    body = "\n".join(_paragraphs("harbour tide gauge basin wave pressure sensor datum".split(), 14))
    t = 1_700_000_000.0
    docs = [_make_doc(1, "p/tides-v5.tex", body, title="Tides", modified_at=t)]
    docs += [_make_doc(1 + i, f"p/tides_draft{i}.tex", body + f"\nDraft {i}.", title="Tides", modified_at=t + 200) for i in (1, 2, 3)]
    docs += [_make_doc(9, "p/tides.tex", body + "\nEnd.", title="Tides", modified_at=t + 200)]
    assert group(docs, Rules()).clusters[0]["order"] == [1, 2, 3, 4, 9]


def test_a_name_the_person_gave_a_version_decides_its_place():
    body = "\n".join(_paragraphs("harbour tide gauge basin wave pressure sensor datum".split(), 14))
    t = 1_700_000_000.0                                 # a git checkout: every file carries one date
    docs = [_make_doc(1, "p/main.tex", body, title="Tides", modified_at=t)]
    docs += [_make_doc(i, f"p/main_v{i}.tex", body + f"\nVersion {i}.", title="Tides", modified_at=t) for i in (2, 3)]
    docs += [_make_doc(10 + i, f"p/tides_draft{i}.tex", body + f"\nDraft {i}.", title="Tides", modified_at=t + 200) for i in (1, 2)]
    docs += [_make_doc(20, "p/tides.tex", body + "\nEnd.", title="Tides", modified_at=t + 200)]
    together = Rules(together=[(20, d.id) for d in docs if d.id != 20])
    docs[0].label = "v1"
    c = group(docs, together).clusters[0]
    assert c["order"] == [1, 2, 3, 11, 12, 20]
    assert c["main"] == 20
