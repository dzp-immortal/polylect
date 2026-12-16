package org.polylect.app

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import uniffi.engine_ffi.FfiCalibration
import uniffi.engine_ffi.FfiGate

/** The single activity; no navigation stack and no network (PR21). */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val items = ContentLoader.loadItems(this)
        val templates = ContentLoader.loadTemplates(this)
        val lessons = ContentLoader.loadLessons(this)
        val activities = ContentLoader.loadActivities(this)
        val recorder: Recorder = MicrophoneRecorder()
        setContent {
            MaterialTheme {
                PolylectApp(items, templates, lessons, activities, recorder, AnalysisClient())
            }
        }
    }
}

@Composable
fun PracticeApp(
    items: List<PracticeItem>,
    templates: List<ToneTemplate>,
    recorder: Recorder,
    client: AnalysisClient,
    onBackToCourse: (() -> Unit)? = null,
) {
    var scenarioId by remember { mutableStateOf(SCENARIOS.first().first) }
    var itemIndex by remember { mutableStateOf(0) }
    var outcome by remember { mutableStateOf<TakeOutcome?>(null) }
    var refusal by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var calibration by remember { mutableStateOf<FfiCalibration?>(null) }
    var recording by remember { mutableStateOf(false) }
    var pendingRecord by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    // The app's own content version, embedded at build time, must match
    // what the engine reports; a mismatch is a packaging bug.
    val embedded = BuildConfig.CONTENT_VERSION
    val engine = remember { client.contentVersion() }
    val version = if (embedded == engine) embedded else "$embedded (engine $engine)"

    val scenarioName = SCENARIOS.firstOrNull { it.first == scenarioId }?.second ?: scenarioId
    val scenarioItems = remember(items, scenarioId) { PracticeItem.inScenario(items, scenarioId) }
    val item = if (scenarioItems.isEmpty()) null else scenarioItems[itemIndex % scenarioItems.size]
    val position = if (item == null) 0 else (itemIndex % scenarioItems.size) + 1

    val state =
        PracticeState(
            item = item,
            scenarioId = scenarioId,
            scenarioName = scenarioName,
            position = position,
            total = scenarioItems.size,
            outcome = outcome,
            refusal = refusal,
            error = error,
            calibration = calibration,
            contentVersion = version,
            canDo = SCENARIOS.associate { (id, _) -> id to "可开始" },
        )

    val startRecording: () -> Unit = {
        if (!recording) {
            scope.launch {
                recording = true
                outcome = null
                refusal = null
                error = null
                try {
                    val currentItem = item
                    if (currentItem == null) {
                        error = "这个场景没有可练习的条目"
                        return@launch
                    }
                    val template = ToneTemplate.find(templates, currentItem.template)
                    if (template == null) {
                        error = "找不到调型模板：${currentItem.template}"
                        return@launch
                    }
                    val expected = PackTuning.expectedSeconds(currentItem.tone)
                    val maxSeconds = maxOf(expected * 2.0, 1.0)
                    // Keep the raw take: the engine's gate/estimate now
                    // normalises voiced ratio and SNR over the speech span,
                    // so leading/trailing silence does not cause false
                    // LowSnr/LowVoicedRatio refusals.
                    val take =
                        withContext(Dispatchers.Default) {
                            recorder.record(maxSeconds)
                        }
                    when (
                        val gate =
                            withContext(Dispatchers.Default) { client.gate(take, expected) }
                    ) {
                        is FfiGate.Refused -> refusal = gate.refusal.line
                        is FfiGate.Evaluable -> {
                            if (calibration == null) {
                                calibration =
                                    runCatching {
                                        withContext(Dispatchers.Default) { client.calibrate(take) }
                                    }.getOrNull()
                            }
                            outcome =
                                withContext(Dispatchers.Default) {
                                    client.analyse(take, currentItem, template, calibration)
                                }
                        }
                    }
                } catch (failure: RecorderError) {
                    error = failure.reason
                } catch (failure: Exception) {
                    error = "分析失败：" + (failure.message ?: failure.javaClass.simpleName)
                } finally {
                    recording = false
                }
            }
        }
    }
    val permissionRequest =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                error = null
                if (pendingRecord) {
                    pendingRecord = false
                    startRecording()
                }
            } else {
                pendingRecord = false
                error = "需要麦克风权限：请在系统设置里允许 Polylect 使用麦克风"
            }
        }

    PracticeScreen(
        state = state,
        onScenario = { id ->
            scenarioId = id
            itemIndex = 0
            outcome = null
            refusal = null
            error = null
            calibration = null
        },
        onPrevious = {
            if (scenarioItems.isNotEmpty()) {
                itemIndex = (itemIndex - 1 + scenarioItems.size) % scenarioItems.size
            }
            outcome = null
            refusal = null
            error = null
        },
        onNext = {
            if (scenarioItems.isNotEmpty()) {
                itemIndex = (itemIndex + 1) % scenarioItems.size
            }
            outcome = null
            refusal = null
            error = null
        },
        onRecord = {
            if (!recording) {
                val granted =
                    ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                        PackageManager.PERMISSION_GRANTED
                if (!granted) {
                    pendingRecord = true
                    error = "请允许 Polylect 使用麦克风"
                    permissionRequest.launch(Manifest.permission.RECORD_AUDIO)
                } else {
                    startRecording()
                }
            }
        },
        isRecording = recording,
        onBackToCourse = onBackToCourse,
    )
}
