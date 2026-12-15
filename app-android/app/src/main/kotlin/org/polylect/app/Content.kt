package org.polylect.app

/**
 * One practice item from `assets/content.tsv`; the same generated rows
 * the TUI consumes (`app-tui/data/content.tsv`).
 */
data class PracticeItem(
    val id: String,
    val hanzi: String,
    val roman: String,
    val gloss: String,
    val tone: String,
    val units: Int,
    val template: String,
    val skills: List<String>,
    val scenario: String,
) {
    /** The target line shown to the learner. */
    val targetLine: String
        get() = listOf(hanzi, roman, gloss).filter { it.isNotBlank() }.joinToString("  ")

    companion object {
        /** Parse one TSV line, skipping the header. */
        fun parseLine(line: String): PracticeItem? {
            if (line.startsWith("id\t") || line.isBlank()) return null
            val columns = line.split('\t')
            if (columns.size != 9) return null
            val units = columns[5].toIntOrNull() ?: return null
            if (units <= 0) return null
            return PracticeItem(
                id = columns[0],
                hanzi = columns[1],
                roman = columns[2],
                gloss = columns[3],
                tone = columns[4],
                units = units,
                template = columns[6],
                skills = columns[7].split(',').filter { it.isNotBlank() },
                scenario = columns[8],
            )
        }

        /** Parse the whole generated practice content. */
        fun parse(text: String): List<PracticeItem> =
            text.lineSequence().mapNotNull { parseLine(it) }.toList()

        /** Every item that belongs to one scenario, in file order. */
        fun inScenario(items: List<PracticeItem>, scenario: String): List<PracticeItem> =
            items.filter { it.scenario == scenario }
    }
}

/** One tone template from `assets/tone_templates.tsv`. */
data class ToneTemplate(
    val id: String,
    val units: Int,
    val median: List<Double>,
) {
    companion object {
        fun parseLine(line: String): ToneTemplate? {
            if (line.isBlank()) return null
            val columns = line.split('\t')
            if (columns.size != 3) return null
            val units = columns[1].toIntOrNull() ?: return null
            if (units <= 0) return null
            val median = columns[2].split(',').map { value -> value.toDoubleOrNull() ?: return null }
            if (median.size != units * 2) return null
            return ToneTemplate(columns[0], units, median)
        }

        fun parse(text: String): List<ToneTemplate> =
            text.lineSequence().mapNotNull { parseLine(it) }.toList()

        fun find(templates: List<ToneTemplate>, id: String): ToneTemplate? =
            templates.firstOrNull { it.id == id }
    }
}

/** Load the generated practice content shipped in the APK assets. */
object ContentLoader {
    fun loadItems(context: android.content.Context): List<PracticeItem> =
        context.assets
            .open("content.tsv")
            .bufferedReader()
            .use { it.readText() }
            .let(PracticeItem::parse)

    fun loadTemplates(context: android.content.Context): List<ToneTemplate> =
        context.assets
            .open("tone_templates.tsv")
            .bufferedReader()
            .use { it.readText() }
            .let(ToneTemplate::parse)

    fun loadLessons(context: android.content.Context): String =
        context.assets
            .open("lessons.tsv")
            .bufferedReader()
            .use { it.readText() }

    fun loadActivities(context: android.content.Context): String =
        context.assets
            .open("activities.tsv")
            .bufferedReader()
            .use { it.readText() }
}
