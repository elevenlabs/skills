# C# and .NET

How the calls in [Text to speech](text-to-speech.md) and [Transcription](transcription.md) are written with the ElevenLabs C# and .NET SDK. Those two pages hold the rules: what each OpenAI setting becomes, voices, formats, and what stays on OpenAI. Read them first; this page only changes how the code is written.

Checked against `ElevenLabs.Net` 1.0.0. If the installed SDK disagrees with this page, the installed SDK is right.

## Install

```bash
dotnet add package ElevenLabs.Net
```

Run it in the project that references `OpenAI`. It adds `<PackageReference Include="ElevenLabs.Net" Version="1.0.0" />` to that `.csproj`, or the version to `Directory.Packages.props` where the solution keeps versions there.

- The package targets .NET 8, .NET 9, .NET Standard 2.0 and .NET Framework 4.6.2. NuGet brings its dependencies; there is nothing else to install. On .NET 6 or 7 it builds, with warnings that those dependencies don't support that .NET: tell the user.
- On .NET Framework (C# 7.3 unless the project says otherwise), three things in this page's code don't compile: write `using (...) { }` blocks in place of `await using var` and `using var`, and `File.WriteAllBytes(...)` in place of `await File.WriteAllBytesAsync(...)`. Everything else is written the same.
- Only `ElevenLabs.Net` is this SDK. `ElevenLabs`, `ElevenLabs-DotNet`, `ElevenLabs.SDK` and `Newtro.ElevenLabs.DotNet.SDK` are other people's packages with different calls. A project that already references `ElevenLabs` or `ElevenLabs-DotNet` does not build with this SDK next to it (both define `ElevenLabs.ElevenLabsClient`): leave its OpenAI calls alone and tell the user.

## Client

```csharp
using ElevenLabs;

var elevenlabs = new ElevenLabsClient(); // reads ELEVENLABS_API_KEY
```

The key is read when the client is created, not when the assembly loads. Where the app keeps its keys in configuration, pass the value: `new ElevenLabsClient(builder.Configuration["ELEVENLABS_API_KEY"])`. Creating the client never fails: with no key, the first call throws `UnauthorizedError` (a 401). So create one client where the app creates its OpenAI client and reuse it: a field, or `builder.Services.AddSingleton(new ElevenLabsClient())` in ASP.NET Core. Code that stays on OpenAI keeps working with no ElevenLabs key. OpenAI's client threw `ArgumentNullException` when created without a key; if the app relied on that at startup, check `ELEVENLABS_API_KEY` there.

## Text to speech

`ConvertAsync` and `StreamAsync` both return a `Stream` to read. The voice ID is the first argument, the format sits on the request, and everything else goes in `Body`. `StreamAsync` has its own types: `StreamTextToSpeechRequest`, `BodyTextToSpeechStream`, `StreamTextToSpeechRequestOutputFormat`. The request is sent when the method is called, and the `await` returns once the response has started. So an error from the API is thrown by the `await`, before there is any audio to read.

### A file, or all the bytes

OpenAI's `GenerateSpeechAsync` returned a `BinaryData`. Here, read the stream to the end (it cannot seek and has no `Length`): `buffer.ToArray()` is then all the bytes. Write the file only after that, so a failure leaves no half-written file.

```csharp
const string ElevenLabsVoiceId = "JBFqnCBsd6RMkjVDRZzb"; // George, a placeholder: choose your own voice

await using var audio = await elevenlabs.TextToSpeech.ConvertAsync(
    ElevenLabsVoiceId,
    new ConvertTextToSpeechRequest { Body = new BodyTextToSpeechFull { Text = text, ModelId = "eleven_v4" } }
);
using var buffer = new MemoryStream();
await audio.CopyToAsync(buffer);
await File.WriteAllBytesAsync(path, buffer.ToArray());
```

If the connection drops while the audio is being read, `CopyToAsync` or `ReadAsync` throws an `IOException` (`HttpIOException` on .NET 8 and later when the response just ends early), which is not one of the SDK's exceptions; with OpenAI the same drop failed the call itself. So keep the call and the read in a `try` of their own, away from any `catch (IOException)` that is about the file, and catch `IOException` there to do what the app did when the OpenAI call failed.

### Passed on as it is generated

```csharp
await using var audio = await elevenlabs.TextToSpeech.StreamAsync(
    ElevenLabsVoiceId,
    new StreamTextToSpeechRequest { Body = new BodyTextToSpeechStream { Text = text, ModelId = "eleven_v4" } }
);
await audio.CopyToAsync(output);
```

`output` is any `Stream`. In ASP.NET Core, return `Results.Stream(audio, "audio/mpeg")` from a minimal API or `File(audio, "audio/mpeg")` from a controller, and declare `audio` with a plain `var`, not `await using`: the framework reads the stream and disposes it. If the API refuses the call, the `await` throws before the response has begun, so the route can still answer with an error.

### With a setting kept

```csharp
var request = new ConvertTextToSpeechRequest
{
    OutputFormat = ConvertTextToSpeechRequestOutputFormat.Pcm24000,
    Body = new BodyTextToSpeechFull
    {
        Text = text, ModelId = "eleven_multilingual_v2", VoiceSettings = new VoiceSettings { Speed = 1.1 },
    },
};
await using var audio = await elevenlabs.TextToSpeech.ConvertAsync(ElevenLabsVoiceId, request);
```

- Formats are the API's names without the underscores: `Mp344100128`, `Opus48000128`, `Pcm24000`, and `Wav24000` on the `convert` type only. `Speed` is a `double`; OpenAI's `SpeedRatio` was a `float`.
- For a format that is a string at run time: `ConvertTextToSpeechRequestOutputFormat.FromCustom(format)`. It takes any string and sends it as it is, so turn OpenAI's name into ElevenLabs' first.

## Transcription

`SpeechToText.ConvertAsync` sends the request when it is called. It returns a wrapper around one of three kinds of reply. This guide only ever gets a single transcript, so unwrap it with `AsSpeechToTextChunkResponseModel()`.

### The text

```csharp
await using var file = File.OpenRead(path);
var body = new BodySpeechToTextV1SpeechToTextPost
{
    ModelId = "scribe_v3",
    File = new FileParameter { Stream = file, FileName = Path.GetFileName(path) },
    TagAudioEvents = false,
};
var response = await elevenlabs.SpeechToText.ConvertAsync(new ConvertSpeechToTextRequest { Body = body });
var result = response.AsSpeechToTextChunkResponseModel();
string text = result.Text;
```

- Bytes already in memory: `File = new FileParameter { Stream = new MemoryStream(bytes), FileName = filename }`. Always set `FileName`: a bare `Stream` compiles too, but it is uploaded with no file name and the API does not see a file.
- Other settings go in the same body: `LanguageCode = "en"`, `Temperature = 0.2`.

### Words and times

```csharp
var words = result.Words
    .Where(w => w.Type == SpeechToTextWordResponseModelType.Word)
    .Select(w => new { Word = w.Text, Start = w.Start ?? 0, End = w.End ?? 0 })
    .ToList();
string language = result.LanguageCode; // "eng"
double duration = result.AudioDurationSecs ?? words.LastOrDefault()?.End ?? 0;
```

`Start`, `End` and `AudioDurationSecs` are `double?`, in seconds. OpenAI's `StartTime`, `EndTime` and `Duration` were `TimeSpan`: use `TimeSpan.FromSeconds(...)` where the app expects one. `Type` is `Word`, `Spacing` or `AudioEvent`, and also compares with a string (`w.Type == "word"`). Where the app read segments, write the function from [Segments](transcription.md#segments) in C# with these fields: `Text`, `Start`, `End`, `Type`, `SpeakerId`.

### Subtitles

Does not work in 1.0.0, and treat that as true of any later version until this page says otherwise: the body has `AdditionalFormats` and code that sets it compiles, which is no sign that it works. The SDK cannot send it: a `List` makes `ConvertAsync` throw `TargetParameterCountException` before anything is sent, an array ends the process with a stack overflow, and a collection expression sends the field empty. Leave a call that asks for `srt` or `vtt` on OpenAI and list it, with this as the reason. Don't build subtitles from the words, and don't get around it with a type of your own or a direct call to the HTTP API.

### Speaker labels

Add `Diarize = true` to the body. Each entry in `result.Words` then has a `SpeakerId`, a `string?` such as `speaker_0`.

## Errors, retries and timeouts

| OpenAI (`OpenAI` package) | ElevenLabs |
| --- | --- |
| `ClientResultException`, with `Status` | `ElevenLabsClientApiException`, with `StatusCode` and `Body` |
| A timeout | `ApiTimeoutException`, in `ElevenLabs.Http.Exceptions`. Not an `ElevenLabsClientApiException`, and not retried |
| No connection | `ApiConnectionException`, in the same namespace |
| A cancelled `CancellationToken` | Still `OperationCanceledException`. The token is the call's last argument, after the `RequestOptions` |
| `new OpenAIClientOptions { NetworkTimeout = ... }` | `new ElevenLabsClient(clientOptions: new ClientOptions { Timeout = TimeSpan.FromSeconds(30) })`. 240 seconds by default |
| A timeout on one call | `new RequestOptions { Timeout = TimeSpan.FromSeconds(30) }` as the argument after the request. The shorter of this and the client's applies |
| `RetryPolicy = new ClientRetryPolicy(maxRetries: 3)` | `MaxRetries = 3` on `ClientOptions`, or on `RequestOptions` for one call. Text to speech only |

Put the `try` around the `await` of the call and the reading of the audio, and catch a rate limit with `catch (ElevenLabsClientApiException error) when (error.StatusCode == 429)`. 400, 401, 403, 404, 409 and 422 also have their own classes (`BadRequestError`, `UnauthorizedError`, `ForbiddenError`, `NotFoundError`, `ConflictError`, `UnprocessableEntityError`), and their `Body` is a `JsonElement`. For every other status `Body` is the reply as a `string`. `error.Body.ToString()` is the JSON text in both cases. A timeout covers the wait for the response to start, not reading the audio after that.

**Retries.** OpenAI's .NET client retried a failed call three more times by default. The ElevenLabs SDK retries text to speech twice by default (408, 429 and 5xx). It never retries a transcription, and `MaxRetries` changes nothing there. Don't write a retry loop: where the app set a retry count, pass it as `MaxRetries` for text to speech, and tell the user that transcriptions are no longer retried and that text to speech is retried twice unless they set it.
