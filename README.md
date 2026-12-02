# Watch AI Recorder

[![Android CI](https://github.com/PaulCoffe/watch-ai-recorder/actions/workflows/android-ci.yml/badge.svg)](https://github.com/PaulCoffe/watch-ai-recorder/actions/workflows/android-ci.yml)
[![Backend CI](https://github.com/PaulCoffe/watch-ai-recorder/actions/workflows/backend-ci.yml/badge.svg)](https://github.com/PaulCoffe/watch-ai-recorder/actions/workflows/backend-ci.yml)
[![Release](https://img.shields.io/github/v/release/PaulCoffe/watch-ai-recorder)](https://github.com/PaulCoffe/watch-ai-recorder/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](#english) | [Русский](#русский)

<a id="english"></a>

**A free, open-source alternative to Plaud NotePin and Limitless Pendant — using the Wear OS watch and Android phone you already own.** Zero monthly subscription, zero vendor cloud lock-in, with dual-mic **GCC-PHAT** acoustic sync, **WeSpeaker** neural speaker diarization, and local **Whisper** transcription.

Press the physical watch button twice to instantly start or stop recording (with haptic feedback only, no lingering UI). Your watch captures close-range voice while your phone automatically evaluates its sensors (table face-down vs. inside a pocket) to record a second high-clarity track in duet mode. Audio is acoustically aligned, SNR-gated, transcribed, summarized into notes and action items, and synced to your chosen destination.

> **Open-Source & Privacy First:** Zero hardcoded servers, IPs, tokens, API keys, or personal paths. Every endpoint, credential, prompt, and export directory is configured in the mobile app Settings or in `backend/.env`.

> [!IMPORTANT]
> **Record openly and with consent.** Watch AI Recorder was built to make meetings better: accurate notes, clear summaries, and action items that everyone can trust. It is not a tool for covert surveillance.
>
> Covert recording is not legal everywhere, and the rules differ between countries, states, and even types of conversation. If you choose to record without telling others, you take full legal and ethical responsibility for doing so. Please always tell the people around you that a recording is in progress and get their agreement before you begin. A short "I'm recording this meeting to share notes afterwards" is all it takes.

## Demo & Preview

![Watch AI Recorder Dual-Mic Workflow](docs/assets/demo-workflow.gif)

<details>
<summary>Screenshots: Android Companion App &amp; Self-Hosted Web Admin</summary>

![Android Companion App Preview](docs/assets/mobile-app-preview.png)

![Self-Hosted Web Admin Preview](docs/assets/web-admin-preview.png)

</details>

## Why Watch AI Recorder?

| Feature | Watch AI Recorder | Plaud NotePin / Limitless | Stock Watch Voice Recorder |
| :--- | :---: | :---: | :---: |
| **Extra Hardware Cost** | **\$0** (uses your Wear OS watch) | \$159–\$199+ | \$0 |
| **Monthly Subscription** | **\$0** (Self-Hosted or BYOK) | \$10–\$30/mo | \$0 |
| **Dual-Mic Acoustic Sync (GCC-PHAT)** | Yes (Watch + Phone on desk) | No | No |
| **Smart Pocket Detection** | Yes (Proximity + Lux + Accel Z) | N/A | No |
| **Local / Self-Hosted Privacy** | **100% yours** (`Docker` + `SQLite`) | Vendor Cloud | Local file only |
| **Multi-Speaker Diarization & AI Summary** | Yes (`WeSpeaker` / `pyannote` + LLM) | Cloud only | No |

---

## Architecture

The repository is organized into three decoupled components plus shared protocol documentation:

```mermaid
flowchart LR
    W["wear/ (Wear OS)<br/>Double-press toggle<br/>1x/2x haptic + .m4a"] <-->|"Wearable DataLayer<br/>MessageClient + ChannelClient"| M["mobile/ (Android)<br/>Pocket/Table sensors<br/>Room + Material 3 UI"]
    W -.->|"Direct Wi-Fi fallback"| B
    M -->|"HTTPS<br/>Self-Hosted / BYOK / Webhook"| B["backend/ (FastAPI + Docker)<br/>GCC-PHAT Sync + Smart Mix<br/>Whisper + WeSpeaker + LLM"]
```

### 1. `wear/` (Wear OS App, Kotlin + Wear Compose)
- **Headless Toggle Launch:** Bind the app to double-press of the physical Home button in Wear OS settings. Launching checks service state, starts or stops the `microphone` `ForegroundService`, triggers haptics (**1 short pulse** on start, **2 distinct pulses** on stop), and immediately calls `finish()`.
- **Dual-Sync & Offline Queue:** Records 16 kHz mono AAC (`.m4a`) locally while sending `START`/`STOP` commands over Wearable `MessageClient`. Transfers completed audio via `ChannelClient` on completion (or retries when back in Bluetooth range), with an optional standalone Wi-Fi upload fallback to your self-hosted backend.

### 2. `mobile/` (Android Companion App, Kotlin + Jetpack Compose)
- **Reliable Background Capture (Android 15+):** Receives watch commands via `WearableListenerService` and triggers a transparent `MicTriggerActivity` (using `SYSTEM_ALERT_WINDOW`) to start the microphone `ForegroundService` reliably even with the screen off.
- **Smart Pocket vs. Face-Down Table Filter:** Checks proximity, ambient light (lux), and accelerometer (`accel_z`) on recording start. A phone resting flat face-down on a desk (`accel_z ~ -9.8 m/s^2`) records cleanly because edge microphones stay unobstructed; `in_pocket = true` triggers only when dark, covered, and tilted/moving.
- **AI Recorder UI:** Chronological feed grouped by day, built-in track switcher player (Final Mix / Watch / Phone), multi-speaker diarized transcript with clickable seekable timestamps, overlap/interruption badges, inline speaker renaming, AI summary, key decisions, interactive action-item checkboxes, full-text search, recording mode selector (**Auto** / **Watch Only** / **Always Duet**), and a full Settings screen.

### 3. `backend/` (Self-Hosted Microservice, Python 3.12 + FastAPI + Docker)
- **Acoustic Sync & Smart Merge:** Uses `ffmpeg` + `numpy`/`scipy` cross-correlation on the opening seconds of `watch_audio` and `phone_audio` to compensate for Bluetooth latency, evaluates speech-band SNR to discard muffled pocket/fabric tracks (keeping them archived as backup), and loudnorm-merges clean duet tracks.
- **Multi-Speaker Diarization & AI Pipeline:** Supports **GigaAM v3 E2E-RNN-T** (`gigaam`, ONNX `int8` + Silero VAD — recommended for **Russian speech**, ~6x lighter in RAM than Whisper) and **`faster-whisper`** (`word_timestamps=True` — for **English and other languages**), selectable in `.env` or Web Admin Settings. Aligned with `WeSpeaker ResNet34-LM` (ONNX) or `pyannote/speaker-diarization-3.1` for multi-speaker diarization, followed by an LLM step (OpenAI, DeepSeek, Gemini, or any OpenAI-compatible API) to filter ambient noise and generate titles, summaries, key decisions, tags, and `- [ ]` action items.
- **Web Admin & Optional Obsidian Export:** Built-in web UI for browsing sessions, playing audio tracks, reading transcripts, and triggering reprocessing, plus an optional Markdown exporter writing frontmatter-formatted notes into any mounted vault directory.
- **Extensible Hardware Adapters (`AudioSourceAdapter`):** Clean backend ingestion interface ready for Stage 4 external wearable pins (such as Plaud NotePin S and Anker Soundcore Work).

---

## Connection Modes

Configure how the Android app processes recordings directly in **Settings -> Connection Mode**:

| Mode | Requires Self-Hosted Server? | Best For | How It Works |
| :--- | :---: | :--- | :--- |
| **1. Self-Hosted Server** | Yes (`backend/`) | Full duet acoustic merging, local Whisper, Web Admin, Obsidian export | Uploads `watch_audio`, optional `phone_audio`, and sensor telemetry to your FastAPI URL with a Bearer token. |
| **2. BYOK (Own API Key)** | No | Zero-server setup using your own OpenAI, Groq, or Gemini API key | Transcribes and summarizes directly from the phone with your custom prompt and stores results locally in Room DB. |
| **3. Universal Webhook** | No | Automation pipelines (n8n, Make, custom scripts) | Sends multipart audio + JSON metadata (and optional transcript) to any HTTPS webhook URL with custom headers. |

---

## Building APKs via GitHub Actions

You do **not** need Android Studio or a local Android SDK to build installable APKs.

1. Every push to `main` and every Pull Request triggers `.github/workflows/android-ci.yml` on `ubuntu-latest` (Gradle `8.10.2`, JDK 17).
2. Both `:wear:assembleDebug` and `:mobile:assembleDebug` are compiled in the **same CI job using a single shared signing key**, which is required by Google Play Services Wearable DataLayer for watch-to-phone communication.
3. Download `watch-ai-recorder-wear-debug.apk` and `watch-ai-recorder-mobile-debug.apk` from the GitHub Actions run **Artifacts** (or from **Releases** when a `v*` git tag is pushed).
4. Backend linting and unit tests run automatically in `.github/workflows/backend-ci.yml`.

---

## Quick Start

### 1. Run the Self-Hosted Backend (Optional, for Mode 1)

```bash
cd backend
cp .env.example .env
# Edit .env with your API_TOKEN, Whisper model, LLM provider/key, and optional OBSIDIAN_EXPORT_DIR
docker compose up -d --build
curl http://localhost:8000/api/v1/health
```

Expose the backend over HTTPS via your preferred reverse proxy or VPN tunnel (Tailscale, WireGuard, Caddy, or Nginx).

### 2. Install APKs on Phone & Watch

```bash
# Install companion app on Android smartphone (USB or wireless ADB)
adb install -r watch-ai-recorder-mobile-debug.apk

# Connect to Wear OS watch via Wireless Debugging and install
adb connect <WATCH_IP>:<PORT>
adb -s <WATCH_IP>:<PORT> install -r watch-ai-recorder-wear-debug.apk
```

### 3. Device Setup

- **Wear OS Watch:** Go to *Settings -> Advanced features -> Customize buttons -> Home key -> Double press* and select **Watch AI Recorder**. Grant Microphone permission on first launch.
- **Android Smartphone:** Open **Watch AI Recorder**, grant Microphone, Notifications, and *Display over other apps* (`SYSTEM_ALERT_WINDOW`), exclude the app from battery optimization, and configure your Connection Mode in **Settings**.

---

## Specifications & Contributing

All module boundaries, Wearable DataLayer paths, JSON payloads, REST API schemas, sensor thresholds, and `AudioSourceAdapter` contracts are defined in [docs/CONTRACTS.md](docs/CONTRACTS.md).

Contributions, device compatibility reports, and localizations are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) and our [good first issues](https://github.com/PaulCoffe/watch-ai-recorder/labels/good%20first%20issue) to get started.

## License

Released under the [MIT License](LICENSE).


---

<a id="русский"></a>

## Русский

**Бесплатная Open-Source альтернатива Plaud NotePin и Limitless Pendant на базе ваших часов Wear OS и Android-смартфона.** Без ежемесячных подписок и привязки к облаку вендора — с дуэт-синхронизацией **GCC-PHAT**, нейросетевой диаризацией спикеров **WeSpeaker** и локальным распознаванием **Whisper**.

Двойное нажатие физической кнопки на часах мгновенно запускает или останавливает запись в фоне (только виброотклик, без удержания экрана). Часы пишут ближний голос, а смартфон по датчикам проверяет своё положение (лежит на столе экраном вниз или находится в кармане) и при необходимости пишет вторую чистую дорожку. На сервере дорожки выравниваются по фазе речи, фильтруются по качеству (SNR), разделяются по спикерам, превращаются в структурированное саммари с задачами и сохраняются в выбранное хранилище.

> **Open-Source и приватность:** в коде нет ни одного захардкоженного сервера, IP-адреса, токена, API-ключа или личного пути. Все адреса, ключи, промпты и папки экспорта настраиваются в интерфейсе мобильного приложения или в `backend/.env`.

> [!IMPORTANT]
> **Записывайте открыто и с согласия участников.** Watch AI Recorder создан, чтобы собрания проходили лучше: точные заметки, понятные саммари и задачи, в которых все уверены. Это не инструмент для тайной слежки.
>
> Скрытая запись разрешена не везде: законы различаются в зависимости от страны, региона и даже типа разговора. Если вы решите вести запись, не предупредив окружающих, вся юридическая и этическая ответственность лежит на вас. Пожалуйста, всегда сообщайте людям рядом, что идёт запись, и получайте их согласие до её начала. Достаточно одной фразы: «Я записываю встречу, чтобы потом поделиться итогами».

### Демо и скриншоты

![Демо работы Watch AI Recorder](docs/assets/demo-workflow.gif)

<details>
<summary>Скриншоты: мобильное приложение и веб-админка</summary>

![Интерфейс мобильного приложения](docs/assets/mobile-app-preview.png)

![Веб-админка сервера](docs/assets/web-admin-preview.png)

</details>

### Почему Watch AI Recorder?

| Возможность | Watch AI Recorder | Plaud NotePin / Limitless | Штатный диктофон на часах |
| :--- | :---: | :---: | :---: |
| **Доплата за железо** | **\$0** (ваши часы Wear OS) | \$159–\$199+ | \$0 |
| **Подписка в месяц** | **\$0** (Self-Hosted или BYOK) | \$10–\$30/мес | \$0 |
| **Дуэт-синхронизация (GCC-PHAT)** | Да (часы + телефон на столе) | Нет | Нет |
| **Умный фильтр кармана** | Да (приближение + свет + Accel Z) | — | Нет |
| **Локальная приватность** | **100% ваша** (`Docker` + `SQLite`) | Облако вендора | Только локальный файл |
| **Диаризация спикеров и AI-саммари** | Да (`WeSpeaker` / `pyannote` + LLM) | Только облако | Нет |

### Архитектура проекта

```mermaid
flowchart LR
    W["wear/ (Wear OS)<br/>Двойное нажатие<br/>1x/2x вибро + .m4a"] <-->|"Wearable DataLayer<br/>MessageClient + ChannelClient"| M["mobile/ (Android)<br/>Датчики стола/кармана<br/>Room + Material 3 UI"]
    W -.->|"Фолбэк по Wi-Fi"| B
    M -->|"HTTPS<br/>Self-Hosted / BYOK / Webhook"| B["backend/ (FastAPI + Docker)<br/>GCC-PHAT + Smart Mix<br/>Whisper + WeSpeaker + LLM"]
```

- **`wear/` (Приложение для часов, Kotlin + Wear Compose):**
  - **Мгновенный переключатель без UI:** привязывается к двойному нажатию верхней физической кнопки часов. При запуске проверяет статус `ForegroundService` (`microphone`), включает или выключает запись `.m4a` (AAC) и сразу закрывается (`finish()`).
  - **Тактильный отклик:** 1 короткий вибросигнал при старте записи, 2 отчётливых вибросигнала при остановке.
  - **Синхронизация и автономный фолбэк:** отправляет команды `START`/`STOP` на телефон через `Wearable.getMessageClient`, передаёт аудиофайл через `ChannelClient` с подтверждением доставки (ACK) и умеет отправлять запись напрямую на ваш сервер по Wi-Fi, если телефона не было рядом.
- **`mobile/` (Приложение-компаньон для Android, Kotlin + Jetpack Compose):**
  - **Надёжный старт из фона (Android 15/16):** перехватывает команду часов через `WearableListenerService` и использует прозрачную `MicTriggerActivity` (`SYSTEM_ALERT_WINDOW`) для гарантированного запуска микрофона при выключенном экране.
  - **Умный фильтр «стол экраном вниз vs карман»:** анализирует датчики приближения, освещённости (lux) и акселерометр (`accel_z`). Если смартфон лежит горизонтально на столе (`accel_z ≈ -9.8 м/с²`), он продолжает запись даже экраном вниз; флаг `in_pocket = true` выставляется только при совпадении темноты, перекрытого датчика приближения и наклона/движения.
  - **Интерфейс AI-диктофона:** лента записей по дням, плеер с переключением дорожек (*Итоговый микс / Часы / Телефон*), диалог по спикерам с кликабельными таймкодами, пометкой перебиваний (`Overlap`) и переименованием участников, закрепление аудио (`Keep Audio`), саммари, ключевые решения, чекбоксы задач, поиск и выбор режима работы (*Авто / Только часы / Всегда дуэт*).
- **`backend/` (Self-Hosted микросервис, Python 3.12 + FastAPI + Docker):**
  - **Акустическая синхронизация GCC-PHAT и сведение без эха:** выравнивает дорожки часов и телефона по фазовой кросс-корреляции (`150–4000 Гц`) с точностью до миллисекунд, подавляет глухие удары по корпусу часов (`< 220 Гц`), отсекает шуршащий карман по SNR и переключает микс на один доминирующий микрофон без двоения.
  - **Расшифровка, диаризация и AI-пайплайн:** два локальных движка на выбор (переключаются в `.env` и в настройках веб-админки): **GigaAM v3 E2E-RNN-T** (`gigaam`, ONNX `int8` + Silero VAD — рекомендуется для **русской речи**, в ~6 раз легче по RAM) и **`faster-whisper`** (для **английского и других языков**). Дорожка `asr.wav` (когерентная сумма микрофонов) передаётся в нейросетевую диаризацию `WeSpeaker ResNet34-LM` (`ONNX`, либо `pyannote/speaker-diarization-3.1`) и LLM (OpenAI, DeepSeek, Gemini или любой OpenAI-совместимый API) для генерации заголовка, саммари и задач (`- [ ]`).
  - **Защищённая веб-админка и хранение:** встроенный веб-интерфейс с удалением/закреплением записей, автоудалением старых `.m4a` (`AUDIO_RETENTION_HOURS=24`), защищённым разделом **Настройки** (`runtime_settings.json` с правами `0600` и маскированием ключей) и опциональным экспортом в Markdown/Obsidian.
  - **Адаптеры для внешних устройств (`AudioSourceAdapter`):** модульная архитектура, готовая к подключению пинов вроде Plaud NotePin S и Anker Soundcore Work.

### Режимы подключения в мобильном приложении

Выбираются в разделе **Settings -> Connection Mode**:

1. **Self-Hosted Server (Свой сервер):** подключение к вашему `backend/` по HTTPS (URL + Bearer-токен). Даёт полное сведение дуэт-дорожек, локальный Whisper + WeSpeaker, веб-админку и экспорт.
2. **BYOK (Свой API-ключ без сервера):** достаточно указать ключ OpenAI, Groq или Gemini и свой промпт — расшифровка и саммаризация работают прямо с телефона с сохранением в локальную БД (Room).
3. **Universal Webhook:** отправка аудио и JSON-метаданных на любой внешний URL (n8n, Make, собственный скрипт).

### Сборка и установка готовых APK

Локальный Android SDK и Android Studio не требуются:

1. Готовые подписанные релизные и debug APK (`watch-ai-recorder-wear-release.apk`, `watch-ai-recorder-mobile-release.apk`) доступны во вкладке **[Releases](https://github.com/PaulCoffe/watch-ai-recorder/releases)**.
2. При каждом `push` в `main` запускается `.github/workflows/android-ci.yml` на `ubuntu-latest` — модули `:wear` и `:mobile` собираются в одном job с **единым ключом подписи** (обязательное требование Wearable DataLayer).

### Быстрый старт

1. **Сервер (опционально, для режима Self-Hosted):**
   ```bash
   cd backend
   cp .env.example .env
   # Заполните API_TOKEN, настройки Whisper/LLM и при необходимости OBSIDIAN_EXPORT_DIR
   docker compose up -d --build
   ```
2. **Установка APK на телефон и часы:**
   ```bash
   adb install -r watch-ai-recorder-mobile-release.apk
   adb connect <WATCH_IP>:<PORT>
   adb -s <WATCH_IP>:<PORT> install -r watch-ai-recorder-wear-release.apk
   ```
3. **Настройка устройств:**
   - **Часы:** *Настройки -> Дополнительные функции -> Настройка кнопок -> Верхняя кнопка -> Двойное нажатие* -> выберите **Watch AI Recorder** и выдайте доступ к микрофону.
   - **Смартфон:** выдайте разрешения на микрофон, уведомления, *Поверх других окон* (`SYSTEM_ALERT_WINDOW`), отключите оптимизацию батареи и выберите режим подключения в настройках приложения.

### Участие в развитии (Contributing)

Будем рады Pull Request'ам, тестам на других моделях часов и локализациям! Подробности в [CONTRIBUTING.md](CONTRIBUTING.md) и в разделе [good first issues](https://github.com/PaulCoffe/watch-ai-recorder/labels/good%20first%20issue).
