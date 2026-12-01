# Rust

How the calls in [Text to speech](text-to-speech.md) and [Transcription](transcription.md) are written with the ElevenLabs Rust SDK. Those two pages hold the rules: what each OpenAI setting becomes, voices, formats, and what stays on OpenAI. Read them first; this page only changes how the code is written.

Checked against `elevenlabs-rust-sdk` 1.0.0. If the installed SDK disagrees with this page, the installed SDK is right.

## Install

```sh
cargo add elevenlabs-rust-sdk
cargo add tokio --features macros,rt-multi-thread
```

- The crate is `elevenlabs-rust-sdk` on crates.io and `elevenlabs_rust_sdk` in `use` lines. Cargo is the only package manager: the first command adds `elevenlabs-rust-sdk = "1.0.0"` under `[dependencies]` in `Cargo.toml`.
- Every call is `async` and needs a Tokio runtime. There is no blocking client. Skip the second command if the app already has Tokio. From code that isn't async, make a `tokio::runtime::Runtime` and run the call with its `block_on`.
- Nothing else to install: TLS is built in (rustls, no OpenSSL). The crate sets no minimum Rust version, but a fresh install today pulls in dependencies that need Rust 1.88. Where the project pins an older Rust (`rust-version` in `Cargo.toml`, or a `rust-toolchain.toml`), don't raise it, and use [HTTP](http.md) for this project instead.
- The crate is very large. Compiling it for the first time takes a minute or two and about 9 GB of memory. If `cargo check` or `cargo build` is killed while compiling `elevenlabs-rust-sdk`, that is why: tell the user, and don't switch to another crate.
- Not this SDK: `elevenlabs` (a command-line tool), `elevenlabs_rs`, `elevenlabs-sdk`, `elevenlabs-api`, `elevenlabs_tts` and `elevenlabs_stt`. They are other people's crates with different APIs. There is no `elevenlabs-rust` crate: that is the name of the SDK's repo.

## Client

```rust
let elevenlabs = ApiClient::new(ClientConfig::default())?; // reads ELEVENLABS_API_KEY here
```

- `ClientConfig::default()` reads `ELEVENLABS_API_KEY` when it is called, not when a request is made. Create the client after the app has loaded its env file.
- A missing key is not an error here. The client is created, and the first call fails with a 401. So create one client at startup and reuse it: code that stays on OpenAI keeps working in a process with no ElevenLabs key. `ApiClient` is `Send + Sync` but not `Clone`: pass `&ApiClient`, or keep it in an `Arc` or in the app's state.
- `use elevenlabs_rust_sdk::prelude::*;` brings in every name on this page, and thousands more, such as `Error`, `File`, `Model` and `Voice`. A name the file imports itself wins. If one still clashes, import the page's names one by one from `elevenlabs_rust_sdk::` instead.
- Requests are made with `Type::builder()...build()?`, and `build()` fails only when a required field was not set.

## Text to speech

`convert` and `stream` take the voice ID, a request and the options for this call (`None` here). The request is sent when the call is awaited, so an error from the API is returned by the call itself, before any audio is read. Both return a `ByteStream`, which has two methods: `collect()` for all the bytes and `try_next()` for the next piece. It is not a `Stream` or an `AsyncRead`.

### A file, or all the bytes

```rust
const ELEVENLABS_VOICE_ID: &str = "JBFqnCBsd6RMkjVDRZzb"; // George, a placeholder: choose your own voice

let body = BodyTextToSpeechFull::builder().text(text).model_id("eleven_v4").build()?;
let request = TextToSpeechConvertRequest::builder().body(body).build()?;
let audio = elevenlabs.text_to_speech.convert(ELEVENLABS_VOICE_ID, &request, None).await?;
let data = audio.collect().await?; // Vec<u8>
std::fs::write(path, &data)?;
```

### Passed on as it is generated

`stream` has its own request types, with the same fields. For an HTTP response in axum, the second part takes the place of the loop: it turns the audio into a body with the `futures` crate, to return with the app's `Content-Type`. A failed request has already been returned by `stream(...).await`, so the route can still answer with an error status.

```rust
let body = BodyTextToSpeechStream::builder().text(text).model_id("eleven_v4").build()?;
let request = StreamRequest::builder().body(body).build()?;
let mut audio = elevenlabs.text_to_speech.stream(ELEVENLABS_VOICE_ID, &request, None).await?;
while let Some(chunk) = audio.try_next().await? {
    writer.write_all(&chunk)?; // chunk is bytes::Bytes, writer any std::io::Write
}

let stream = futures::stream::try_unfold(audio, |mut audio| async move {
    Ok::<_, ApiError>(audio.try_next().await?.map(|chunk| (chunk, audio)))
});
let body = axum::body::Body::from_stream(stream);
```

### With a setting kept

