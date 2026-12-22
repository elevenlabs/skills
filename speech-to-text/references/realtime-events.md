# Real-Time Event Reference

Complete reference for events in real-time speech-to-text streaming.

## Sent Events (Client → Server)

### input_audio_chunk

Send audio data for transcription.

```json
{
  "message_type": "input_audio_chunk",
  "audio_base_64": "<base64-encoded-pcm-audio>",
  "commit": false,
  "sample_rate": 16000
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `message_type` | string | Yes | Always `"input_audio_chunk"` |
| `audio_base_64` | string | Yes | Base64-encoded PCM audio data |
| `commit` | boolean | Yes | Whether to commit after this chunk |
| `sample_rate` | number | No | Sample rate in Hz (8000-48000) |
| `previous_text` | string | No | Context from prior transcript (first chunk only, max 50 chars) |

### commit

Finalize the current transcript segment.

```json
{
  "message_type": "commit"
}
```

### update_keyterms

Replace the session's keyterm list without reconnecting. An empty list clears it. The same limits apply as to the `keyterms` connection parameter, and the new list is used from the next commit onward. The SDKs have no helper for this message, so send it directly on the WebSocket connection.

```json
{
  "message_type": "update_keyterms",
  "keyterms": ["ElevenLabs", "Scribe"]
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `message_type` | string | Yes | Always `"update_keyterms"` |
| `keyterms` | array | Yes | New keyterm list; `[]` clears it |

The server answers with `keyterms_updated` or `keyterms_update_rejected`.

## Received Events (Server → Client)

All received events use `message_type` as the discriminator field.

### session_started

Connection established successfully.

```json
{
  "message_type": "session_started",
  "session_id": "0b0a72b57fd743ebbed6555d44836cf2",
  "config": {
    "sample_rate": 16000,
    "audio_format": "pcm_16000",
    "language_code": "en",
    "model_id": "scribe_v3_live",
    "commit_strategy": "manual",
    "enable_logging": true,
    "include_timestamps": true
  }
}
```

### partial_transcript

Interim transcription results, updates frequently as audio is processed.

```json
{
  "message_type": "partial_transcript",
  "text": "Hello, how are"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"partial_transcript"` |
| `text` | string | Current partial transcription |
| `turn_probability` | number \| null | Probability that the speaker has finished their turn. Only sent for models that predict turns (`scribe_v3_live`). WebSocket API only: not yet exposed by the SDK realtime helpers |
| `language_code` | string \| null | Language of the speech so far in the current turn. Only present when `include_language_detection=true`; `null` until enough text is detected with confidence. The committed transcript's `language_code` is authoritative |

### final_transcript

A stable result for a segment after speech settles but before the segment is committed.

```json
{
  "message_type": "final_transcript",
  "text": "Hello, how are you today?"
}
```

### final_transcript_with_timestamps

A delayed final result sent when timestamps or language detection are enabled.

```json
{
  "message_type": "final_transcript_with_timestamps",
  "text": "Hello, how are you today?",
  "language_code": "en",
  "words": [
    {"text": "Hello", "start": 0.0, "end": 0.32, "type": "word", "logprob": -0.03}
  ]
}
```

`language_code` and `words` are optional and depend on the enabled session options.

### committed_transcript

Final transcription after commit.

```json
{
  "message_type": "committed_transcript",
  "text": "Hello, how are you today?"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"committed_transcript"` |
| `text` | string | Finalized transcription |

### committed_transcript_with_timestamps

Final transcription with word-level timing. Sent after `committed_transcript` when `include_timestamps=true`.

```json
{
  "message_type": "committed_transcript_with_timestamps",
  "text": "Hello, how are you today?",
  "language_code": "en",
  "words": [
    {"text": "Hello", "start": 0.0, "end": 0.32, "type": "word"},
    {"text": " ", "start": 0.32, "end": 0.35, "type": "spacing"},
    {"text": "how", "start": 0.40, "end": 0.55, "type": "word"}
  ]
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"committed_transcript_with_timestamps"` |
| `text` | string | Full transcription text |
| `language_code` | string | Detected language code |
| `words` | array | Word-level timing data |
| `words[].text` | string | The word or token |
| `words[].start` | number | Start time in seconds |
| `words[].end` | number | End time in seconds |
| `words[].type` | string | `"word"`, `"spacing"`, or `"audio_event"` |
| `words[].speaker_id` | string | Speaker identifier (if diarization enabled) |

### eager_end_of_turn

Early end-of-turn signal, sent when a partial transcript's `turn_probability` reaches `eager_end_of_turn_threshold`. Only sent with `commit_strategy=turn_prediction` and `eager_end_of_turn_threshold` set. It can precede a `committed_transcript` or a `turn_resumed`.

```json
{
  "message_type": "eager_end_of_turn",
  "text": "Can you move it to Wednesday at three",
  "turn_probability": 0.64
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"eager_end_of_turn"` |
| `text` | string | Partial transcript text that reached the threshold |
| `turn_probability` | number | Probability that the speaker has finished their turn |

### turn_resumed

Sent after an `eager_end_of_turn` when the speaker keeps talking and the partial transcript gains new words. A reply drafted from the eager text is stale.

```json
{
  "message_type": "turn_resumed",
  "text": "Can you move it to Wednesday at three instead"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"turn_resumed"` |
| `text` | string | Updated partial transcript text |

### edited_transcript

Edited version of a committed segment. Sent when the connection includes `transcript_edit`.

```json
{
  "message_type": "edited_transcript",
  "text": "our next meeting is on the twelfth of July twenty twenty-six",
  "edited_text": "our next meeting is on 2026-07-12"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"edited_transcript"` |
| `text` | string | Committed transcript text that the instruction was applied to |
| `edited_text` | string | Edited text; identical to `text` when no edits were made |

### committed_transcript_entities

Entities detected in a committed segment when the connection includes `entity_detection`.

```json
{
  "message_type": "committed_transcript_entities",
  "text": "My name is Alice.",
  "entities": [
    {
      "text": "Alice",
      "entity_type": "name_given",
      "start_char": 11,
      "end_char": 16
    }
  ]
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"committed_transcript_entities"` |
| `text` | string | Committed transcript segment scanned for entities |
| `entities` | array | Detected entities; empty when none are found |
| `entities[].text` | string | Text identified as an entity |
| `entities[].entity_type` | string | Detected entity type |
| `entities[].start_char` | integer | Start character offset in `text` |
| `entities[].end_char` | integer | End character offset in `text` |

### redacted_transcript

Redacted version of a committed segment. Sent when the connection includes `entity_redaction`.

```json
{
  "message_type": "redacted_transcript",
  "text": "My name is Alice.",
  "redacted_text": "My name is {NAME_0}."
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"redacted_transcript"` |
| `text` | string | Committed transcript text that entities were redacted from |
| `redacted_text` | string | Committed text with each redacted entity replaced by a marker |

### keyterms_updated

An `update_keyterms` list was accepted.

```json
{
  "message_type": "keyterms_updated",
  "keyterm_count": 2
}
```

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"keyterms_updated"` |
| `keyterm_count` | integer | Number of keyterms in the new list |

### keyterms_update_rejected

An `update_keyterms` list was refused. This is not an error: the session keeps its current list and stays open.

| Field | Type | Description |
|-------|------|-------------|
| `message_type` | string | `"keyterms_update_rejected"` |
| `reason` | string | `too_many_terms`, `too_many_characters`, or `invalid_keyterm` |
| `detail` | string | Explanation of the rejection |

## Error Events

### error

Sent when an error occurs.

```json
{
  "message_type": "error",
  "error": "input_error"
}
```

### Error Codes

| Code | Description |
|------|-------------|
| `auth_error` | Invalid API key or token |
| `quota_exceeded` | Usage limit reached |
| `input_error` | Unsupported audio format or invalid input |
| `rate_limited` | Too many requests |
| `commit_throttled` | Commits sent too frequently |
| `invalid_request` | Connection parameters were rejected; the session closes |
| `session_time_limit_exceeded` | Session exceeded max duration |
| `unaccepted_terms` | Terms not accepted in dashboard |
| `resource_exhausted` | Server capacity reached |
| `queue_overflow` | Server queue capacity reached |
| `chunk_size_exceeded` | Audio chunk too large |
| `insufficient_audio_activity` | Not enough speech detected |
| `transcriber_error` | Internal processing error |

## Connection Events

### open

WebSocket connection established (standard WebSocket event, not a JSON message).

### close

WebSocket connection closed (standard WebSocket close frame with code and reason).

## Event Handling Examples

### Python

The Python SDK uses `RealtimeEvents` members matching the `message_type` values. Each callback receives the event payload as a dict. `ERROR` also fires for every specific error event, so register it to catch all failures:

```python
from elevenlabs import RealtimeEvents

def on_committed_with_timestamps(data):
    for word in data.get("words", []):
        print(f"  {word['text']}: {word['start']}s - {word['end']}s")

connection.on(RealtimeEvents.SESSION_STARTED, lambda data: print(f"Session: {data.get('session_id')}"))
connection.on(RealtimeEvents.PARTIAL_TRANSCRIPT, lambda data: print(f"Partial: {data.get('text', '')}"))
connection.on(RealtimeEvents.FINAL_TRANSCRIPT, lambda data: print(f"Stable segment: {data.get('text', '')}"))
connection.on(RealtimeEvents.COMMITTED_TRANSCRIPT, lambda data: print(f"Final: {data.get('text', '')}"))
connection.on(RealtimeEvents.COMMITTED_TRANSCRIPT_WITH_TIMESTAMPS, on_committed_with_timestamps)
connection.on(RealtimeEvents.EDITED_TRANSCRIPT, lambda data: print(f"Edited: {data.get('edited_text', '')}"))
connection.on(RealtimeEvents.INVALID_REQUEST, lambda data: print(f"Connection rejected: {data.get('error')}"))
connection.on(RealtimeEvents.ERROR, lambda data: print(f"Error: {data.get('error')}"))
connection.on(RealtimeEvents.CLOSE, lambda: print("Connection closed"))
```

### JavaScript

The JavaScript SDK uses event names matching the `message_type` values:

```javascript
connection.on("session_started", (data) => {
  console.log("Session:", data.sessionId);
});

connection.on("partial_transcript", (data) => {
  console.log("Partial:", data.text);
});

connection.on("final_transcript", (data) => {
  console.log("Stable segment:", data.text);
});

connection.on("committed_transcript", (data) => {
  console.log("Final:", data.text);
});

connection.on("committed_transcript_with_timestamps", (data) => {
  for (const word of data.words) {
    console.log(`  ${word.text}: ${word.start}s - ${word.end}s`);
  }
});

connection.on("edited_transcript", (data) => {
  console.log("Edited:", data.edited_text);
});

connection.on("error", (error) => {
  console.error("Error:", error);
});

connection.on("invalid_request", (error) => {
  console.error("Connection rejected:", error.error);
});
```
