package dev.watchairecorder.wear.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import androidx.wear.compose.material.ToggleChip
import androidx.wear.compose.material.ToggleChipDefaults
import dev.watchairecorder.wear.SettingsActivity
import dev.watchairecorder.wear.WatchApp
import dev.watchairecorder.wear.data.WatchSettings
import dev.watchairecorder.wear.service.WatchRecorderService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun SettingsScreen(
    app: WatchApp,
    initialOnboardingHighlight: Boolean,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val listState = rememberScalingLazyListState()

    val uiState by app.stateManager.state.collectAsStateWithLifecycle()
    val savedSettings by app.settingsRepository.settingsFlow.collectAsStateWithLifecycle(
        initialValue = WatchSettings(),
    )

    var serverUrl by remember { mutableStateOf("") }
    var apiToken by remember { mutableStateOf("") }
    var fallbackEnabled by remember { mutableStateOf(false) }
    var statusBanner by remember { mutableStateOf<String?>(null) }

    var hasMicPermission by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                PackageManager.PERMISSION_GRANTED,
        )
    }
    var hasNotifPermission by remember {
        mutableStateOf(
            Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
                ContextCompat.checkSelfPermission(
                    context,
                    Manifest.permission.POST_NOTIFICATIONS,
                ) == PackageManager.PERMISSION_GRANTED,
        )
    }

    LaunchedEffect(savedSettings) {
        serverUrl = savedSettings.serverUrl
        apiToken = savedSettings.apiToken
        fallbackEnabled = savedSettings.standaloneFallbackEnabled
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions(),
    ) { result ->
        hasMicPermission = result[Manifest.permission.RECORD_AUDIO] ?: hasMicPermission
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            hasNotifPermission = result[Manifest.permission.POST_NOTIFICATIONS] ?: hasNotifPermission
        }
    }

    Scaffold(
        timeText = { TimeText() },
        positionIndicator = { PositionIndicator(scalingLazyListState = listState) },
    ) {
        ScalingLazyColumn(
            modifier = Modifier.fillMaxSize(),
            state = listState,
            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 28.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (!hasMicPermission || !hasNotifPermission || initialOnboardingHighlight) {
                item(key = "permissions") {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        onClick = { permissionLauncher.launch(SettingsActivity.requiredPermissions()) },
                        colors = if (hasMicPermission) {
                            ChipDefaults.secondaryChipColors()
                        } else {
                            ChipDefaults.primaryChipColors()
                        },
                        label = {
                            Text(if (hasMicPermission) "Разрешения выданы" else "Разрешить микрофон")
                        },
                        secondaryLabel = {
                            Text(
                                if (hasMicPermission && hasNotifPermission) {
                                    "Кнопка запуска готова"
                                } else {
                                    "Нужно для записи с кнопки"
                                },
                            )
                        },
                    )
                }
            }

            item(key = "record_toggle") {
                Chip(
                    modifier = Modifier.fillMaxWidth(),
                    enabled = hasMicPermission,
                    onClick = {
                        if (uiState.isRecording) {
                            context.startService(WatchRecorderService.stopIntent(context))
                        } else {
                            ContextCompat.startForegroundService(
                                context,
                                WatchRecorderService.startIntent(context),
                            )
                        }
                    },
                    colors = if (uiState.isRecording) {
                        ChipDefaults.chipColors(backgroundColor = Color(0xFFB91C1C))
                    } else {
                        ChipDefaults.primaryChipColors()
                    },
                    label = { Text(if (uiState.isRecording) "Остановить" else "Начать запись") },
                    secondaryLabel = {
                        Text(if (uiState.isRecording) "Идёт запись..." else "Нажмите или дважды кнопку")
                    },
                )
            }

            item(key = "pending_sync") {
                Chip(
                    modifier = Modifier.fillMaxWidth(),
                    onClick = {
                        scope.launch {
                            val ok = withContext(Dispatchers.IO) {
                                app.transferCoordinator.syncPendingWithFallback()
                            }
                            statusBanner = if (ok) "Очередь отправлена" else "Ожидает телефон или Wi-Fi"
                        }
                    },
                    colors = ChipDefaults.secondaryChipColors(),
                    label = { Text("В очереди: ${uiState.pendingCount}") },
                    secondaryLabel = { Text(statusBanner ?: "Отправить очередь") },
                )
            }

            uiState.lastAck?.let { ack ->
                item(key = "last_ack") {
                    val ackForRu = when (ack.ackFor) {
                        "start" -> "старт"
                        "stop" -> "стоп"
                        "transfer" -> "передача"
                        else -> ack.ackFor
                    }
                    val statusRu = when (ack.status) {
                        "ok" -> "ОК"
                        "skipped_in_pocket" -> "в кармане"
                        "skipped_watch_only_mode" -> "только часы"
                        "error" -> "ошибка"
                        else -> ack.status
                    }
                    Text(
                        text = "Телефон: $ackForRu · $statusRu",
                        style = MaterialTheme.typography.caption2,
                        color = Color(0xFF93C5FD),
                        modifier = Modifier.padding(horizontal = 6.dp),
                    )
                }
            }

            uiState.lastError?.let { errorText ->
                item(key = "last_error") {
                    Text(
                        text = "Ошибка: $errorText",
                        style = MaterialTheme.typography.caption2,
                        color = Color(0xFFFCA5A5),
                        modifier = Modifier.padding(horizontal = 6.dp),
                    )
                }
            }

            item(key = "wifi_fallback_toggle") {
                ToggleChip(
                    modifier = Modifier.fillMaxWidth(),
                    checked = fallbackEnabled,
                    onCheckedChange = { enabled ->
                        fallbackEnabled = enabled
                        scope.launch {
                            app.settingsRepository.updateSettings(
                                serverUrl = serverUrl,
                                apiToken = apiToken,
                                standaloneFallbackEnabled = enabled,
                            )
                        }
                    },
                    label = { Text("Резерв по Wi-Fi") },
                    secondaryLabel = { Text("Загрузка без телефона") },
                    toggleControl = {
                        Icon(
                            imageVector = ToggleChipDefaults.switchIcon(checked = fallbackEnabled),
                            contentDescription = null,
                        )
                    },
                )
            }

            if (fallbackEnabled) {
                item(key = "server_url") {
                    WearTextInputCard(
                        title = "URL сервера",
                        value = serverUrl,
                        placeholder = "https://recorder.example.com",
                        keyboardType = KeyboardType.Uri,
                        isSecret = false,
                        onValueChange = { serverUrl = it },
                    )
                }

                item(key = "api_token") {
                    WearTextInputCard(
                        title = "Токен (Bearer)",
                        value = apiToken,
                        placeholder = "Необязательно",
                        keyboardType = KeyboardType.Password,
                        isSecret = true,
                        onValueChange = { apiToken = it },
                    )
                }

                item(key = "save_settings") {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        onClick = {
                            scope.launch {
                                app.settingsRepository.updateSettings(
                                    serverUrl = serverUrl,
                                    apiToken = apiToken,
                                    standaloneFallbackEnabled = true,
                                )
                                statusBanner = "Настройки сохранены"
                            }
                        },
                        colors = ChipDefaults.primaryChipColors(),
                        label = { Text("Сохранить") },
                    )
                }
            }
        }
    }
}

@Composable
private fun WearTextInputCard(
    title: String,
    value: String,
    placeholder: String,
    keyboardType: KeyboardType,
    isSecret: Boolean,
    onValueChange: (String) -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .background(color = Color(0xFF1F2937), shape = RoundedCornerShape(14.dp))
            .padding(horizontal = 10.dp, vertical = 8.dp),
    ) {
        Text(
            text = title,
            fontSize = 11.sp,
            color = Color(0xFF9CA3AF),
        )
        Box(modifier = Modifier.padding(top = 4.dp)) {
            if (value.isEmpty()) {
                Text(
                    text = placeholder,
                    fontSize = 12.sp,
                    color = Color(0xFF6B7280),
                )
            }
            BasicTextField(
                value = value,
                onValueChange = onValueChange,
                singleLine = true,
                textStyle = TextStyle(color = Color.White, fontSize = 12.sp),
                cursorBrush = SolidColor(Color.White),
                keyboardOptions = KeyboardOptions(keyboardType = keyboardType),
                visualTransformation = if (isSecret) {
                    PasswordVisualTransformation()
                } else {
                    VisualTransformation.None
                },
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}
