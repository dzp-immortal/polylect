package org.polylect.app

/**
 * Learning-mode model for Android (T35 / PR26).
 *
 * The app reads the shared generated `lessons.tsv` and `activities.tsv`
 * only; unit, lesson, activity, objective, content and fallback text all
 * come from those files. Progress lives in memory for this process.
 *
 * Practice recordings use the existing [AnalysisClient]/[Recorder] path;
 * test-mode recordings record the first Test Attempt without immediate
 * process feedback or retry, and a later retry counts as practice.
 * Missing audio never counts as listening mastery.
 */

enum class AppScreen {
    COURSE,
    LESSON,
    DIAGNOSTIC,
}

internal fun unescapeTsvField(value: String): String {
    val out = StringBuilder(value.length)
    var index = 0
    while (index < value.length) {
        val character = value[index]
        if (character != '\\') {
            out.append(character)
            index += 1
            continue
        }
        if (index + 1 >= value.length) {
            out.append('\\')
            break
        }
        when (val next = value[index + 1]) {
            'n' -> out.append('\n')
            't' -> out.append('\t')
            'r' -> out.append('\r')
            '\\' -> out.append('\\')
            else -> {
                out.append('\\')
                out.append(next)
            }
        }
        index += 2
    }
    return out.toString()
}

private fun optionalTsv(value: String): String? =
    if (value.isEmpty()) null else unescapeTsvField(value)

/** One lesson row from `lessons.tsv`. */
data class Lesson(
    val unitId: String,
    val unitTitle: String,
    val scenarioId: String?,
    val canDo: String,
    val id: String,
    val order: Int,
    val title: String,
    val objective: String,
    val audioSummary: String,
) {
    companion object {
        fun parseLine(line: String): Lesson? {
            if (line.startsWith("unit_id\t") || line.isBlank()) return null
            val columns = line.split('\t')
            if (columns.size != 9) return null
            val order = columns[5].toIntOrNull() ?: return null
            return Lesson(
                unitId = unescapeTsvField(columns[0]),
                unitTitle = unescapeTsvField(columns[1]),
                scenarioId = optionalTsv(columns[2]),
                canDo = unescapeTsvField(columns[3]),
                id = unescapeTsvField(columns[4]),
                order = order,
                title = unescapeTsvField(columns[6]),
                objective = unescapeTsvField(columns[7]),
                audioSummary = unescapeTsvField(columns[8]),
            )
        }

        fun parse(text: String): List<Lesson> =
            text.lineSequence().mapNotNull(::parseLine).toList()
    }
}

/** One activity row from `activities.tsv`. */
data class Activity(
    val id: String,
    val lessonId: String,
    val order: Int,
    val kind: String,
    val strand: String,
    val objective: String,
    val title: String,
    val instruction: String,
    val content: String,
    val materials: List<String>,
    val successCriterion: String,
    val feedbackScriptId: String?,
    val assessmentRole: String,
    val recording: String,
    val audioRequirement: String,
    val audioStatus: String,
    val fallback: String,
    val practiceItemId: String?,
    val practiceTargetId: String?,
    val scenarioId: String?,
) {
    val isTestMode: Boolean
        get() = assessmentRole == "summative" || assessmentRole == "placement"

    val canRecord: Boolean
        get() = recording != "none" && !practiceTargetId.isNullOrEmpty()

    val listeningPending: Boolean
        get() = audioRequirement != "none" && audioStatus != "available"

    val lacksRealAudio: Boolean
        get() = audioStatus != "available"

    companion object {
        fun parseLine(line: String): Activity? {
            if (line.startsWith("activity_id\t") || line.isBlank()) return null
            val columns = line.split('\t')
            if (columns.size != 20) return null
            val order = columns[2].toIntOrNull() ?: return null
            return Activity(
                id = unescapeTsvField(columns[0]),
                lessonId = unescapeTsvField(columns[1]),
                order = order,
                kind = unescapeTsvField(columns[3]),
                strand = unescapeTsvField(columns[4]),
                objective = unescapeTsvField(columns[5]),
                title = unescapeTsvField(columns[6]),
                instruction = unescapeTsvField(columns[7]),
                content = unescapeTsvField(columns[8]),
                materials =
                    columns[9]
                        .split(',')
                        .filter { it.isNotEmpty() }
                        .map(::unescapeTsvField),
                successCriterion = unescapeTsvField(columns[10]),
                feedbackScriptId = optionalTsv(columns[11]),
                assessmentRole = unescapeTsvField(columns[12]),
                recording = unescapeTsvField(columns[13]),
                audioRequirement = unescapeTsvField(columns[14]),
                audioStatus = unescapeTsvField(columns[15]),
                fallback = unescapeTsvField(columns[16]),
                practiceItemId = optionalTsv(columns[17]),
                practiceTargetId = optionalTsv(columns[18]),
                scenarioId = optionalTsv(columns[19]),
            )
        }

        fun parse(text: String): List<Activity> =
            text.lineSequence().mapNotNull(::parseLine).toList()
    }
}

