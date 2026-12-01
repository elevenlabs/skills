# Java

How the calls in [Text to speech](text-to-speech.md) and [Transcription](transcription.md) are written with the ElevenLabs Java SDK. Those two pages hold the rules: what each OpenAI setting becomes, voices, formats, and what stays on OpenAI. Read them first; this page only changes how the code is written.

Checked against `io.elevenlabs:elevenlabs-java` 1.0.0. If the installed SDK disagrees with this page, the installed SDK is right.

## Install

The package is `io.elevenlabs:elevenlabs-java`, on Maven Central. It needs Java 8 or later and nothing else installed: OkHttp and Jackson come with it. Kotlin and other JVM languages use the same package. List it where the project lists its OpenAI dependency.

- Gradle: `implementation 'io.elevenlabs:elevenlabs-java:1.0.0'` in `build.gradle`, or `implementation("io.elevenlabs:elevenlabs-java:1.0.0")` in `build.gradle.kts`.
- Maven, in `pom.xml`: `<dependency><groupId>io.elevenlabs</groupId><artifactId>elevenlabs-java</artifactId><version>1.0.0</version></dependency>`
- Not this SDK: `net.andrewcpu:elevenlabs-api` (a community package, last released in 2023), `io.elevenlabs:elevenlabs-android` (the Android SDK for voice agents) and `org.springframework.ai:spring-ai-elevenlabs` (Spring AI's own client).

## Client

The Java packages start with `com.elevenlabs.api`, not `io.elevenlabs`. Everything this page uses:

| Package | Classes |
| --- | --- |
| `com.elevenlabs.api` | `ElevenLabsClient`, `ElevenlabsApiClient`, `AsyncElevenlabsApiClient` |
| `com.elevenlabs.api.core` | `FileStream`, `RequestOptions`, `ElevenlabsApiApiException`, `ElevenlabsApiException` |
| `com.elevenlabs.api.errors` | `TooManyRequestsError`, `UnauthorizedError`, `BadRequestError`, `NotFoundError`, `ForbiddenError`, `UnprocessableEntityError` |
| `com.elevenlabs.api.types` | `VoiceSettings`, `BodySpeechToTextV1SpeechToTextPost`, `SpeechToTextChunkResponseModel`, `SpeechToTextWordResponseModel`, `SpeechToTextWordResponseModelType`, `HttpValidationError` |
| `com.elevenlabs.api.resources.texttospeech.requests` | `BodyTextToSpeechFull`, `StreamTextToSpeechRequest` |
| `com.elevenlabs.api.resources.texttospeech.types` | `ConvertTextToSpeechRequestOutputFormat`, `StreamTextToSpeechRequestOutputFormat` |
| `com.elevenlabs.api.resources.speechtotext.requests` | `ConvertSpeechToTextRequest` |
| `com.elevenlabs.api.resources.speechtotext.types` | `ConvertSpeechToTextResponse` |

Create one client and reuse it, in a `static final` field or as a bean:

```java
static final String ELEVENLABS_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"; // George, a placeholder: choose your own voice
static final ElevenLabsClient elevenlabs = ElevenLabsClient.builder().build(); // reads ELEVENLABS_API_KEY
```

`builder()` reads `ELEVENLABS_API_KEY` from the environment when it is called. If the app gets its OpenAI key from somewhere else (a Spring property, a dotenv library), get this one the same way and pass it: `ElevenLabsClient.builder().apiKey(key).build()`. In Spring, give the property's placeholder an empty default, `${ELEVENLABS_API_KEY:}`: without one, Spring fails at startup when the variable isn't set and the routes that stay on OpenAI go down with it; with it, the app starts and the first call is the 401. Creating the client never fails. With no key, the first call throws `UnauthorizedError` (401), so a process that has no ElevenLabs key still starts and its OpenAI code keeps working. `ElevenlabsApiClient` (lowercase `l`), the name in the SDK's README, is the parent class and works the same. For non-blocking code, `AsyncElevenlabsApiClient` takes the same requests and returns a `CompletableFuture` of each result.

## Text to speech

`convert` and `stream` take the voice ID, then a request whose builder starts with `text(...)`. Both return a `java.io.InputStream`, where the OpenAI SDK returned an `HttpResponse` with the stream in `response.body()`. The request is sent by the call itself, so an error from ElevenLabs is thrown by `convert(...)` or `stream(...)`, before any audio is read. Close the stream when done (try-with-resources): it holds the connection.

### A file, or all the bytes

```java
BodyTextToSpeechFull request = BodyTextToSpeechFull.builder().text(text).modelId("eleven_v4").build();
try (InputStream audio = elevenlabs.textToSpeech().convert(ELEVENLABS_VOICE_ID, request)) {
  Files.copy(audio, Paths.get(path), StandardCopyOption.REPLACE_EXISTING);
}
```

For the bytes, replace the `Files.copy` line with `byte[] data = audio.readAllBytes();` (Java 9 or later; on Java 8, run the loop below into a `ByteArrayOutputStream`). A failed call leaves no file behind: `convert` throws before `Files.copy` runs.

### Passed on as it is generated

```java
StreamTextToSpeechRequest request = StreamTextToSpeechRequest.builder().text(text).modelId("eleven_v4").build();
try (InputStream audio = elevenlabs.textToSpeech().stream(ELEVENLABS_VOICE_ID, request)) {
  byte[] buffer = new byte[8192];
  int n;
  while ((n = audio.read(buffer)) != -1) {
    out.write(buffer, 0, n);
    out.flush();
  }
}
```

`out` is any `OutputStream`, such as a servlet response's. On Java 9 or later the loop can be `audio.transferTo(out)`. Call `stream(...)` before the app's own response starts, where a failure can still become an error response. In Spring MVC that is the controller method, which then returns a `StreamingResponseBody` that runs the loop and closes `audio`.

### With a setting kept

```java
BodyTextToSpeechFull request = BodyTextToSpeechFull.builder()
  .text(text)
  .modelId("eleven_multilingual_v2")
  .outputFormat(ConvertTextToSpeechRequestOutputFormat.PCM_24000)
  .voiceSettings(VoiceSettings.builder().speed(1.1).build())
  .build();
```

Pass the request to `convert` as above. The other formats are `OPUS_48000_128`, `WAV_24000` and `MP_3_44100_128` (not `MP3_`). `stream` has its own type, `StreamTextToSpeechRequestOutputFormat`, with the same names and no WAV. Where the format is a string only known when the app runs, pass `ConvertTextToSpeechRequestOutputFormat.valueOf("pcm_24000")`. It accepts any string, so check the value against [Formats](text-to-speech.md#formats) first.

## Transcription

### The text

```java
try (InputStream file = Files.newInputStream(Paths.get(path))) {
  BodySpeechToTextV1SpeechToTextPost body = BodySpeechToTextV1SpeechToTextPost.builder()
    .modelId("scribe_v3")
    .file(new FileStream(file, Paths.get(path).getFileName().toString(), null))
    .tagAudioEvents(false)
    .build();
  SpeechToTextChunkResponseModel transcript = elevenlabs.speechToText()
    .convert(
      ConvertSpeechToTextRequest.builder().bodySpeechToTextV1SpeechToTextPost(body).build(),
      RequestOptions.builder().maxRetries(0).build())
    .getSpeechToTextChunkResponseModel()
    .orElseThrow(() -> new IllegalStateException("Expected one transcript"));
  return transcript.getText();
}
```

- `modelId(...)` comes first on the builder. Other settings go on it too: `.languageCode("en")`, `.temperature(0.2)`.
- The file is a `FileStream`: a stream, a file name, and a content type that can be `null`. Always give the name: with `new FileStream(stream)` alone the API doesn't see a file and the call fails. For bytes already in memory: `new FileStream(new ByteArrayInputStream(data), "audio.mp3", null)`. Pass a file stream or a `ByteArrayInputStream`. Read any other stream (an upload, a download) into bytes first: the SDK sizes the upload from `available()`.
- `convert` returns a wrapper, `ConvertSpeechToTextResponse`. Its `getSpeechToTextChunkResponseModel()` is the transcript, as an `Optional` that is empty only for multichannel or webhook requests, which this guide never makes.
- Keep `maxRetries(0)` on every transcription call. See [Errors, retries and timeouts](#errors-retries-and-timeouts).

### Words and times

```java
List<Map<String, Object>> words = new ArrayList<>();
for (SpeechToTextWordResponseModel w : transcript.getWords()) {
  if (SpeechToTextWordResponseModelType.WORD.equals(w.getType())) { // not "spacing" or "audio_event"
    Map<String, Object> word = new LinkedHashMap<>();
    word.put("word", w.getText());
    word.put("start", w.getStart().orElse(0.0));
    word.put("end", w.getEnd().orElse(0.0));
    words.add(word);
  }
}
```

Use the app's own word type in place of the map. The type is a class with constants, not a Java enum, so compare it with `equals`. `getStart()` and `getEnd()` return an `Optional`; `getText()` and `getType()` don't. The language is `transcript.getLanguageCode()`, a `String`, and the duration is `transcript.getAudioDurationSecs()`, an `Optional<Double>`. Where the app read segments, write the function from [Segments](transcription.md#segments) in Java with these getters.

### Subtitles

Not possible with 1.0.0. The builder has `additionalFormats(...)`, but the SDK sends it in a shape the API rejects, so the call fails. Take this as true of later versions too, until this page says otherwise: the method being on the builder, and code that uses it compiling, is not a sign that it works. Leave a call that asks for `srt` or `vtt` on OpenAI and list it, with this as the reason. Don't build subtitles from the words, and don't get around it with a direct call to the HTTP API.

### Speaker labels

Add `.diarize(true)` to the builder. Each word's speaker is then `w.getSpeakerId().orElse("")`.

## Errors, retries and timeouts

Keep what the app does when a call fails; change only which error it catches. The SDK's errors are unchecked. They are thrown by the call itself (`convert`, `stream`), so the app's `try` goes around the call.

| OpenAI (`com.openai:openai-java`) | ElevenLabs |
| --- | --- |
| `OpenAIServiceException`, with `statusCode()` | `ElevenlabsApiApiException`, with `statusCode()` and `body()`: the parsed JSON as a `Map`, except an `HttpValidationError` for a 422 and `null` for a 5xx |
| `RateLimitException`, `UnauthorizedException`, `BadRequestException`, `NotFoundException`, `PermissionDeniedException`, `UnprocessableEntityException` | In the same order: `TooManyRequestsError`, `UnauthorizedError`, `BadRequestError`, `NotFoundError`, `ForbiddenError`, `UnprocessableEntityError` |
| `InternalServerException` | No class of its own: `ElevenlabsApiApiException` with `statusCode() >= 500` |
| `OpenAIIoException` | `ElevenlabsApiException`, the parent class, so catch it second. For a timeout, `getCause()` is a `java.io.InterruptedIOException`. A stall once the audio has started throws `java.net.SocketTimeoutException` from `read` instead |
| `.timeout(Duration.ofSeconds(30))` on the client builder | `ElevenLabsClient.builder().timeout(30)`, in seconds. The default is 240 |
| A timeout in one call's `RequestOptions` | `RequestOptions.builder().timeout(30).build()` as the call's last argument |
| `.maxRetries(3)` on the client builder | `ElevenLabsClient.builder().maxRetries(3)`, or `RequestOptions.builder().maxRetries(3).build()` on one call |

**Retries.** Text to speech carries over: `convert` and `stream` try a failed call (a 429, a 5xx) twice more by default, as OpenAI's SDK did, so drop a `maxRetries(2)`. Transcription doesn't. The SDK tries again but can't send the file a second time, so by default a 429 or a 5xx comes back seconds later as an `ElevenlabsApiException` with no status. With `maxRetries(0)` it comes back at once as itself, such as `TooManyRequestsError`. Don't write a retry loop: tell the user that transcription calls are no longer retried, and what `maxRetries` was if the app set it.
