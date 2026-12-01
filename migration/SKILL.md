---
name: migration
description: Move a project's OpenAI speech code to ElevenLabs, in any language. Use when the user wants to migrate, switch, port or replace OpenAI text to speech (`audio.speech`, `/v1/audio/speech`, `tts-1`, `tts-1-hd`, `gpt-4o-mini-tts`) or OpenAI transcription (`audio.transcriptions`, `/v1/audio/transcriptions`, `whisper-1`, `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`, `gpt-4o-transcribe-diarize`), or asks what to do about OpenAI retiring those models in 2027. Finds every OpenAI speech call, converts the ones with a clear ElevenLabs match to the ElevenLabs SDK for the project's language (the HTTP API where there is none), leaves chat, embeddings and images on OpenAI, and reports what it left alone. Not for OpenAI chat, embeddings or image calls, for upgrading the openai package, or for changing voices or models in code that already uses ElevenLabs. Not for a voice app on OpenAI's Realtime API (use realtime), and not for adding ElevenLabs to a project that has no OpenAI speech code (use onboarding).
license: MIT
compatibility: Uses the ElevenLabs SDK in Python, JavaScript/TypeScript, Go, Java and Kotlin, C#, PHP, Ruby and Rust, and the ElevenLabs HTTP API in any other language. Requires internet access to install the SDK. The converted code reads ELEVENLABS_API_KEY; the last step offers to set one up.
---

# Migrate to ElevenLabs

This skill holds one guide for each provider a project can move from. A guide is a full procedure that moves the project's speech code from that provider to ElevenLabs: follow it from its first step to its last.

| The project uses | Guide |
| --- | --- |
| OpenAI text to speech or transcription | [openai/guide.md](openai/guide.md) |

Open the guide for the provider the project uses and do what it says. The pages a guide links sit in that guide's own folder, so read its links from there. If the project's speech code is on a provider that has no guide here, don't adapt another provider's guide: do the work with the other ElevenLabs skills, such as `text-to-speech` and `speech-to-text`.
