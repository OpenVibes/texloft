package com.openvibes.texloft

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight

enum class TexTokenKind {
    TEXT,
    COMMENT,
    COMMAND,
    ENV,
    MATH,
    BRACE,
}

data class TexToken(val start: Int, val end: Int, val kind: TexTokenKind)

/**
 * Pure LaTeX tokenizer for editor highlighting.
 * Covers every character in [0, text.length) with non-overlapping spans.
 */
fun tokenizeLatex(text: String): List<TexToken> {
    val n = text.length
    if (n == 0) return emptyList()
    val out = mutableListOf<TexToken>()
    var i = 0
    var inMath = false
    var doubleDollar = false

    fun emit(start: Int, end: Int, kind: TexTokenKind) {
        if (end <= start) return
        val last = out.lastOrNull()
        if (last != null && last.kind == kind && last.end == start) {
            out[out.lastIndex] = TexToken(last.start, end, kind)
        } else {
            out.add(TexToken(start, end, kind))
        }
    }

    while (i < n) {
        val c = text[i]
        when {
            // Comment (unescaped %) to end of line
            c == '%' -> {
                val start = i
                while (i < n && text[i] != '\n') i++
                emit(start, i, TexTokenKind.COMMENT)
            }
            // Escaped character or command
            c == '\\' -> {
                val start = i
                i++
                if (i < n) {
                    val next = text[i]
                    if (next.isLetter() || next == '@') {
                        while (i < n && (text[i].isLetter() || text[i] == '@' || text[i] == '*')) i++
                        val cmd = text.substring(start, i)
                        val kind = if (cmd == "\\begin" || cmd == "\\end") TexTokenKind.ENV else TexTokenKind.COMMAND
                        emit(start, i, kind)
                        // Highlight environment name inside \begin{name} / \end{name}
                        if (kind == TexTokenKind.ENV && i < n && text[i] == '{') {
                            emit(i, i + 1, TexTokenKind.BRACE)
                            i++
                            val envStart = i
                            while (i < n && text[i] != '}' && text[i] != '\n') i++
                            emit(envStart, i, TexTokenKind.ENV)
                            if (i < n && text[i] == '}') {
                                emit(i, i + 1, TexTokenKind.BRACE)
                                i++
                            }
                        }
                    } else {
                        // Single-char escape like \%, \$, \\, \[, \]
                        i++
                        val tokKind = when (next) {
                            '[' -> {
                                inMath = true
                                doubleDollar = true
                                TexTokenKind.MATH
                            }
                            ']' -> {
                                inMath = false
                                doubleDollar = false
                                TexTokenKind.MATH
                            }
                            else -> if (inMath) TexTokenKind.MATH else TexTokenKind.COMMAND
                        }
                        emit(start, i, tokKind)
                    }
                } else {
                    emit(start, i, TexTokenKind.COMMAND)
                }
            }
            // Math delimiter $ or $$
            c == '$' -> {
                val start = i
                val isDouble = (i + 1 < n && text[i + 1] == '$')
                i += if (isDouble) 2 else 1
                emit(start, i, TexTokenKind.MATH)
                if (!inMath) {
                    inMath = true
                    doubleDollar = isDouble
                } else if (isDouble == doubleDollar) {
                    inMath = false
                    doubleDollar = false
                }
            }
            // Structural braces and brackets
            c == '{' || c == '}' || c == '[' || c == ']' -> {
                emit(i, i + 1, if (inMath) TexTokenKind.MATH else TexTokenKind.BRACE)
                i++
            }
            else -> {
                val start = i
                if (c == '\n') {
                    // Blank line resets unclosed single-dollar math to prevent bleed
                    if (inMath && !doubleDollar && i + 1 < n && text[i + 1] == '\n') {
                        inMath = false
                    }
                    i++
                } else {
                    while (i < n && text[i] !in charArrayOf('%', '\\', '$', '{', '}', '[', ']', '\n')) i++
                }
                emit(start, i, if (inMath) TexTokenKind.MATH else TexTokenKind.TEXT)
            }
        }
    }
    return out
}

data class LatexHighlightColors(
    val text: Color,
    val comment: Color,
    val command: Color,
    val env: Color,
    val math: Color,
    val brace: Color,
)

fun highlightLatex(text: String, colors: LatexHighlightColors): AnnotatedString =
    buildAnnotatedString {
        append(text)
        for (tok in tokenizeLatex(text)) {
            val style = when (tok.kind) {
                TexTokenKind.TEXT -> null
                TexTokenKind.COMMENT -> SpanStyle(color = colors.comment, fontStyle = FontStyle.Italic)
                TexTokenKind.COMMAND -> SpanStyle(color = colors.command)
                TexTokenKind.ENV -> SpanStyle(color = colors.env, fontWeight = FontWeight.Medium)
                TexTokenKind.MATH -> SpanStyle(color = colors.math)
                TexTokenKind.BRACE -> SpanStyle(color = colors.brace)
            }
            if (style != null) addStyle(style, tok.start, tok.end)
        }
    }
