# Ruby

How the calls in [Text to speech](text-to-speech.md) and [Transcription](transcription.md) are written with the ElevenLabs Ruby SDK. Those two pages hold the rules: what each OpenAI setting becomes, voices, formats, and what stays on OpenAI. Read them first; this page only changes how the code is written.

Checked against `elevenlabs-ruby-sdk` 1.0.2. If the installed SDK disagrees with this page, the installed SDK is right.

## Install

```bash
bundle add elevenlabs-ruby-sdk   # adds gem "elevenlabs-ruby-sdk", "~> 1.0" to the Gemfile and installs it
```

- For a script with no Gemfile, don't install the gem on the machine: tell the user the command, `gem install elevenlabs-ruby-sdk`, in the report.
- The gem is `elevenlabs-ruby-sdk`, but the line that loads it is `require "elevenlabs"`, and the constant is `Elevenlabs` with a lowercase `l`. Put the `require` in the file that makes the calls. Bundler's automatic require, which Rails uses, does not load this gem unless the Gemfile line reads `gem "elevenlabs-ruby-sdk", require: "elevenlabs"`.
- It needs Ruby 3.3 or newer. Before you install, read the Ruby the project declares: `.ruby-version`, the `ruby` line in the Gemfile, or `required_ruby_version` in a gemspec. If that is older than 3.3, don't upgrade it and don't install (on a newer Ruby, `bundle add` goes through without a warning): use [HTTP](http.md) for this project instead. An install refused only because this machine's Ruby is older is a different case: add `gem "elevenlabs-ruby-sdk", "~> 1.0"` to the Gemfile yourself and tell the user to run `bundle install`, as Step 3 of the guide says. It also needs `make` and a C compiler, because it installs `websocket-driver`, which compiles a C extension (`build-essential` on Debian and Ubuntu; slim Docker images don't have them).
- Not this SDK: the gems `elevenlabs`, `elevenlabs-ruby`, `elevenlabs-rb`, `elevenlabs_client` and `eleven_rb` are community packages. `elevenlabs` ships its own `lib/elevenlabs.rb` and `Elevenlabs::Client`, so if the Gemfile already has it, tell the user before adding this one.

## Client

```ruby
require "elevenlabs"

elevenlabs = Elevenlabs::Client.new # reads ELEVENLABS_API_KEY now, when the client is created
```

The key is read when `Client.new` runs, not when the file is loaded, and it isn't checked. With no key the client is still created, and the first call fails with a 401 (`Elevenlabs::Errors::UnauthorizedError`). So code that stays on OpenAI keeps working in a process that has no ElevenLabs key. Create one client where the app creates its OpenAI client, and reuse it. Creating it opens no connection. A client created before the app has loaded its env file never gets the key. If the app checked for its key at startup, keep that check, on `ELEVENLABS_API_KEY`.

## Text to speech

`convert` and `stream` take keyword arguments only and return the same thing: an `Enumerator` of binary Strings with one extra method, `read`. **Nothing is sent until it is read**, so an error from ElevenLabs is raised where the audio is read, not where `convert` is called. It can be read once: a second `read` or `each` raises `Elevenlabs::Errors::ApiError`. Keywords are not checked: a misspelled one is sent to the API as an extra field, so copy the names exactly.

### A file, or all the bytes

```ruby
ELEVENLABS_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb" # George, a placeholder: choose your own voice

audio = elevenlabs.text_to_speech.convert(voice_id: ELEVENLABS_VOICE_ID, text: text, model_id: "eleven_v4")
data = audio.read
File.binwrite(path, data)
```

`read` returns the whole clip as one binary String, where the `openai` gem returned a `StringIO` and `ruby-openai` a String. Read before writing: a failed request raises at `read` and leaves no empty file. In a Rails controller, `send_data audio.read, type: "audio/mpeg"`.

### Passed on as it is generated

```ruby
audio = elevenlabs.text_to_speech.stream(voice_id: ELEVENLABS_VOICE_ID, text: text, model_id: "eleven_v4")
audio.peek # sends the request: a failure is raised here, before anything is written
loop { out.write(audio.next) }
```

`out` is anything with `write`: a file, a socket, or `response.stream` in a Rails controller that includes `ActionController::Live`. `peek` is what lets a route still answer with an error. After it, keep reading with `next`: `each` would count as a second read. Where that doesn't matter, `audio.each { |chunk| out.write(chunk) }` does the same, and a Rack or Sinatra app can return `audio` itself as the response body.

### With a setting kept

```ruby
audio = elevenlabs.text_to_speech.convert(
  voice_id: ELEVENLABS_VOICE_ID, text: text, model_id: "eleven_multilingual_v2",
  output_format: "pcm_24000", voice_settings: { speed: 1.1 }
)
pcm = audio.read
```

