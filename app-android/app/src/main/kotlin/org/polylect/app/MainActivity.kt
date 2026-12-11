package org.polylect.app

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import uniffi.engine_ffi.FfiCalibration
import uniffi.engine_ffi.FfiGate

/** The single activity; no navigation stack and no network (PR21). */
class MainActivity : ComponentActivity() {
    private val requestMicrophone =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            requestMicrophone.launch(Manifest.permission.RECORD_AUDIO)
        }
        val rows = FixtureLoader.load(this)
        val recorder: Recorder = MicrophoneRecorder()
        setContent {
            MaterialTheme {
                PracticeApp(rows, recorder, AnalysisClient())
            }
        }
    }
}

/** Load the fixture assets shipped with the app. */
object FixtureLoader {
    fun load(context: android.content.Context): List<FixtureRow> {
        val text =
            context.assets.open("takes.tsv").bufferedReader().use { reader ->
                reader.readText()
            }
        return FixtureRow.parse(text)
    }
}

@Composable
fun PracticeApp(
    rows: List<FixtureRow>,
    recorder: Recorder,
    client: AnalysisClient,
) {
    var row by remember { mutableStateOf(rows.firstOrNull()) }
    var outcome by remember { mutableStateOf<TakeOutcome?>(null) }
    var refusal by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var calibration by remember { mutableStateOf<FfiCalibration?>(null) }
    val scope = rememberCoroutineScope()
    // The app's own content version, embedded at build time, must match
    // what the engine reports; a mismatch is a packaging bug.
    val embedded = BuildConfig.CONTENT_VERSION
    val engine = remember { client.contentVersion() }
    val version = if (embedded == engine) embedded else "$embedded (engine $engine)"

    val state =
        PracticeState(
            row = row,
            outcome = outcome,
            refusal = refusal,
            error = error,
            calibration = calibration,
            contentVersion = version,
            canDo = SCENARIOS.associate { (id, _) -> id to "可开始" },
        )

    PracticeScreen(
        state = state,
        onScenario = { id ->
            val order = SCENARIOS.indexOfFirst { (scenarioId, _) -> scenarioId == id }
            row = rows.getOrNull(order % rows.size.coerceAtLeast(1)) ?: rows.firstOrNull()
            outcome = null
            refusal = null
            error = null
        },
        onRecord = {
            scope.launch {
                outcome = null
                refusal = null
                error = null
                try {
                    val take =
                        withContext(Dispatchers.Default) {
                            trimSilence(recorder.record(AudioConfig.MAX_SECONDS.toDouble()))
                        }
                    val expected = row?.let { PackTuning.expectedSeconds(it.tone) } ?: 1.0
                    when (val gate = withContext(Dispatchers.Default) { client.gate(take, expected) }) {
                        is FfiGate.Refused -> refusal = gate.refusal.line
                        is FfiGate.Evaluable -> {
                            val current = row
                            if (current == null) {
                                error = "没有可练习的条目"
                            } else {
                                if (calibration == null) {
                                    calibration =
                                        runCatching { withContext(Dispatchers.Default) { client.calibrate(take) } }
                                            .getOrNull()
                                }
                                outcome =
                                    withContext(Dispatchers.Default) {
                                        client.analyse(take, current, calibration)
                                    }
                            }
                        }
                    }
                } catch (failure: RecorderError) {
                    error = failure.reason
                }
            }
        },
    )
}