package org.polylect.app

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import uniffi.engine_ffi.FfiCalibration

/** Pure overview lines used by the course screen and tests. */
fun courseOverviewLines(learning: LearningState): List<String> {
    val (done, total) = learning.overallCompletion()
    val lines = mutableListOf<String>()
    lines += "总进度：$done/$total 活动"
    lines += "用法：选课 → 看活动内容 → 无录音活动点「完成自检（不录音）」；带录音活动点「录一条」。"
    lines += "录音提示：正常出声、不要耳语；小声或耳语会被拒评（不计失败），可调整麦克风距离/音量后重录。"
    lines += "无真人音频提示：当前没有可播放示范音；文本回退只完成理解/自检，听力目标保持待补，不冒充听力训练。"
    for (lesson in learning.curriculum.lessons) {
        val (lessonDone, lessonTotal) = learning.lessonCompletion(lesson)
        lines +=
            "${lesson.unitTitle} / ${lesson.title} · " +
                "$lessonDone/$lessonTotal · 目标：${lesson.objective} · 音频:${lesson.audioSummary}"
    }
    lines += "can-do 地图："
    for (unit in learning.curriculum.units()) {
        lines += "${unit.scenarioId ?: unit.id} ${unit.title} can-do：${unit.canDo}"
    }
    return lines
}

/** Split generated activity content into readable lines for beginners. */
fun contentLines(content: String): List<String> =
    content
        .split('；', '\n')
        .map { it.trim() }
        .filter { it.isNotEmpty() }

/** Resolve the single-character target so the learner sees the word before recording. */
fun practiceTargetHint(item: PracticeItem?): String? =
    item?.let {
        val parts =
            listOf(it.hanzi, it.roman, it.gloss)
                .filter { part -> part.isNotBlank() }
                .joinToString("  ")
        "录音目标：$parts（声调 ${it.tone}；当前只检查这个单字的声调）"
    }

/** One-line next step so a beginner knows how to use the activity. */
fun lessonActionHint(activity: Activity): String =
    when {
        activity.canRecord && activity.isTestMode ->
            "下一步：先看内容；首次测试点「录一条（测试）」记录第一次尝试；也可点「完成自检」。录音时正常出声，不要耳语。"
        activity.canRecord ->
            "下一步：先看上面的内容；可点「录一条（练习）」跟读目标，或点「完成自检」。录音时正常出声，不要耳语。"
        else ->
            "下一步：先看上面的目标、说明和内容；本活动只需阅读/理解，然后点「完成自检（不录音）」；当前版本暂无真人示范音频。"
    }

/** Audio status text; missing/synthetic never claims listening mastery. */
fun activityAudioNotice(activity: Activity): String =
    when (activity.audioStatus) {
        "missing" -> "音频：missing（无真人音频）— 文本回退；听力目标待补，不冒充听力训练"
        "synthetic_only" -> "音频：synthetic_only（无真人音频，只有合成声调哨）— 不是真人示范；听力目标待补"
        else -> "音频：${activity.audioStatus}"
    }

/**
 * Top-level Android app with course-first entry and the old
 * single-character diagnostic entry kept behind a button (PR26 / T35).
 */
