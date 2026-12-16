package org.polylect.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Android learning-mode flow tests (T35 / PR26).
 *
 * These run on the JVM host with the shared assets. Recording is injected
 * through the same take callback the Compose layer wires to Recorder +
 * AnalysisClient; the state machine covers practice vs test mode,
 * fallback honesty, in-memory progress and the old diagnostic entry.
 */
class LessonFlowTest {
    private fun resource(name: String): String =
        javaClass.classLoader!!.getResourceAsStream(name)!!
            .bufferedReader()
            .use { it.readText() }

    private fun lessonsText(): String = resource("lessons.tsv")

    private fun activitiesText(): String = resource("activities.tsv")

    private fun contentText(): String = resource("content.tsv")

    private fun templatesText(): String = resource("tone_templates.tsv")

    private fun cleanOutcome(): TakeOutcome =
        TakeOutcome(
            code = "ToneContourWrong",
            evaluated = true,
            clean = false,
            seconds = 0.84,
            observed = listOf(0.0),
            registerShift = 0.0,
        )

    @Test
    fun lesson_catalog_parses_shared_tsv() {
        val curriculum = Curriculum.parse(lessonsText(), activitiesText())
        assertEquals(31, curriculum.lessons.size)
        assertEquals(52, curriculum.activities.size)
        assertEquals(7, curriculum.units().size)
        assertEquals(2, curriculum.activitiesFor("les-sc0001-01").size)
        val items = PracticeItem.parse(contentText())
        for (activity in curriculum.activities) {
            assertTrue(activity.id, activity.title.isNotBlank())
            assertTrue(activity.id, activity.objective.isNotBlank())
            assertTrue(activity.id, activity.content.isNotBlank())
            if (activity.audioStatus != "available") {
                assertTrue(activity.id, activity.fallback.isNotBlank())
                assertTrue(activity.id, activity.content.contains("文本回退"))
            }
            if (!activity.practiceTargetId.isNullOrEmpty()) {
                assertTrue(
                    "${activity.id}: ${activity.practiceTargetId}",
                    items.any { it.id == activity.practiceTargetId },
                )
            }
        }
        val templates = ToneTemplate.parse(templatesText())
        for (activity in curriculum.activities) {
            if (activity.canRecord) {
                val item = items.first { it.id == activity.practiceTargetId }
                assertNotNull(activity.id, ToneTemplate.find(templates, item.template))
            }
        }
    }

    @Test
    fun test_lesson_flow_android() {
        val learning = LearningState(lessonsText(), activitiesText())
        assertEquals(AppScreen.COURSE, learning.screen)
        val overview = courseOverviewLines(learning)
        assertTrue(overview.any { it.contains("总进度") })
        assertTrue(overview.any { it.contains("无真人音频") })
        assertTrue(overview.any { it.contains("耳语") })
        assertTrue(overview.any { it.contains("能点一杯饮料并确认价格") })
        assertTrue(overview.any { it.contains("知道先理解、再辨听、再产出的学习顺序") })
        assertTrue(overview.any { it.contains("can-do 地图") })

        learning.nextLesson()
        assertEquals(1, learning.selectedLesson)
        learning.prevLesson()
        assertEquals(0, learning.selectedLesson)

        assertTrue(learning.openLessonById("les-orientation-01"))
        assertEquals(AppScreen.LESSON, learning.screen)
        val lesson = learning.currentLessonOrNull()
        assertNotNull(lesson)
        assertEquals("声音地图与学习方式", lesson!!.title)
        assertEquals(4, learning.currentActivities().size)
        val activity = learning.currentActivityOrNull()
        assertNotNull(activity)
        assertEquals("act-orientation-01-01", activity!!.id)
        assertTrue(activityAudioNotice(activity).contains("无真人音频"))
        assertTrue(activity.fallback.isNotBlank())

        assertTrue(learning.completeCurrent())
        val progress = learning.progressFor("act-orientation-01-01")
        assertNotNull(progress)
        assertEquals(Completion.TEXT_COMPLETED_LISTENING_PENDING, progress!!.completion)
        assertTrue(progress.listeningPending)
        assertNull(progress.testAttempt)
        assertEquals(0, progress.practiceAttempts)
        assertTrue(learning.lastMessage.orEmpty().contains("听力待补"))
        assertFalse(learning.lastMessage.orEmpty().contains("已掌握听力"))

        learning.backToCourse()
        assertEquals(AppScreen.COURSE, learning.screen)
        assertEquals(1 to 52, learning.overallCompletion())
        learning.openDiagnostic()
        assertEquals(AppScreen.DIAGNOSTIC, learning.screen)
        learning.backToCourse()
        assertEquals(AppScreen.COURSE, learning.screen)

        val items = PracticeItem.parse(contentText())
        val templates = ToneTemplate.parse(templatesText())
        assertTrue(learning.openLessonById("les-sc0001-03"))
        val practiceActivity = learning.currentActivityOrNull()!!
        assertEquals("practice", practiceActivity.assessmentRole)
        var recordedTarget: String? = null
        assertTrue(
            learning.recordCurrent(items, templates) { item, _ ->
                recordedTarget = item.id
                LessonTake.Evaluated(cleanOutcome())
            },
        )
        assertEquals(practiceActivity.practiceTargetId, recordedTarget)
        val practiceProgress = learning.progressFor(practiceActivity.id)!!
        assertEquals(1, practiceProgress.practiceAttempts)
        assertNull(practiceProgress.testAttempt)
        assertTrue(learning.lastFeedback.any { it.startsWith("下一步：") })
        assertTrue(learning.lastFeedback.isNotEmpty())
        assertEquals(Completion.IN_PROGRESS, practiceProgress.completion)
    }