`output_format` is a plain String with the names in [Formats](text-to-speech.md#formats), such as `"opus_48000_128"` or `"wav_24000"` (`convert` only), so a format the app only knows at run time is passed as it is. The SDK doesn't check it: a name the endpoint doesn't offer comes back as a 422 when the audio is read. `voice_settings` is a Hash; there is no type to build.

## Transcription

### The text

```ruby
result = File.open(path, "rb") do |audio_file|
  elevenlabs.speech_to_text.convert(file: audio_file, model_id: "scribe_v3", tag_audio_events: false)
end
text = result.text
```

`convert` sends the request when it is called and returns the transcript itself, an `Elevenlabs::Types::SpeechToTextChunkResponseModel`: there is no union to narrow in Ruby. `language_code: "en"` and `temperature: 0.2` are two more keywords on the same call.

`file` has to be an object with both `read` and `path`: an open `File`, a `Tempfile`, or a Rails upload (`params[:file]`) as it is. The filename sent is the last part of `path`. A path String, a `Pathname`, bytes or a plain `StringIO` is **not** sent as a file, and the API rejects the call. The `openai` gem took a `Pathname`, bytes or a `StringIO`, so open the file instead, or for bytes already in memory give a `StringIO` a `path` and pass it as `file:`:

```ruby
require "stringio"
audio_file = StringIO.new(data)
audio_file.define_singleton_method(:path) { "audio.mp3" } # the SDK names the file from `path`
```

### Words and times

```ruby
words = result.words.select { |w| w.type == :word }.map { |w| { word: w.text, start: w.start || 0.0, end: w.end_ || 0.0 } }
```

`type` is a Symbol: `:word`, `:spacing` or `:audio_event`. Comparing it with the String `"word"` is always false and silently keeps nothing. The end time is `end_`, because `end` is a Ruby keyword. `start`, `end_` and `speaker_id` can be `nil`. `result.language_code` is a code such as `"eng"`, and `result.audio_duration_secs` is the length in seconds, or `nil`. Where the app read `transcript.segments`, write the function from [Segments](transcription.md#segments) in Ruby with these fields.

### Subtitles

Broken in 1.0.2. Treat a later version as broken too, until this page says otherwise: the call accepts `additional_formats` without an error, which is not a sign that it works. The SDK sends it as Ruby text, not JSON, so the API rejects the call. Leave a call that asks for `srt` or `vtt` on OpenAI and list it, with this as the reason. Don't build subtitles from the words, and don't get around it with a hand-made JSON string or a direct call to the HTTP API.

### Speaker labels

Add `diarize: true` to the call. Each word then carries a `speaker_id` such as `"speaker_0"`: `result.words.select { |w| w.type == :word }.map(&:speaker_id)`.

## Errors, retries and timeouts

| `openai` gem | `ruby-openai` gem | ElevenLabs |
| --- | --- | --- |
| `OpenAI::Errors::APIError` | `Faraday::Error` | `Elevenlabs::Errors::ApiError`: any failed call |
| `OpenAI::Errors::APIStatusError`, with `status` | The same, with `response[:status]` | `Elevenlabs::Errors::ResponseError`, with `code`. `message` is the response body as JSON text; `body` is `nil` except on a 422 |
| `OpenAI::Errors::RateLimitError` | `Faraday::TooManyRequestsError` | `Elevenlabs::Errors::TooManyRequestsError` |
| `OpenAI::Errors::AuthenticationError` | `Faraday::UnauthorizedError` | `Elevenlabs::Errors::UnauthorizedError` |
| `OpenAI::Errors::BadRequestError` | `Faraday::BadRequestError` | `Elevenlabs::Errors::BadRequestError` (400), `Elevenlabs::Errors::UnprocessableEntityError` (422) |
| `OpenAI::Errors::InternalServerError` | `Faraday::ServerError`. It also catches a timeout | `Elevenlabs::Errors::ServerError`: any 5xx (`Elevenlabs::Errors::InternalServerError` is only a 500). Where `ruby-openai`'s was rescued, add `Elevenlabs::Errors::TimeoutError` to the `rescue` |
| `OpenAI::Errors::APITimeoutError` | `Faraday::TimeoutError` | `Elevenlabs::Errors::TimeoutError` |
| `OpenAI::Errors::APIConnectionError`. It also catches a timeout | `Faraday::ConnectionFailed` | `Elevenlabs::Errors::ConnectionError`. It does **not** catch a timeout: where the `openai` gem's was rescued, write `rescue Elevenlabs::Errors::ConnectionError, Elevenlabs::Errors::TimeoutError` to keep catching both |
| `OpenAI::Client.new(timeout: 30)` | `request_timeout: 30` | `Elevenlabs::Client.new(timeout: 30)`. Seconds on all three; the ElevenLabs default is 240 |
| `request_options: { timeout: 30 }` on one call | None | The same: `request_options: { timeout: 30 }` |
| `OpenAI::Client.new(max_retries: 3)` | None | `Elevenlabs::Client.new(max_retries: 3)` |

**Retries carry over** from the `openai` gem: both retry a 408, 429 or 5xx answer twice by default, for text to speech and transcription alike, so drop a `max_retries: 2`. A timeout or a failed connection is not retried. `request_options: { max_retries: 3 }` on one call is ignored: set it on the client. `ruby-openai` never retried, so tell the user that a failed call is now tried up to three times.

```ruby
begin
  audio = elevenlabs.text_to_speech.convert(voice_id: ELEVENLABS_VOICE_ID, text: text, model_id: "eleven_v4")
  data = audio.read # the request is sent here, so the begin has to cover the read, or the loop that reads
rescue Elevenlabs::Errors::TooManyRequestsError
  raise # what the app did for a rate limit
rescue Elevenlabs::Errors::ResponseError => e
  warn "ElevenLabs answered #{e.code}: #{e.message}" # the status, and the response body
  raise
rescue Elevenlabs::Errors::TimeoutError
  raise # what the app did for a timeout
end
```
