# Go

How the calls in [Text to speech](text-to-speech.md) and [Transcription](transcription.md) are written with the ElevenLabs Go SDK. Those two pages hold the rules: what each OpenAI setting becomes, voices, formats, and what stays on OpenAI. Read them first; this page only changes how the code is written.

Checked against `github.com/elevenlabs/elevenlabs-go` v1.0.1. If the installed SDK disagrees with this page, the installed SDK is right.

## Install

```bash
go get github.com/elevenlabs/elevenlabs-go
```

Before you run it, read the `go` line in the app's `go.mod`. The SDK needs Go 1.22 or later, and on an older line the install would raise it to 1.22: don't run it, and use [HTTP](http.md) for this project instead. Otherwise run it next to `go.mod`. It adds the module to `require` there and its checksums to `go.sum`; Go has no other package manager. Once the code imports it, run `go mod tidy`, which takes the `// indirect` mark off that line, and `go mod vendor` if the project has a `vendor` folder. Nothing else needs installing. Not `github.com/haguro/elevenlabs-go`, `github.com/taigrr/elevenlabs`, `github.com/Mliviu79/elevenlabs-go` or `github.com/plexusone/elevenlabs-go`: those are community packages with different calls.

## Client

```go
import (
	elevenlabs "github.com/elevenlabs/elevenlabs-go"
	elevenlabsclient "github.com/elevenlabs/elevenlabs-go/client"
	"github.com/elevenlabs/elevenlabs-go/core"
	"github.com/elevenlabs/elevenlabs-go/option"
	"github.com/elevenlabs/elevenlabs-go/types"
)

const elevenLabsVoiceID = "JBFqnCBsd6RMkjVDRZzb" // George, a placeholder: choose your own voice
```

Import only the packages a file uses, or it won't compile: `elevenlabs` has the pointer helpers, `types` the requests and results, `core` the error, `option` the options. Every call takes a `context.Context` first. Optional fields are pointers: `elevenlabs.String`, `elevenlabs.Bool` and `elevenlabs.Float64` make them, and enum constants have `Ptr()`.

Create the client with `client := elevenlabsclient.NewClient()`. `NewClient` reads `ELEVENLABS_API_KEY` when it is called, not when the package is loaded, and it never fails: with no key it still returns a client, and the first call comes back as a 401. So code that stays on OpenAI keeps working without an ElevenLabs key. Create one client where the app creates its OpenAI client, after its env file is loaded, and pass it to the code that makes the speech calls. Not in a package-level `var`: that runs before `main`, so before `godotenv.Load()`, and the client would never have a key. Where the app has no OpenAI client, because it called OpenAI over `net/http` itself, create the client inside the function that makes the call, so the function keeps its name and arguments. That is cheap: `NewClient` opens no connection and takes microseconds, and every client shares Go's default HTTP connections.

## Text to speech

`Convert` and `Stream` return an `io.Reader` and an error. The request is sent by the call itself, so a failure from the API is that error, before any audio is read. The reader takes the place of the response body the app read from OpenAI. It closes itself when the audio ends, so drop the `Close()` that went with the old body. The context covers the reading too: once it is cancelled, the rest of the audio fails to read with `context canceled`, so read the audio before a `defer cancel()` runs. The two calls don't take the same arguments. `Convert` takes `types.BodyTextToSpeechFull` and `Stream` takes `types.StreamTextToSpeechRequest`, each with its own format type. The voice ID is the second argument of both.

### A file, or all the bytes

```go
audio, err := client.TextToSpeech.Convert(ctx, elevenLabsVoiceID, &types.BodyTextToSpeechFull{
	Text:    text,
	ModelId: elevenlabs.String("eleven_v4"),
})
if err != nil {
	return err
}
data, err := io.ReadAll(audio) // before the file is created, so a failure leaves no empty file
if err != nil {
	return err
}
return os.WriteFile(path, data, 0o644)
```

### Passed on as it is generated

```go
audio, err := client.TextToSpeech.Stream(r.Context(), elevenLabsVoiceID, &types.StreamTextToSpeechRequest{
	Text:    text,
	ModelId: elevenlabs.String("eleven_v4"),
})
if err != nil {
	http.Error(w, "speech failed", http.StatusBadGateway)
	return
}
w.Header().Set("Content-Type", "audio/mpeg")
io.Copy(w, audio)
```

`w` and `r` are the two arguments of a `net/http` handler, which routers built on `net/http` pass on unchanged. `io.Copy` sends the audio on while it is still arriving. `Stream` returns the API's error before anything is written, so the handler can still answer with an error status.

### With a setting kept

```go
audio, err := client.TextToSpeech.Convert(ctx, elevenLabsVoiceID, &types.BodyTextToSpeechFull{
	Text:          text,
	ModelId:       elevenlabs.String("eleven_multilingual_v2"),
	OutputFormat:  types.ConvertTextToSpeechRequestOutputFormatPcm24000.Ptr(),
	VoiceSettings: &types.VoiceSettings{Speed: elevenlabs.Float64(1.1)},
})
```

The other formats are spelled the same way: `types.ConvertTextToSpeechRequestOutputFormatOpus48000128` and `types.ConvertTextToSpeechRequestOutputFormatWav24000`. `Stream` has its own type: `types.StreamTextToSpeechRequestOutputFormatPcm24000`, `types.StreamTextToSpeechRequestOutputFormatOpus48000128`, and no WAV constant. When the format is a string the app only has when it runs, `types.NewConvertTextToSpeechRequestOutputFormatFromString(name)` turns its ElevenLabs name into the type, or returns an error for a name `Convert` doesn't offer. Pass the result as `OutputFormat: &format`. For `Stream` it is `types.NewStreamTextToSpeechRequestOutputFormatFromString`.