    @Test
    fun lesson_content_helpers_are_beginner_friendly() {
        val learning = LearningState(lessonsText(), activitiesText())
        assertTrue(learning.openLessonById("les-sc0001-03"))
        val activity = learning.currentActivityOrNull()!!
        val lines = contentLines(activity.content)
        assertTrue("content should have multiple readable lines", lines.size > 1)
        assertTrue(lines.any { it.contains("文本回退") })
        val items = PracticeItem.parse(contentText())
        val target = items.firstOrNull { it.id == activity.practiceTargetId }
        assertNotNull(target)
        val hint = practiceTargetHint(target)
        assertNotNull(hint)
        assertTrue(hint!!.contains("录音目标："))
        assertTrue(hint.contains(target!!.hanzi))
        assertTrue(hint.contains(target.roman))
    }

    @Test
    fun lesson_action_hint_explains_no_audio_and_record_paths() {
        val learning = LearningState(lessonsText(), activitiesText())
        assertTrue(learning.openLessonById("les-sc0001-01"))
        val reading = learning.currentActivityOrNull()!!
        assertFalse(reading.canRecord)
        val readingHint = lessonActionHint(reading)
        assertTrue(readingHint.contains("阅读/理解"))
        assertTrue(readingHint.contains("不录音"))
        assertTrue(readingHint.contains("暂无真人示范音频"))

        assertTrue(learning.openLessonById("les-sc0001-03"))
        val practice = learning.currentActivityOrNull()!!
        assertTrue(practice.canRecord)
        assertTrue(lessonActionHint(practice).contains("录一条（练习）"))
        assertTrue(lessonActionHint(practice).contains("不要耳语"))

        assertTrue(learning.openLessonById("les-sc0001-04"))
        val test = learning.currentActivityOrNull()!!
        assertTrue(test.isTestMode)
        assertTrue(lessonActionHint(test).contains("录一条（测试）"))
    }

    @Test
    fun lesson_test_mode_records_first_test_and_retries_as_practice() {
        val learning = LearningState(lessonsText(), activitiesText())
        val items = PracticeItem.parse(contentText())
        val templates = ToneTemplate.parse(templatesText())
        assertTrue(learning.openLessonById("les-sc0001-04"))
        val activity = learning.currentActivityOrNull()!!
        assertTrue(activity.isTestMode)
        assertTrue(activity.canRecord)

        var calls = 0
        assertTrue(
            learning.recordCurrent(items, templates) { _, _ ->
                calls += 1
                LessonTake.Refused("环境噪声太大")
            },
        )
        assertEquals(1, calls)
        val afterTest = learning.progressFor(activity.id)!!
        val attempt = afterTest.testAttempt
        assertNotNull(attempt)
        assertFalse(attempt!!.evaluable)
        assertFalse(attempt.countable)
        assertEquals(1, afterTest.notEvaluable)
        assertTrue(learning.lastFeedback.isEmpty())
        assertTrue(learning.lastMessage.orEmpty().contains("首次测试尝试"))
        assertTrue(learning.lastMessage.orEmpty().contains("不计失败"))

        assertTrue(
            learning.recordCurrent(items, templates) { _, _ ->
                calls += 1
                LessonTake.Evaluated(cleanOutcome())
            },
        )
        assertEquals(2, calls)
        val afterRetry = learning.progressFor(activity.id)!!
        assertEquals(attempt, afterRetry.testAttempt)
        assertEquals(1, afterRetry.practiceAttempts)
        assertEquals(1, afterRetry.practiceRetries)
        assertTrue(learning.lastMessage.orEmpty().contains("重试已另记练习"))
        assertTrue(learning.lastFeedback.any { it.startsWith("下一步：") })
    }

    @Test
    fun lesson_recording_refusal_is_not_evaluable_and_not_a_failure() {
        val learning = LearningState(lessonsText(), activitiesText())
        val items = PracticeItem.parse(contentText())
        val templates = ToneTemplate.parse(templatesText())
        assertTrue(learning.openLessonById("les-sc0001-03"))
        val activity = learning.currentActivityOrNull()!!
        assertTrue(
            learning.recordCurrent(items, templates) { _, _ ->
                LessonTake.Refused("环境噪声太大")
            },
        )
        val progress = learning.progressFor(activity.id)!!
        assertEquals(1, progress.practiceAttempts)
        assertEquals(1, progress.notEvaluable)
        assertNull(progress.testAttempt)
        assertTrue(learning.lastFeedback.any { it.contains("不计掌握度") || it.contains("不算失败") })
    }

    @Test
    fun lesson_progress_is_in_memory_only_and_diagnostic_entry_remains() {
        val first = LearningState(lessonsText(), activitiesText())
        assertTrue(first.openLessonById("les-sc0001-01"))
        assertTrue(first.completeCurrent())
        assertEquals(1 to 52, first.overallCompletion())
        val second = LearningState(lessonsText(), activitiesText())
        assertEquals(0 to 52, second.overallCompletion())
        assertEquals(AppScreen.COURSE, second.screen)
        second.openDiagnostic()
        assertEquals(AppScreen.DIAGNOSTIC, second.screen)
        assertTrue(second.openLessonById("les-sc0001-01"))
        assertEquals(AppScreen.LESSON, second.screen)
        second.backToCourse()
        assertEquals(AppScreen.COURSE, second.screen)
    }
}