/** One display unit derived from the lesson rows. */
data class CourseUnit(
    val id: String,
    val title: String,
    val scenarioId: String?,
    val canDo: String,
    val lessonIds: List<String>,
)

/** Parsed curriculum TSV data. */
data class Curriculum(
    val lessons: List<Lesson>,
    val activities: List<Activity>,
) {
    fun units(): List<CourseUnit> {
        val result = mutableListOf<CourseUnit>()
        for (lesson in lessons) {
            val existing = result.firstOrNull { it.id == lesson.unitId }
            if (existing == null) {
                result +=
                    CourseUnit(
                        id = lesson.unitId,
                        title = lesson.unitTitle,
                        scenarioId = lesson.scenarioId,
                        canDo = lesson.canDo,
                        lessonIds = mutableListOf(lesson.id),
                    )
            } else {
                // Rebuild to keep the short immutable shape.
                val index = result.indexOf(existing)
                result[index] = existing.copy(lessonIds = existing.lessonIds + lesson.id)
            }
        }
        return result
    }

    fun activitiesFor(lessonId: String): List<Activity> =
        activities.filter { it.lessonId == lessonId }.sortedBy { it.order }

    companion object {
        fun parse(lessonsText: String, activitiesText: String): Curriculum =
            Curriculum(
                lessons = Lesson.parse(lessonsText),
                activities = Activity.parse(activitiesText),
            )
    }
}

/** In-memory completion state for one activity. */
enum class Completion {
    NOT_STARTED,
    IN_PROGRESS,
    COMPLETED,
    TEXT_COMPLETED_LISTENING_PENDING;

    val isCompleted: Boolean
        get() = this == COMPLETED || this == TEXT_COMPLETED_LISTENING_PENDING

    val label: String
        get() =
            when (this) {
                NOT_STARTED -> "未开始"
                IN_PROGRESS -> "进行中"
                COMPLETED -> "已完成"
                TEXT_COMPLETED_LISTENING_PENDING -> "文本回退完成 / 听力待补"
            }
}

/** One recorded first Test Attempt. */
data class TestAttempt(
    val evaluable: Boolean,
    val countable: Boolean,
    val code: String?,
    val line: String,
)

/** Per-activity in-memory progress. */
data class ActivityProgress(
    var completion: Completion = Completion.NOT_STARTED,
    var listeningPending: Boolean = false,
    var testAttempt: TestAttempt? = null,
    var practiceAttempts: Int = 0,
    var practiceRetries: Int = 0,
    var notEvaluable: Int = 0,
)

/** One take result passed into the state machine. */
sealed class LessonTake {
    data class Evaluated(val outcome: TakeOutcome) : LessonTake()

    data class Refused(val line: String) : LessonTake()

    data class Error(val message: String) : LessonTake()
}

/** Learner-facing practice feedback lines, matching the workshop flow. */
fun lessonFeedbackLines(outcome: TakeOutcome): List<String> =
    listOf(
        outcome.label,
        "本次评估：" + if (outcome.evaluated) "全部维度" else "部分维度",
        "时长：" + PackTuning.formatSeconds(outcome.seconds),
        "下一步：" + nextAction(outcome),
    )