@Composable
fun PolylectApp(
    items: List<PracticeItem>,
    templates: List<ToneTemplate>,
    lessonsText: String,
    activitiesText: String,
    recorder: Recorder,
    client: AnalysisClient,
) {
    val learning = remember(lessonsText, activitiesText) { LearningState(lessonsText, activitiesText) }
    var revision by remember { mutableStateOf(0) }
    var recording by remember { mutableStateOf(false) }
    var pendingLessonRecord by remember { mutableStateOf(false) }
    val calibration = remember { mutableStateOf<FfiCalibration?>(null) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    val recordLesson: () -> Unit = {
        if (!recording) {
            scope.launch {
                recording = true
                try {
                    withContext(Dispatchers.Default) {
                        learning.recordCurrent(items, templates) { item, template ->
                            takeLessonAudio(item, template, recorder, client, calibration.value) { fresh ->
                                calibration.value = fresh
                            }
                        }
                    }
                } finally {
                    recording = false
                    revision += 1
                }
            }
        }
    }
    val permissionRequest =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                learning.note("麦克风权限已允许")
                revision += 1
                if (pendingLessonRecord) {
                    pendingLessonRecord = false
                    recordLesson()
                }
            } else {
                pendingLessonRecord = false
                learning.note("需要麦克风权限：请在系统设置里允许 Polylect 使用麦克风")
                revision += 1
            }
        }
    val requestLessonRecord: () -> Unit = {
        if (!recording) {
            val granted =
                ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                    PackageManager.PERMISSION_GRANTED
            if (!granted) {
                pendingLessonRecord = true
                learning.note("请允许 Polylect 使用麦克风")
                revision += 1
                permissionRequest.launch(Manifest.permission.RECORD_AUDIO)
            } else {
                recordLesson()
            }
        }
    }

    when (learning.screen) {
        AppScreen.COURSE ->
            CourseScreen(
                learning = learning,
                revision = revision,
                contentVersion = BuildConfig.CONTENT_VERSION,
                onPreviousLesson = {
                    learning.prevLesson()
                    revision += 1
                },
                onNextLesson = {
                    learning.nextLesson()
                    revision += 1
                },
                onOpenLesson = { index ->
                    if (learning.openLesson(index)) revision += 1
                },
                onOpenDiagnostic = {
                    learning.openDiagnostic()
                    revision += 1
                },
            )
        AppScreen.LESSON ->
            LessonScreen(
                learning = learning,
                items = items,
                revision = revision,
                contentVersion = BuildConfig.CONTENT_VERSION,
                isRecording = recording,
                onBackToCourse = {
                    learning.backToCourse()
                    revision += 1
                },
                onPreviousActivity = {
                    learning.prevActivity()
                    revision += 1
                },
                onNextActivity = {
                    learning.nextActivity()
                    revision += 1
                },
                onComplete = {
                    learning.completeCurrent()
                    revision += 1
                },
                onRecord = requestLessonRecord,
            )
        AppScreen.DIAGNOSTIC ->
            // Read `revision` inside this branch so the callback below can
            // trigger a recomposition; otherwise `learning.screen` is a
            // plain object and the "返回课程" button appears dead.
            key(revision) {
                PracticeApp(
                    items = items,
                    templates = templates,
                    recorder = recorder,
                    client = client,
                    onBackToCourse = {
                        learning.backToCourse()
                        revision += 1
                    },
                )
            }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CourseScreen(
    learning: LearningState,
    revision: Int,
    contentVersion: String,
    onPreviousLesson: () -> Unit,
    onNextLesson: () -> Unit,
    onOpenLesson: (Int) -> Unit,
    onOpenDiagnostic: () -> Unit,
) {
    val units = remember(revision) { learning.curriculum.units() }
    val lessons = remember(revision) { learning.curriculum.lessons }
    val overview = remember(revision) { courseOverviewLines(learning) }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Polylect 学习模式 · $contentVersion") },
            )
        },
    ) { padding ->
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text(overview.first(), style = MaterialTheme.typography.titleMedium)
                        Text(
                            overview[1],
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        Spacer(modifier = Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(onClick = onPreviousLesson, modifier = Modifier.weight(1f)) {
                                Text("上一课")
                            }
                            OutlinedButton(onClick = onNextLesson, modifier = Modifier.weight(1f)) {
                                Text("下一课")
                            }
                        }
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(
                            onClick = { learning.selectedLessonOrNull()?.let { onOpenLesson(lessons.indexOf(it)) } },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text("打开当前课")
                        }
                        Spacer(modifier = Modifier.height(8.dp))
                        OutlinedButton(
                            onClick = onOpenDiagnostic,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text("旧单字诊断")
                        }
                    }
                }
            }
            for (unit in units) {
                item {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(16.dp)) {
                            Text(unit.title, style = MaterialTheme.typography.titleMedium)
                            if (unit.canDo.isNotBlank()) {
                                Text("can-do：${unit.canDo}", style = MaterialTheme.typography.bodyMedium)
                            }
                        }
                    }
                }
                val unitLessons = lessons.filter { it.unitId == unit.id }
                items(unitLessons) { lesson ->
                    val (done, total) = learning.lessonCompletion(lesson)
                    val index = lessons.indexOf(lesson)
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(16.dp)) {
                            Text(lesson.title, style = MaterialTheme.typography.titleSmall)
                            Text("目标：${lesson.objective}", style = MaterialTheme.typography.bodySmall)
                            Text(
                                "进度：$done/$total · 音频：${lesson.audioSummary}",
                                style = MaterialTheme.typography.bodySmall,
                            )
                            Spacer(modifier = Modifier.height(6.dp))
                            OutlinedButton(
                                onClick = { onOpenLesson(index) },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text("打开")
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LessonScreen(
    learning: LearningState,
    items: List<PracticeItem>,
    revision: Int,
    contentVersion: String,
    onBackToCourse: () -> Unit,
    onPreviousActivity: () -> Unit,
    onNextActivity: () -> Unit,
    onComplete: () -> Unit,
    onRecord: () -> Unit,
    isRecording: Boolean = false,
) {
    val lesson = remember(revision) { learning.currentLessonOrNull() }
    val activities = remember(revision) { learning.currentActivities() }
    val activity = activities.getOrNull(learning.currentActivity)
    val (lessonDone, lessonTotal) = remember(revision) { lesson?.let { learning.lessonCompletion(it) } ?: (0 to 0) }
    val (overallDone, overallTotal) = remember(revision) { learning.overallCompletion() }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("学习模式 · $contentVersion") },
            )
        },
    ) { padding ->
        if (lesson == null) {
            Column(modifier = Modifier.fillMaxSize().padding(padding).padding(16.dp)) {
                Text("没有打开的课")
                Button(onClick = onBackToCourse) { Text("返回课程") }
            }
            return@Scaffold
        }
        Column(
            modifier =
                Modifier
                    .fillMaxSize()
                    .padding(padding)
                    .verticalScroll(rememberScrollState())
                    .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            OutlinedButton(onClick = onBackToCourse, modifier = Modifier.fillMaxWidth()) {
                Text("返回课程")
            }
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("${lesson.unitTitle} / ${lesson.title}", style = MaterialTheme.typography.titleMedium)
                    Text(
                        "进度：$lessonDone/$lessonTotal 活动 · 总进度 $overallDone/$overallTotal · 音频汇总 ${lesson.audioSummary}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text("课目标：${lesson.objective}", style = MaterialTheme.typography.bodyMedium)
                    Text("can-do：${lesson.canDo}", style = MaterialTheme.typography.bodySmall)
                }
            }
            if (activity == null) {
                Text("本课没有活动")
            } else {
                val targetItem =
                    items.firstOrNull { it.id == activity.practiceTargetId }
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text(
                            "活动 ${learning.currentActivity + 1}/${activities.size} · " +
                                "${activity.kind} / ${activity.strand} / ${activity.assessmentRole}",
                            style = MaterialTheme.typography.labelLarge,
                        )
                        Text(activity.title, style = MaterialTheme.typography.titleMedium)
                        Text("目标：${activity.objective}", style = MaterialTheme.typography.bodyMedium)
                        Text("说明：${activity.instruction}", style = MaterialTheme.typography.bodySmall)
                        practiceTargetHint(targetItem)?.let {
                            Text(it, style = MaterialTheme.typography.titleSmall)
                        }
                        Text("内容：", style = MaterialTheme.typography.bodySmall)
                        for (line in contentLines(activity.content)) {
                            Text("· $line", style = MaterialTheme.typography.bodyMedium)
                        }
                        Text(activityAudioNotice(activity), style = MaterialTheme.typography.bodySmall)
                        if (activity.fallback.isNotBlank()) {
                            Text("回退：${activity.fallback}", style = MaterialTheme.typography.bodySmall)
                        }
                        Text(lessonActionHint(activity), style = MaterialTheme.typography.bodyMedium)
                        if (isRecording) {
                            Text(
                                "正在录音：正常出声（不要耳语），说上面的目标字；说完稍候，正在分析…",
                                style = MaterialTheme.typography.bodyMedium,
                            )
                        }
                        if (activity.canRecord) {
                            if (activity.isTestMode) {
                                Text(
                                    "测试态：首次尝试记 Test，不即时给过程反馈或重试；重试另记练习；NotEvaluable 不计失败",
                                    style = MaterialTheme.typography.bodySmall,
                                )
                            } else {
                                Text(
                                    "练习态录音（可选）：复用现有诊断与反馈；当前引擎只检查单字声调，" +
                                        "目标 ${activity.practiceTargetId.orEmpty()}，不是整句评分",
                                    style = MaterialTheme.typography.bodySmall,
                                )
                            }
                        } else {
                            Text(
                                "本活动不录音：按「完成自检（不录音）」继续（不生成掌握度 Attempt）",
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        val progress = learning.progressFor(activity.id)
                        Text(
                            "本活动状态：${progress?.completion?.label ?: Completion.NOT_STARTED.label}",
                            style = MaterialTheme.typography.bodySmall,
                        )
                        progress?.testAttempt?.let { attempt ->
                            Text("首次 Test：${attempt.line}", style = MaterialTheme.typography.bodySmall)
                        }
                        if ((progress?.practiceAttempts ?: 0) > 0) {
                            Text(
                                "练习尝试：${progress?.practiceAttempts}（重试另记练习 ${progress?.practiceRetries} · " +
                                    "NotEvaluable ${progress?.notEvaluable}）",
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    OutlinedButton(
                        onClick = onPreviousActivity,
                        enabled = !isRecording,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("上一活动")
                    }
                    OutlinedButton(
                        onClick = onNextActivity,
                        enabled = !isRecording,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("下一活动")
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    OutlinedButton(
                        onClick = onComplete,
                        enabled = !isRecording,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(if (activity.canRecord) "完成自检" else "完成自检（不录音）")
                    }
                    if (activity.canRecord) {
                        Button(
                            onClick = onRecord,
                            enabled = !isRecording,
                            modifier = Modifier.weight(1f),
                        ) {
                            Text(
                                if (isRecording) {
                                    "录音中…"
                                } else if (activity.isTestMode) {
                                    "录一条（测试）"
                                } else {
                                    "录一条（练习）"
                                },
                            )
                        }
                    }
                }
                learning.lastMessage?.let { message ->
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(16.dp)) {
                            Text("提示：$message", style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
                if (learning.lastFeedback.isNotEmpty()) {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(16.dp)) {
                            for (line in learning.lastFeedback) {
                                Text(line, style = MaterialTheme.typography.bodyMedium)
                            }
                        }
                    }
                }
            }
        }
    }
}