```rust
let settings = VoiceSettings::builder().speed(1.1).build()?;
let body = BodyTextToSpeechFull::builder()
    .text(text).model_id("eleven_multilingual_v2").voice_settings(settings).build()?;
let request = TextToSpeechConvertRequest::builder()
    .output_format(ConvertOutputFormatQueryParameter1::Pcm24000).body(body).build()?;

let output_format: ConvertOutputFormatQueryParameter1 =
    elevenlabs_rust_sdk::serde_json::from_value(json!(format_name))?;
```

- Formats are enum variants, and their underscores are uneven: `Mp3_44100_128`, `Opus48000_128`, `Pcm24000`, `Wav24000`. `stream` takes `StreamOutputFormatQueryParameter1`: the same names, without the WAV ones.
- The last two lines are for a format name that is only known when the app runs, such as `"pcm_24000"`. A name the SDK doesn't know is kept and sent as it is.

## Transcription

### The text

```rust
let body = BodySpeechToTextV1SpeechToTextPost::builder()
    .model_id("scribe_v3").tag_audio_events(false)
    .file(std::fs::read(path)?).file_file_name("audio.mp3") // file takes a Vec<u8>
    .build()?;
let query = SpeechToTextConvertQueryRequest::default();
let response = elevenlabs.speech_to_text.convert(&body, &query, None).await?;
let result = response.into_speech_to_text_chunk_response_model().ok_or("expected one transcript")?;
let text = result.text;
```

- `file` takes the audio as a `Vec<u8>`. Read a file from its path first, and pass bytes the app already holds as they are. Always set `file_file_name`, to the real file name where there is one: without it the upload is named `file`, with no extension.
- `convert` returns an enum: the transcript, or the reply to a multichannel or webhook request, which this guide never makes. `into_speech_to_text_chunk_response_model()` gives the transcript as an `Option`. In a function that returns `anyhow::Result`, end that line with `.context("expected one transcript")?`.
- `language` becomes `.language_code("en")` and `temperature` becomes `.temperature(0.0)`, both on the body builder.

### Words and times

```rust
let words: Vec<(String, f64, f64)> = result.words.iter()
    .filter(|w| w.r#type == SpeechToTextWordResponseModelType::Word)
    .map(|w| (w.text.clone(), w.start.unwrap_or(0.0), w.end.unwrap_or(0.0)))
    .collect();
let language = result.language_code.as_str(); // "eng"
let duration = result.audio_duration_secs.or_else(|| result.words.last().and_then(|w| w.end));
```

Each entry of `result.words` has `text` (`String`), `start` and `end` (`Option<f64>`, in seconds), `r#type` (`Word`, `Spacing` or `AudioEvent`) and `speaker_id` (`Option<String>`). Where the app read `segments`, write the function from [Segments](transcription.md#segments) in Rust, using these fields.

### Subtitles

```rust
let srt_options = ExportOptions::Srt { data: SrtExportOptions::builder().build()? };

    .additional_formats(AdditionalFormats(vec![srt_options])) // on the body builder

let exported = result.additional_formats.into_iter().flatten().flatten().next();
let srt = exported.map(|format| format.content).unwrap_or_default();
```

### Speaker labels

Add `.diarize(true)` to the body builder. Each word's speaker is then `word.speaker_id.as_deref().unwrap_or("")`: `speaker_0`, `speaker_1`.

## Errors, retries and timeouts

Every call returns `Result<_, ApiError>`. An HTTP error is `ApiError::Http { status, message }`, except a 422 validation error, which is `ApiError::UnprocessableEntityError`. No response at all is `ApiError::Network(e)`, where `e` is a `reqwest::Error`. There is no method that returns the status, so where the app looked at one, add `status_of`: a rate limit is `Some(429)` and a missing key `Some(401)`. The last two lines set a timeout and retries, on the client (`ApiClient::new(config)?`) and on one call; `Duration` is `std::time::Duration`.

```rust
fn status_of(error: &ApiError) -> Option<u16> {
    match error {
        ApiError::Http { status, .. } => Some(*status), // the response body is in `message`
        ApiError::BadRequestError(_) => Some(400),
        ApiError::UnprocessableEntityError(_) => Some(422),
        _ => None, // no response: ApiError::Network(e), a timeout when e.is_timeout()
    }
}

let config = ClientConfig { timeout: Duration::from_secs(30), max_retries: 2, ..ClientConfig::default() };
let options = Some(RequestOptions::new().timeout_seconds(30).max_retries(2)); // a call's last argument
```

- **Timeouts.** The default is 240 seconds. On a call, the timeout is in whole seconds and covers the whole response, so on `stream` it cuts off audio that takes longer. On the client, it limits each wait in a text to speech call (connecting, then each piece of audio), so long audio still arrives whole.
- **Text to speech is retried** 3 times by default (4 requests in all) after a 408, 429 or 5xx, a failed connection or a timeout. So a call can take four times its timeout. `async-openai` also tries three more times by default, so leave the default, and where the app set its own number, pass that as `max_retries`.
- **Transcription is never retried.** `speech_to_text.convert` sends one request whatever `max_retries` says. Don't write a retry loop: tell the user that transcriptions are no longer retried, and what the app's retry setting was.
