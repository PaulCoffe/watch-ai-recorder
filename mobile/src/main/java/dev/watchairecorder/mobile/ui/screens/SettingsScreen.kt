package dev.watchairecorder.mobile.ui.screens

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.Button
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.watchairecorder.mobile.data.settings.ByokProvider
import dev.watchairecorder.mobile.data.settings.ConnectionMode
import dev.watchairecorder.mobile.data.settings.RecordingMode
import dev.watchairecorder.mobile.ui.MainViewModel

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun SettingsScreen(
    viewModel: MainViewModel,
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    val healthCheckStatus by viewModel.healthCheckStatus.collectAsStateWithLifecycle()
    val watchNodeStatus by viewModel.watchNodeStatus.collectAsStateWithLifecycle()

    var showToken by remember { mutableStateOf(false) }
    var showByokKey by remember { mutableStateOf(false) }
    var permissionRefreshTick by remember { mutableIntStateOf(0) }
    val lifecycleOwner = LocalLifecycleOwner.current

    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                permissionRefreshTick++
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions(),
    ) {
        permissionRefreshTick++
    }

    LaunchedEffect(Unit) {
        viewModel.checkWatchConnection()
    }

    val hasMicPermission = remember(permissionRefreshTick) {
        ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.RECORD_AUDIO,
        ) == PackageManager.PERMISSION_GRANTED
    }
    val hasNotificationPermission = remember(permissionRefreshTick) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
        } else {
            true
        }
    }
    val canDrawOverlays = remember(permissionRefreshTick) {
        Settings.canDrawOverlays(context)
    }
    val isIgnoringBattery = remember(permissionRefreshTick) {
        val pm = context.getSystemService(PowerManager::class.java)
        pm.isIgnoringBatteryOptimizations(context.packageName)
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                ),
                title = { Text("Настройки", fontWeight = FontWeight.SemiBold) },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Назад")
                    }
                },
            )
        },
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            // Recording Mode Card
            OutlinedCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.outlinedCardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainer,
                ),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = "Режим записи",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "В режиме «Авто» 3 датчика записывают с телефона, если он лежит экраном вниз на столе, и отключают микрофон телефона в кармане.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    RecordingMode.entries.forEach { mode ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    viewModel.updateSettings { it.copy(recordingMode = mode) }
                                }
                                .padding(vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(
                                selected = settings.recordingMode == mode,
                                onClick = {
                                    viewModel.updateSettings { it.copy(recordingMode = mode) }
                                },
                            )
                            Text(text = mode.label, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
            }

            // Connection Mode Card
            OutlinedCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.outlinedCardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainer,
                ),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(
                        text = "Подключение к серверу и ИИ",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                    )

                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        ConnectionMode.entries.forEach { mode ->
                            FilterChip(
                                selected = settings.connectionMode == mode,
                                onClick = {
                                    viewModel.updateSettings { it.copy(connectionMode = mode) }
                                },
                                label = { Text(mode.label) },
                            )
                        }
                    }

                    when (settings.connectionMode) {
                        ConnectionMode.SELF_HOSTED -> {
                            OutlinedTextField(
                                value = settings.serverUrl,
                                onValueChange = { url ->
                                    viewModel.updateSettings { it.copy(serverUrl = url) }
                                },
                                label = { Text("URL сервера") },
                                placeholder = { Text("https://recorder.example.com") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = settings.bearerToken,
                                onValueChange = { token ->
                                    viewModel.updateSettings { it.copy(bearerToken = token) }
                                },
                                label = { Text("Bearer-токен (необязательно для dev)") },
                                singleLine = true,
                                visualTransformation = if (showToken) {
                                    VisualTransformation.None
                                } else {
                                    PasswordVisualTransformation()
                                },
                                trailingIcon = {
                                    IconButton(onClick = { showToken = !showToken }) {
                                        Icon(
                                            imageVector = if (showToken) {
                                                Icons.Default.VisibilityOff
                                            } else {
                                                Icons.Default.Visibility
                                            },
                                            contentDescription = "Показать/скрыть токен",
                                        )
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Button(
                                onClick = { viewModel.testSelfHostedConnection() },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text("Проверить подключение")
                            }
                            if (!healthCheckStatus.isNullOrBlank()) {
                                val isOk = healthCheckStatus.orEmpty().startsWith("Подключено")
                                Surface(
                                    color = if (isOk) {
                                        MaterialTheme.colorScheme.primaryContainer
                                    } else {
                                        MaterialTheme.colorScheme.surfaceContainerHigh
                                    },
                                    shape = RoundedCornerShape(12.dp),
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Text(
                                        text = healthCheckStatus.orEmpty(),
                                        style = MaterialTheme.typography.bodySmall,
                                        color = if (isOk) {
                                            MaterialTheme.colorScheme.onPrimaryContainer
                                        } else {
                                            MaterialTheme.colorScheme.onSurface
                                        },
                                        modifier = Modifier.padding(12.dp),
                                    )
                                }
                            }
                        }

                        ConnectionMode.BYOK_OPENAI -> {
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalArrangement = Arrangement.spacedBy(4.dp),
                            ) {
                                ByokProvider.entries.forEach { provider ->
                                    FilterChip(
                                        selected = settings.byokProvider == provider,
                                        onClick = {
                                            viewModel.updateSettings {
                                                it.copy(
                                                    byokProvider = provider,
                                                    byokBaseUrl = provider.defaultBaseUrl,
                                                    byokSttModel = provider.defaultSttModel,
                                                    byokLlmModel = provider.defaultLlmModel,
                                                )
                                            }
                                        },
                                        label = { Text(provider.label) },
                                    )
                                }
                            }
                            OutlinedTextField(
                                value = settings.byokApiKey,
                                onValueChange = { key ->
                                    viewModel.updateSettings { it.copy(byokApiKey = key) }
                                },
                                label = { Text("API-ключ") },
                                singleLine = true,
                                visualTransformation = if (showByokKey) {
                                    VisualTransformation.None
                                } else {
                                    PasswordVisualTransformation()
                                },
                                trailingIcon = {
                                    IconButton(onClick = { showByokKey = !showByokKey }) {
                                        Icon(
                                            imageVector = if (showByokKey) {
                                                Icons.Default.VisibilityOff
                                            } else {
                                                Icons.Default.Visibility
                                            },
                                            contentDescription = "Показать/скрыть ключ",
                                        )
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = settings.byokBaseUrl,
                                onValueChange = { url ->
                                    viewModel.updateSettings { it.copy(byokBaseUrl = url) }
                                },
                                label = { Text("Base URL") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = settings.byokSttModel,
                                onValueChange = { model ->
                                    viewModel.updateSettings { it.copy(byokSttModel = model) }
                                },
                                label = { Text("Модель STT (распознавание)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = settings.byokLlmModel,
                                onValueChange = { model ->
                                    viewModel.updateSettings { it.copy(byokLlmModel = model) }
                                },
                                label = { Text("Модель LLM (саммари)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }

                        ConnectionMode.WEBHOOK -> {
                            OutlinedTextField(
                                value = settings.webhookUrl,
                                onValueChange = { url ->
                                    viewModel.updateSettings { it.copy(webhookUrl = url) }
                                },
                                label = { Text("URL вебхука (POST)") },
                                placeholder = { Text("https://hooks.example.com/ingest") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = settings.webhookHeaderName,
                                onValueChange = { name ->
                                    viewModel.updateSettings { it.copy(webhookHeaderName = name) }
                                },
                                label = { Text("Заголовок (необязательно)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = settings.webhookHeaderValue,
                                onValueChange = { value ->
                                    viewModel.updateSettings { it.copy(webhookHeaderValue = value) }
                                },
                                label = { Text("Значение заголовка") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween,
                            ) {
                                Text("Передавать расшифровку (если есть)", style = MaterialTheme.typography.bodyMedium)
                                Switch(
                                    checked = settings.webhookIncludeTranscript,
                                    onCheckedChange = { checked ->
                                        viewModel.updateSettings {
                                            it.copy(webhookIncludeTranscript = checked)
                                        }
                                    },
                                )
                            }
                        }
                    }

                    OutlinedTextField(
                        value = settings.customSummaryPrompt,
                        onValueChange = { prompt ->
                            viewModel.updateSettings { it.copy(customSummaryPrompt = prompt) }
                        },
                        label = { Text("Промпт для саммари и задач") },
                        minLines = 3,
                        maxLines = 6,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }

            // Permissions & System Readiness
            OutlinedCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.outlinedCardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainer,
                ),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Text(
                        text = "Разрешения и батарея",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                    )

                    PermissionRow(
                        title = "Микрофон (RECORD_AUDIO)",
                        granted = hasMicPermission,
                        actionLabel = "Разрешить",
                        onAction = {
                            permissionLauncher.launch(arrayOf(Manifest.permission.RECORD_AUDIO))
                        },
                    )

                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                        PermissionRow(
                            title = "Уведомления (POST_NOTIFICATIONS)",
                            granted = hasNotificationPermission,
                            actionLabel = "Разрешить",
                            onAction = {
                                permissionLauncher.launch(arrayOf(Manifest.permission.POST_NOTIFICATIONS))
                            },
                        )
                    }

                    PermissionRow(
                        title = "Поверх других окон (фоновый дуэт)",
                        granted = canDrawOverlays,
                        actionLabel = "Настроить",
                        onAction = {
                            val intent = Intent(
                                Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                Uri.parse("package:${context.packageName}"),
                            )
                            context.startActivity(intent)
                        },
                    )

                    PermissionRow(
                        title = "Работа в фоне без ограничений",
                        granted = isIgnoringBattery,
                        actionLabel = "Разрешить",
                        onAction = {
                            val intent = Intent(
                                Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                                Uri.parse("package:${context.packageName}"),
                            )
                            context.startActivity(intent)
                        },
                    )

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = watchNodeStatus,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier
                                .weight(1f)
                                .padding(end = 8.dp),
                        )
                        OutlinedButton(onClick = { viewModel.checkWatchConnection() }) {
                            Text("Проверить часы")
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun PermissionRow(
    title: String,
    granted: Boolean,
    actionLabel: String,
    onAction: () -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(text = title, style = MaterialTheme.typography.bodyMedium)
            Spacer(modifier = Modifier.height(2.dp))
            Surface(
                color = if (granted) {
                    MaterialTheme.colorScheme.primaryContainer
                } else {
                    MaterialTheme.colorScheme.errorContainer
                },
                shape = RoundedCornerShape(6.dp),
            ) {
                Text(
                    text = if (granted) "Выдано" else "Требуется",
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.Medium,
                    color = if (granted) {
                        MaterialTheme.colorScheme.onPrimaryContainer
                    } else {
                        MaterialTheme.colorScheme.onErrorContainer
                    },
                    modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
                )
            }
        }
        if (!granted) {
            OutlinedButton(onClick = onAction) {
                Text(actionLabel)
            }
        }
    }
}