/** TUI-equivalent Android learning state, kept in memory only. */
class LearningState(
    lessonsText: String,
    activitiesText: String,
) {
    val curriculum: Curriculum = Curriculum.parse(lessonsText, activitiesText)
    val progress: MutableMap<String, ActivityProgress> =
        linkedMapOf<String, ActivityProgress>().apply {
            for (activity in curriculum.activities) {
                put(activity.id, ActivityProgress())
            }
        }
    var screen: AppScreen = AppScreen.COURSE
        private set
    var selectedLesson: Int = 0
        private set
    var currentLesson: Int? = null
        private set
    var currentActivity: Int = 0
        private set
    var lastFeedback: MutableList<String> = mutableListOf()
        private set
    var lastMessage: String? = null
        private set

    fun nextLesson() {
        if (curriculum.lessons.isEmpty()) return
        selectedLesson = minOf(selectedLesson + 1, curriculum.lessons.lastIndex)
    }

    fun prevLesson() {
        selectedLesson = maxOf(selectedLesson - 1, 0)
    }

    fun selectedLessonOrNull(): Lesson? = curriculum.lessons.getOrNull(selectedLesson)

    fun openSelectedLesson(): Boolean = openLesson(selectedLesson)

    fun openLesson(index: Int): Boolean {
        if (index !in curriculum.lessons.indices) return false
        selectedLesson = index
        currentLesson = index
        currentActivity = 0
        resetTransient()
        screen = AppScreen.LESSON
        return true
    }

    fun openLessonById(lessonId: String): Boolean {
        val index = curriculum.lessons.indexOfFirst { it.id == lessonId }
        if (index < 0) return false
        return openLesson(index)
    }

    fun backToCourse() {
        screen = AppScreen.COURSE
    }

    fun openDiagnostic() {
        screen = AppScreen.DIAGNOSTIC
    }

    fun note(message: String) {
        lastMessage = message
    }

    fun currentLessonOrNull(): Lesson? = curriculum.lessons.getOrNull(currentLesson ?: -1)

    fun currentActivities(): List<Activity> =
        currentLessonOrNull()?.let { curriculum.activitiesFor(it.id) } ?: emptyList()

    fun currentActivityOrNull(): Activity? = currentActivities().getOrNull(currentActivity)

    fun progressFor(activityId: String): ActivityProgress? = progress[activityId]

    fun lessonCompletion(lesson: Lesson): Pair<Int, Int> {
        val activities = curriculum.activitiesFor(lesson.id)
        val completed =
            activities.count { activity ->
                progress[activity.id]?.completion?.isCompleted == true
            }
        return completed to activities.size
    }

    fun overallCompletion(): Pair<Int, Int> {
        val completed =
            curriculum.activities.count { activity ->
                progress[activity.id]?.completion?.isCompleted == true
            }
        return completed to curriculum.activities.size
    }

    fun nextActivity() {
        val size = currentActivities().size
        if (size == 0) return
        currentActivity = minOf(currentActivity + 1, size - 1)
        resetTransient()
    }

    fun prevActivity() {
        currentActivity = maxOf(currentActivity - 1, 0)
        resetTransient()
    }

    private fun resetTransient() {
        lastFeedback = mutableListOf()
        lastMessage = null
    }

    /** Mark the current activity done by self-check (no mastery Attempt). */
    fun completeCurrent(): Boolean {
        val activity = currentActivityOrNull() ?: return false
        val item = progressOf(activity.id)
        val pending = activity.listeningPending
        item.listeningPending = item.listeningPending || pending
        item.completion =
            if (pending) {
                Completion.TEXT_COMPLETED_LISTENING_PENDING
            } else {
                Completion.COMPLETED
            }
        lastFeedback = mutableListOf()
        lastMessage =
            if (pending) {
                "文本回退完成 / 听力待补（不记作听力掌握，自检不生成掌握度 Attempt）"
            } else {
                "活动已完成（自检，不生成掌握度 Attempt）"
            }
        return true
    }

    /**
     * Record one take for the current activity through a supplied take
     * function (production wires it to Recorder + AnalysisClient).
     */
    fun recordCurrent(
        contentItems: List<PracticeItem>,
        templates: List<ToneTemplate>,
        take: (PracticeItem, ToneTemplate) -> LessonTake,
    ): Boolean {
        val activity = currentActivityOrNull() ?: return false
        if (!activity.canRecord) {
            lastMessage = "这个活动不需要录音；按「完成自检」继续。"
            return false
        }
        val targetId = activity.practiceTargetId
        if (targetId.isNullOrEmpty()) {
            lastMessage = "这个活动没有可用的练习目标。"
            return false
        }
        val item = contentItems.firstOrNull { it.id == targetId }
        if (item == null) {
            lastMessage = "找不到练习目标：$targetId"
            return false
        }
        val template = ToneTemplate.find(templates, item.template)
        if (template == null) {
            lastMessage = "找不到调型模板：${item.template}"
            return false
        }
        val itemProgress = progressOf(activity.id)
        val alreadyTested = itemProgress.testAttempt != null
        val firstTest = activity.isTestMode && !alreadyTested
        if (firstTest) {
            return when (val result = take(item, template)) {
                is LessonTake.Error -> {
                    lastMessage = result.message
                    false
                }
                is LessonTake.Refused -> {
                    val attempt =
                        TestAttempt(
                            evaluable = false,
                            countable = false,
                            code = null,
                            line = "${result.line}；这次不可评（NotEvaluable），不计失败；已记录首次测试尝试。",
                        )
                    applyTest(activity, itemProgress, attempt, notEvaluable = true)
                    lastFeedback = mutableListOf()
                    lastMessage = attempt.line
                    true
                }
                is LessonTake.Evaluated -> {
                    val outcome = result.outcome
                    val evaluable = outcome.evaluated && outcome.code != "NotEvaluable"
                    val line =
                        if (evaluable) {
                            "首次测试尝试已记录（不即时反馈或重试）"
                        } else {
                            "这次不可评（NotEvaluable），不计失败；已记录首次测试尝试。"
                        }
                    val attempt =
                        TestAttempt(
                            evaluable = evaluable,
                            countable = evaluable,
                            code = if (evaluable) outcome.code else null,
                            line = line,
                        )
                    applyTest(activity, itemProgress, attempt, notEvaluable = !evaluable)
                    lastFeedback = mutableListOf()
                    lastMessage = line
                    true
                }
            }
        }
        return when (val result = take(item, template)) {
            is LessonTake.Error -> {
                lastMessage = result.message
                false
            }
            is LessonTake.Refused -> {
                itemProgress.practiceAttempts += 1
                itemProgress.notEvaluable += 1
                if (activity.isTestMode) itemProgress.practiceRetries += 1
                markInProgress(itemProgress)
                lastFeedback =
                    mutableListOf(
                        result.line,
                        "这次不计掌握度；不算失败。",
                    )
                lastMessage = if (activity.isTestMode) "测试后的重试已另记练习。" else null
                true
            }
            is LessonTake.Evaluated -> {
                val outcome = result.outcome
                itemProgress.practiceAttempts += 1
                val notEvaluable = !outcome.evaluated || outcome.code == "NotEvaluable"
                if (notEvaluable) itemProgress.notEvaluable += 1
                if (activity.isTestMode) itemProgress.practiceRetries += 1
                markInProgress(itemProgress)
                lastFeedback = lessonFeedbackLines(outcome).toMutableList()
                lastMessage = if (activity.isTestMode) "测试后的重试已另记练习。" else null
                true
            }
        }
    }

    private fun progressOf(activityId: String): ActivityProgress =
        progress.getOrPut(activityId) { ActivityProgress() }

    private fun markInProgress(itemProgress: ActivityProgress) {
        if (!itemProgress.completion.isCompleted) {
            itemProgress.completion = Completion.IN_PROGRESS
        }
    }

    private fun applyTest(
        activity: Activity,
        itemProgress: ActivityProgress,
        attempt: TestAttempt,
        notEvaluable: Boolean,
    ) {
        val pending = activity.listeningPending
        itemProgress.testAttempt = attempt
        itemProgress.listeningPending = itemProgress.listeningPending || pending
        itemProgress.completion =
            if (pending) {
                Completion.TEXT_COMPLETED_LISTENING_PENDING
            } else {
                Completion.COMPLETED
            }
        if (notEvaluable) itemProgress.notEvaluable += 1
    }
}
