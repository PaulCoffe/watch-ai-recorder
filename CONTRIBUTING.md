# Contributing to Watch AI Recorder

Thank you for your interest in contributing! Whether you want to test on another Wear OS watch, add a translation, improve audio mixing, or build a hardware adapter for external pins, pull requests and issue reports are warmly welcome.

## Project Structure

- `wear/` — Wear OS companion app (Kotlin, Jetpack Compose for Wear, `ForegroundService`, `MessageClient`, `ChannelClient`)
- `mobile/` — Android companion app (Kotlin, Jetpack Compose, Material 3, Room, WorkManager, sensor pocket detection)
- `backend/` — Self-hosted Python 3.12 + FastAPI + Docker service (GCC-PHAT sync, `faster-whisper`, `WeSpeaker` / `pyannote` diarization, LLM analysis, Web Admin UI)
- `docs/CONTRACTS.md` — Shared protocol, Wearable DataLayer paths, REST API schemas, and `AudioSourceAdapter` contract

## Privacy & Open-Source Rules

- **Never commit personal secrets or hardcoded endpoints:** no server IPs, Bearer tokens, API keys, or local vault paths.
- Keep all configurable values in `backend/.env` (`.env.example`), `runtime_settings.json` (gitignored), or Android app Settings.

## Running Tests Locally

### Backend (`Python 3.12`)

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest ruff
ruff check .
pytest -v
```

### Android & Wear OS (`:wear` and `:mobile`)

You do **not** need Android Studio locally: every Pull Request automatically runs `:wear:testDebugUnitTest`, `:mobile:testDebugUnitTest`, and builds signed APKs in `.github/workflows/android-ci.yml`.
If you have JDK 17 + Android SDK installed locally:

```bash
./gradlew :wear:testDebugUnitTest :mobile:testDebugUnitTest
```

## Ways to Contribute

1. **Device Compatibility Reports:** Test the latest [GitHub Release](https://github.com/PaulCoffe/watch-ai-recorder/releases) APKs on your Wear OS watch (Pixel Watch, Galaxy Watch 5/6/7, OnePlus Watch, Xiaomi Watch) and open a **Device Compatibility** issue with your results.
2. **Localizations:** Add Android string resources (`values-de`, `values-es`, `values-fr`, etc.) or Web UI translations.
3. **Hardware Pin Adapters (Stage 4):** Implement new `AudioSourceAdapter` integrations (e.g., Plaud NotePin, Anker Soundcore Work) following `docs/CONTRACTS.md`.
4. **Audio & Diarization Quality:** Improve noise/rumble rejection, VAD thresholds, or speaker clustering.
