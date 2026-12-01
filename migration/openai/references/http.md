# HTTP

How the calls in [Text to speech](text-to-speech.md) and [Transcription](transcription.md) are made straight to the ElevenLabs API, for a project with no ElevenLabs SDK to use: its language has none, or the project declares an older version of the language than the SDK needs (Step 3 of the guide). Those two pages hold the rules: what each OpenAI setting becomes, voices, formats, and what stays on OpenAI. Read them first; this page only changes how the request is sent.

Send the request with the HTTP client the project already uses, or the language's standard one, so no new package is needed. Only where there is neither, add the usual HTTP client for the language. The `curl` commands below show each request exactly: write the same request in the project's language, and keep reading the response the way the app read OpenAI's.

## The key

Send the key in an `xi-api-key` header. It replaces OpenAI's `Authorization: Bearer` header, which ElevenLabs doesn't read. Get `ELEVENLABS_API_KEY` the way the app got `OPENAI_API_KEY`: from the environment, or from the framework's config where the app read its key there. Read it when the request is made, not when the program starts, so the code that stays on OpenAI still runs where no ElevenLabs key is set.

## Text to speech

| OpenAI | ElevenLabs |
| --- | --- |
| `POST https://api.openai.com/v1/audio/speech` | `POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}` for a file or all the bytes. Add `/stream` to the path where the app passes the audio on as it is generated. [Which method](text-to-speech.md#which-method) says which. |
| `Authorization: Bearer` | `xi-api-key` |
| `voice` in the body | The voice ID, in the path |
| `response_format` in the body | `output_format` in the query string, never in the body. Leave it out for MP3. |
| `model`, `input`, `speed` in the body | `model_id`, `text`, `voice_settings.speed` in the JSON body |
| The response body is the audio | The same |

A file, or all the bytes:

```bash
curl -sS --fail-with-body "https://api.elevenlabs.io/v1/text-to-speech/JBFqnCBsd6RMkjVDRZzb" \
  -H "xi-api-key: $ELEVENLABS_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text": "Hello there.", "model_id": "eleven_v4"}' \
  --output speech.mp3
```

Passed on as it is generated, with settings kept:

```bash
curl -sS --fail-with-body "https://api.elevenlabs.io/v1/text-to-speech/JBFqnCBsd6RMkjVDRZzb/stream?output_format=pcm_24000" \
  -H "xi-api-key: $ELEVENLABS_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text": "Hello there.", "model_id": "eleven_multilingual_v2", "voice_settings": {"speed": 1.1}}' \
  --output speech.pcm
```

Check the status before using the body. Only a 200 carries audio; any other status carries JSON (see [Errors, retries and timeouts](#errors-retries-and-timeouts)), and writing that to a file leaves a broken audio file.

## Transcription

| OpenAI | ElevenLabs |
| --- | --- |
| `POST https://api.openai.com/v1/audio/transcriptions` | `POST https://api.elevenlabs.io/v1/speech-to-text` |
| `Authorization: Bearer` | `xi-api-key` |
| A multipart form with `file` and `model` | A multipart form with `file` and `model_id` |
| The other form fields | The fields in [Settings](transcription.md#settings), under their Python names: `tag_audio_events`, `language_code`, `temperature`, `diarize`, `additional_formats` |

Every form field is text: `false` and `true` for the switches, and `additional_formats` is a JSON string.

```bash
curl -sS --fail-with-body "https://api.elevenlabs.io/v1/speech-to-text" \
  -H "xi-api-key: $ELEVENLABS_API_KEY" \
  -F "file=@audio.mp3" \
  -F "model_id=scribe_v3" \
  -F "tag_audio_events=false"
```

With speaker labels and subtitles:

```bash
curl -sS --fail-with-body "https://api.elevenlabs.io/v1/speech-to-text" \
  -H "xi-api-key: $ELEVENLABS_API_KEY" \
  -F "file=@audio.mp3" \
  -F "model_id=scribe_v3" \
  -F "tag_audio_events=false" \
  -F "diarize=true" \
  -F 'additional_formats=[{"format": "srt"}]'
```

The response is always JSON, whatever OpenAI's `response_format` was:

```json
{
  "language_code": "eng",
  "language_probability": 0.99,
  "text": "Hello there. How are you today?",
  "audio_duration_secs": 2.1,
  "words": [
    { "text": "Hello", "start": 0.0, "end": 0.4, "type": "word", "speaker_id": "speaker_0", "logprob": -0.1 },
    { "text": " ", "start": 0.4, "end": 0.45, "type": "spacing", "speaker_id": "speaker_0", "logprob": 0 }
  ],
  "additional_formats": [
    { "requested_format": "srt", "file_extension": "srt", "content_type": "text/srt", "is_base64_encoded": false, "content": "1\n00:00:00,000 --> 00:00:02,100\nHello there. How are you today?\n" }
  ]
}
```

Read it as [How the transcript comes back](transcription.md#how-the-transcript-comes-back) says, with the names above. `start`, `end`, `speaker_id` and `audio_duration_secs` can be `null`. `additional_formats` is there only when the request asked for one. Where the app needs segments, write the function in [Segments](transcription.md#segments) in the project's language.

## Errors, retries and timeouts

Any status other than 200 is an error, and its body is JSON:

```json
{ "detail": { "status": "quota_exceeded", "message": "..." } }
```

A 422 has a list in `detail` instead, one entry for each field that was wrong.

| OpenAI | ElevenLabs |
| --- | --- |
| 401, or the client's authentication error | 401 |
| 429, or the client's rate limit error | 429 |
| `error.message`, `error.code` in the body | `detail.message`, `detail.status` |

Keep what the app does when a call fails, and keep its own timeout and retry code as it is. OpenAI's own SDKs retried a failed call by themselves, usually twice; most community clients never did. A plain request doesn't. Don't write a retry loop: where the old client retried, tell the user the call is no longer retried. Set the HTTP client's timeout to what the OpenAI client's was.