## Transcription

SDK 1.0.1 can't upload audio: the `File` field of its transcription request is a `*string`, which is sent as text. So transcription calls go straight to the ElevenLabs HTTP API with the function below; [HTTP](http.md#transcription) describes the request. Add it once to the project, with `bytes`, `context`, `encoding/json`, `errors`, `io`, `mime/multipart`, `net/http` and `os` among its imports, and tell the user it is there and why. It reads `ELEVENLABS_API_KEY` each time it is called. It returns the SDK's own transcript type, so the rest of this section reads the result as the SDK would give it, and for any answer other than 200 the SDK's `*core.APIError`, which [Errors, retries and timeouts](#errors-retries-and-timeouts) covers.

```go
// elevenLabsTranscribe sends audio to ElevenLabs speech to text over HTTP: SDK 1.0.1 can't upload it.
func elevenLabsTranscribe(ctx context.Context, audio io.Reader, filename string, extra map[string]string) (*types.SpeechToTextChunkResponseModel, error) {
	var body bytes.Buffer
	form := multipart.NewWriter(&body) // writing to the buffer can't fail; reading the audio can
	_ = form.WriteField("model_id", "scribe_v3")
	_ = form.WriteField("tag_audio_events", "false")
	for name, value := range extra { // any other form fields, as text; nil for none
		_ = form.WriteField(name, value)
	}
	part, _ := form.CreateFormFile("file", filename)
	if _, err := io.Copy(part, audio); err != nil {
		return nil, err
	}
	_ = form.Close()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, elevenlabs.Environments.Production+"/v1/speech-to-text", &body)
	if err != nil {
		return nil, err
	}
	req.Header.Set("xi-api-key", os.Getenv("ELEVENLABS_API_KEY"))
	req.Header.Set("Content-Type", form.FormDataContentType())
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		data, _ := io.ReadAll(resp.Body)
		return nil, core.NewAPIError(resp.StatusCode, resp.Header, data, errors.New(string(data)))
	}
	var result types.SpeechToTextChunkResponseModel
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, err
	}
	return &result, nil
}
```

### The text

Open the file with `os.Open(path)` and pass it with its name: `result, err := elevenLabsTranscribe(ctx, file, filepath.Base(path), nil)`. For bytes already in memory, pass a reader and the file name the app has: `result, err := elevenLabsTranscribe(ctx, bytes.NewReader(data), "audio.mp3", nil)`. The text is `result.Text`. `language_code` and `temperature` go in the last argument, as text: `extra := map[string]string{"language_code": "en", "temperature": strconv.FormatFloat(temperature, 'f', -1, 64)}`.

### Words and times

```go
var words []Word // the app's own type: Word string; Start, End float64
for _, w := range result.Words {
	if w.Type != types.SpeechToTextWordResponseModelTypeWord {
		continue // "spacing" or "audio_event"
	}
	word := Word{Word: w.Text}
	if w.Start != nil && w.End != nil {
		word.Start, word.End = *w.Start, *w.End
	}
	words = append(words, word)
}
```

`Start`, `End` and `SpeakerId` are pointers that can be nil. The language is `result.LanguageCode`, a string such as `eng`. The duration is `result.AudioDurationSecs`, a `*float64` that can be nil. Where the app read segments, write the function from [Segments](transcription.md#segments) in Go with these fields.

### Subtitles

Pass `map[string]string{"additional_formats": "[{\"format\":\"srt\"}]"}` as the last argument. The SRT is then `result.AdditionalFormats[0].Content`; check the list isn't empty first.

### Speaker labels

Pass `map[string]string{"diarize": "true"}` as the last argument. Each word's `SpeakerId` then points to a label such as `speaker_1`.

## Errors, retries and timeouts

```go
var apiErr *core.APIError
if errors.As(err, &apiErr) {
	// apiErr.StatusCode is 429 for a rate limit, 401 for a missing or wrong key
	return fmt.Errorf("elevenlabs: %d %s", apiErr.StatusCode, apiErr.Body)
}
```

Every refusal from the API is a `*core.APIError` with `StatusCode`, `Body` (the response, as `[]byte`) and `Header`, from `elevenLabsTranscribe` too. A timeout or a failed connection is not one.

**Retries don't carry over as they were.** This SDK tries a failed text to speech call once more, after a 408, a 429 or a 5xx, and a call that fails both tries takes about 3 seconds to come back. `elevenLabsTranscribe` makes one request and never tries again. OpenAI's official Go SDK tried both twice more by default, and `go-openai` not at all. Leave it so, don't write a retry loop, and tell the user what changed: text to speech is tried once more, transcription is not. Where the app set a number itself, keep it for text to speech: the option counts tries, so `WithMaxRetries(n)` on the OpenAI side becomes `option.WithMaxAttempts(n + 1)`, on the client, as in `elevenlabsclient.NewClient(option.WithMaxAttempts(3))`, or as a call's last argument. `option.WithoutRetries()` only works as a call's last argument.

**Timeouts.** There is none by default. For one call, give it a context with a deadline: `ctx, cancel := context.WithTimeout(ctx, 30*time.Second)`, then `defer cancel()`. It fails with an error for which `errors.Is(err, context.DeadlineExceeded)` is true. That is also how to give `elevenLabsTranscribe` a timeout: it uses `http.DefaultClient`, which has none of its own. For every SDK call, give the client an HTTP client: `elevenlabsclient.NewClient(option.WithHTTPClient(&http.Client{Timeout: 30 * time.Second}))`. That one fails with an error for which `os.IsTimeout(err)` is true. Both limits include the time spent reading the audio.
