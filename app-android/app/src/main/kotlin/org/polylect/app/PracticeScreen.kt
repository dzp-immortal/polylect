package org.polylect.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import uniffi.engine_ffi.FfiCalibration

/**
 * One practice attempt shown to the learner (T27).
 *
 * The screen has three parts and no score:
 *  - what to say (one real character from the selected scenario, with
 *    its Wu romanisation);
 *  - one verdict with its scope, plus the next action;
 *  - the six scenarios and their can-do state.
 *
 * The verdict never carries a 0-100 number, and every attempt shows what
 * was evaluated and what was not (HC-9, PR19).
 */
data class PracticeState(
    val item: PracticeItem?,
    val scenarioId: String,
    val scenarioName: String,
    val position: Int,
    val total: Int,
    val outcome: TakeOutcome?,
    val refusal: String?,
    val error: String?,
    val calibration: FfiCalibration?,
    val contentVersion: String,
    val canDo: Map<String, String>,
)

/** The scenarios in the order the picker shows them. */
val SCENARIOS: List<Pair<String, String>> =
    listOf(
        "sc0001" to "点饮料",
        "sc0002" to "自我介绍",
        "sc0003" to "问路",
        "sc0004" to "买东西",
        "sc0005" to "道谢道歉",
        "sc0006" to "说再见",
    )

/** Compose the verdict lines without a numeric score. */
fun verdictLines(state: PracticeState): List<String> {
    val outcome = state.outcome
    return when {
        state.refusal != null -> listOf("这次不计掌握度", state.refusal)
        state.error != null -> listOf("这次没有录上", state.error)
        state.item == null -> listOf("这个场景没有可练习的条目")
        outcome == null -> listOf("跟读上面的字，按「录一条」")
        else ->
            listOf(
                outcome.label,
                "本次评估：" + if (outcome.evaluated) "全部维度" else "部分维度",
                "时长：" + PackTuning.formatSeconds(outcome.seconds),
                "下一步：" + nextAction(outcome),
            )
    }
}

/** One concrete next action, never just "wrong". */
fun nextAction(outcome: TakeOutcome): String =
    when {
        outcome.clean -> "换一个词再测一次"
        outcome.code == "DurationWrong" -> "跟读长短对比，再读一遍"
        outcome.code == "ToneRegisterWrong" -> "用手势比一下高低，再读一遍"
        outcome.code == "ToneContourWrong" -> "跟着调型手势，再读一遍"
        outcome.code == "EnteringMissing" -> "把入声读得短促一些，再读一遍"
        else -> "保持放松，再读一遍"
    }

@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun PracticeScreen(
    state: PracticeState,
    onScenario: (String) -> Unit,
    onPrevious: () -> Unit,
    onNext: () -> Unit,
    onRecord: () -> Unit,
    isRecording: Boolean = false,
    onBackToCourse: (() -> Unit)? = null,
) {
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Polylect 内容 " + state.contentVersion) },
            )
        },
    ) { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (onBackToCourse != null) {
                OutlinedButton(
                    onClick = onBackToCourse,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("返回课程")
                }
            }
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        "${state.scenarioName} · 第 ${state.position}/${state.total} 条",
                        style = MaterialTheme.typography.labelLarge,
                    )
                    Text(
                        state.item?.hanzi ?: "—",
                        style = MaterialTheme.typography.displayMedium,
                    )
                    val roman = state.item?.roman.orEmpty()
                    if (roman.isNotEmpty()) {
                        Text(roman, style = MaterialTheme.typography.titleMedium)
                    }
                    val gloss = state.item?.gloss.orEmpty()
                    if (gloss.isNotBlank()) {
                        Text(gloss, style = MaterialTheme.typography.bodyMedium)
                    }
                    val target = state.item
                    if (target != null) {
                        Text(
                            "声调：" + target.tone,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    for (line in verdictLines(state)) {
                        Text(line, style = MaterialTheme.typography.bodyLarge)
                    }
                }
            }
            if (isRecording) {
                Text(
                    "正在录音：正常出声（不要耳语），说上面的字，说完稍候（正在分析）…",
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
            Button(
                onClick = onRecord,
                enabled = !isRecording,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(if (isRecording) "录音中…" else "录一条")
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedButton(
                    onClick = onPrevious,
                    modifier = Modifier.weight(1f),
                ) {
                    Text("上一条")
                }
                OutlinedButton(
                    onClick = onNext,
                    modifier = Modifier.weight(1f),
                ) {
                    Text("下一条")
                }
            }
            Spacer(modifier = Modifier.height(8.dp))
            Text("场景", style = MaterialTheme.typography.labelLarge)
            LazyColumn(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                items(SCENARIOS) { (id, name) ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Button(onClick = { onScenario(id) }) {
                            Text(if (id == state.scenarioId) "● $name" else name)
                        }
                        Text(
                            if (id == state.scenarioId) "当前" else state.canDo[id] ?: "可开始",
                        )
                    }
                }
            }
        }
    }
}
