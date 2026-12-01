# PHP

How the calls in [Text to speech](text-to-speech.md) and [Transcription](transcription.md) are written with the ElevenLabs PHP SDK. Those two pages hold the rules: what each OpenAI setting becomes, voices, formats, and what stays on OpenAI. Read them first; this page only changes how the code is written.

Checked against `elevenlabs/elevenlabs-php` 1.0.2. If the installed SDK disagrees with this page, the installed SDK is right.

## Install

```bash
composer require elevenlabs/elevenlabs-php --no-interaction
php -r 'require "vendor/autoload.php"; echo get_class(Http\Discovery\Psr18ClientDiscovery::find()), PHP_EOL;'
```

Composer is the only package manager, and the package goes under `require` in `composer.json`. Not this SDK: `ardagnsrn/elevenlabs-laravel`, `webusup/elevenlabs-php-sdk`, `georgehadjisavva/elevenlabs-api-client`, `onramplab/elevenlabs-api-client`, `runapi-ai/elevenlabs`.

The SDK needs PHP 8.1 or later. Go by the PHP the project declares, not this machine's: `require.php` in `composer.json`, and `config.platform.php` if it is set. Where that allows a PHP older than 8.1, such as `^7.4`, `8.0.*` or `^8.0`, don't raise it and don't install: use [HTTP](http.md) for this project instead. (On a machine with PHP 8.1 or later, Composer would install the SDK into a `^8.0` project without a word, and the project would then no longer install on 8.0.) A machine whose own PHP is too old, for a project that only allows 8.1 or later, is a different case: the install is refused, so add the package with `composer require elevenlabs/elevenlabs-php:^1.0 --no-update --no-interaction` and tell the user to run `composer update elevenlabs/elevenlabs-php` where PHP is 8.1 or later.

The second line checks for the one other thing the SDK needs, which the install doesn't bring: an HTTP client in the project (Guzzle, which every Laravel app has, or Symfony HttpClient). If it prints a class name, such as `GuzzleHttp\Client`, there is nothing to add. If it fails with `No PSR-18 clients found`, run `composer require guzzlehttp/guzzle --no-interaction`. Until then `new ElevenLabs()` throws `Http\Discovery\Exception\NotFoundException`. Keep `--no-interaction`: without it, in a terminal, Composer stops and waits for an answer about trusting the `php-http/discovery` plugin.

## Client

```php
use ElevenLabs\ElevenLabs;

$elevenlabs = new ElevenLabs(); // reads ELEVENLABS_API_KEY with getenv()
```

The key is read once, when the client is created, and only with `getenv()`. That misses a key that a `.env` loader put in `$_ENV` alone, as `vlucas/phpdotenv` (`createImmutable`) and Symfony Dotenv do: the client would send no key. So where the app reads `OPENAI_API_KEY` from `$_ENV`, a config file or a container parameter, read `ELEVENLABS_API_KEY` the same way and pass it in: `new ElevenLabs($_ENV['ELEVENLABS_API_KEY'] ?? null)`. Don't pass `getenv('ELEVENLABS_API_KEY')` in: it is `false` when the variable isn't set, a `TypeError` under `strict_types`.

Creating the client with no key is not an error and opens no connection. The first call then throws an `ElevenlabsApiException` with status 401. So create one client where the app creates its OpenAI client, and reuse it: code that stays on OpenAI keeps working in a process with no ElevenLabs key. If the app checked for the key at startup, keep that check, on `ELEVENLABS_API_KEY`.

Copy the names on this page exactly, for two reasons. The client class is named like its namespace: in a file with `use ElevenLabs\ElevenLabs;`, a class written inline as `ElevenLabs\Exceptions\...` resolves to one that doesn't exist, and a `catch` on it silently matches nothing. Give every class its own `use` line. And each request is an object built from an array with camelCase keys: a key it doesn't know, such as `model_id`, is dropped without an error.

## Text to speech

### A file, or all the bytes

```php
use ElevenLabs\TextToSpeech\Requests\BodyTextToSpeechFull;

const ELEVENLABS_VOICE_ID = 'JBFqnCBsd6RMkjVDRZzb'; // George, a placeholder: choose your own voice

$audio = $elevenlabs->textToSpeech->convert(
    ELEVENLABS_VOICE_ID,
    new BodyTextToSpeechFull(['text' => $text, 'modelId' => 'eleven_v4']),
);
file_put_contents($path, $audio->getContents());
```

`convert` returns a PSR-7 stream, not a string. `$audio->getContents()` is every byte as a string, which is what `audio()->speech(...)` returned with `openai-php/client`. It can be read once. The request is sent by `convert` itself, so an error from the API is thrown there, before any audio is read. The audio is then read off the connection, and a connection lost midway is thrown by `getContents()`: keep the call and the read in one `try`, and catch what **A broken read** below says. `getContents()` finishes before `file_put_contents` opens the file, so a failure leaves no empty file behind.

### Passed on as it is generated

```php
use ElevenLabs\TextToSpeech\Requests\StreamTextToSpeechRequest;

$audio = $elevenlabs->textToSpeech->stream(
    ELEVENLABS_VOICE_ID,
    new StreamTextToSpeechRequest(['text' => $text, 'modelId' => 'eleven_v4']),
);
header('Content-Type: audio/mpeg');
while (!$audio->eof()) {
    echo $audio->read(8192);
    flush();
}
```

`stream` takes the same keys in its own class, `StreamTextToSpeechRequest`. A `BodyTextToSpeechFull` there is a `TypeError`. The call comes before `header(...)`: if the API answers with an error, nothing has been sent yet and the route can still answer with one. The loop replaces a `foreach` over `audio()->speechStreamed(...)`. In Laravel or Symfony, make the call first, then put the `while` loop in the callback of a `StreamedResponse` (`response()->stream(...)` in Laravel) that carries the `Content-Type` header. The audio arrives piece by piece with Guzzle and with Symfony HttpClient. The SDK can't ask any other PSR-18 client to stream, or pass it a `timeout`.

### With a setting kept

```php
use ElevenLabs\Types\VoiceSettings;

$request = new BodyTextToSpeechFull([
    'text' => $text,
    'modelId' => 'eleven_multilingual_v2',
    'outputFormat' => 'pcm_24000',
    'voiceSettings' => new VoiceSettings(['speed' => 1.1]),
]);
```

Pass `$request` to `convert` as before. `outputFormat` is a plain string, spelled as in the [formats table](text-to-speech.md#formats): `'pcm_24000'`, `'opus_48000_128'`, `'wav_24000'` (`convert` only). So a format the app only knows at run time is passed as that string, once mapped with the table. The enums in `ElevenLabs\TextToSpeech\Types` just list the same strings: `ConvertTextToSpeechRequestOutputFormat::Pcm24000->value`, and `ConvertTextToSpeechRequestOutputFormat::tryFrom($format)` is `null` for a string `convert` doesn't offer (`StreamTextToSpeechRequestOutputFormat` for `stream`, which has no WAV). An enum case without `->value` is a `TypeError`. So is a string for `speed`, which takes a float, and an array for `voiceSettings`.

## Transcription

### The text

```php
use ElevenLabs\SpeechToText\Requests\BodySpeechToTextV1SpeechToTextPost;
use ElevenLabs\Types\SpeechToTextChunkResponseModel;
use ElevenLabs\Utils\File;

$result = $elevenlabs->speechToText->convert(new BodySpeechToTextV1SpeechToTextPost([
    'file' => File::createFromFilepath($path),
    'modelId' => 'scribe_v3',
    'tagAudioEvents' => false,
]));
if (!$result instanceof SpeechToTextChunkResponseModel) {
    throw new \RuntimeException('Expected one transcript');
}
$text = $result->text;
```

`convert` returns a union: the transcript, the reply to a multichannel or webhook request, or `null`. Narrow it once with `instanceof`, where the call is made. The request is sent by the call, and an error from the API is thrown there. Other settings go in the same array: `'languageCode' => 'en'`, `'temperature' => 0.2`.

`file` must be a `File`. The `fopen()` resource that `openai-php/client` took is a `TypeError` here. For an upload, pass its temporary path and then the name the user gave it: `File::createFromFilepath($tmpPath, $originalName)`. For bytes in memory: `File::createFromString($bytes, 'audio.mp3')`. With `null` for the name the API answers 400. For an open resource: `File::createFromString(stream_get_contents($handle), 'audio.mp3')`.

### Words and times

```php
$words = [];
foreach ($result->words as $w) {
    if ($w->type === 'word') {
        $words[] = ['word' => $w->text, 'start' => $w->start ?? 0.0, 'end' => $w->end ?? 0.0];
    }
}
```

Each entry has `text`, `type` (a string: `'word'`, `'spacing'` or `'audio_event'`), `start`, `end` and `speakerId`. The last three can be `null`. The language code is `$result->languageCode` (`'eng'`). The duration is `$result->audioDurationSecs`, in seconds, and can be `null`. Where the app read `segments`, write the function from [Segments](transcription.md#segments) in PHP with these fields.

### Subtitles

Add one key to the request array: `'additionalFormats' => [ExportOptions::srt(new SrtExportOptions(['format' => 'srt']))]`, with a `use` line for `ElevenLabs\Types\ExportOptions` and one for `ElevenLabs\Types\SrtExportOptions`. The inner `'format' => 'srt'` is required. After narrowing, the SRT is `$result->additionalFormats[0]->content ?? ''`. Where the app asked for `vtt`, convert it: `"WEBVTT\n\n" . preg_replace('/(\d{2}:\d{2}:\d{2}),(\d{3})/', '$1.$2', $srt)`.

### Speaker labels

Add `'diarize' => true` to the request array. Each word's `$w->speakerId` is then `'speaker_0'`, `'speaker_1'` and so on.

## Errors, retries and timeouts

```php
use ElevenLabs\Exceptions\ElevenlabsApiException;
use ElevenLabs\Exceptions\ElevenlabsException;

try {
    $audio = $elevenlabs->textToSpeech->convert(ELEVENLABS_VOICE_ID, $request, ['timeout' => 30.0]);
    $data = $audio->getContents();
} catch (ElevenlabsException | \RuntimeException $e) {
    $status = $e instanceof ElevenlabsApiException ? $e->getStatusCode() : 0;
    // 429: do what the app did when it was rate limited. 0: no answer, a timeout or a connection failure.
    throw $e;
}
```

**Errors.** Everything the SDK throws for a failed call is an `ElevenlabsException` (lowercase `l`). When the API answered with an error status, it is the subclass `ElevenlabsApiException`, with `getStatusCode()`, `getBody()` (the raw body, a string) and `getDecodedBody()` (an array). That covers `ErrorException`, `RateLimitException` (status 429) and `ServerException` from `openai-php/client`. Its `TransporterException` is the status 0 case.

**A broken read.** One failure is not always the SDK's. When the connection breaks while the audio is being read, `getContents()` and `read()` throw an `ElevenlabsException` with Guzzle, but PHP's own `\RuntimeException` with Symfony HttpClient, and a `catch (ElevenlabsException $e)` alone lets that one through. So a `catch` the app had around the OpenAI call must still cover the read. Keep a broad one, such as `catch (Exception $e)`, as it is: don't narrow it to the SDK's types. Where the app caught OpenAI's exception types, catch both, as above, and keep the backslash on `\RuntimeException`.

**Timeouts.** In seconds, 240 by default. On the client: `new ElevenLabs(options: ['timeout' => 30.0, 'maxRetries' => 0])`. On one call: the last argument, as above (the second one of `speechToText->convert`). Don't catch a timeout by type. Before the response starts, it is a `TimeoutException` (an `ElevenlabsApiException` with status 0) only for a transcription sent through Guzzle. Everywhere else it is a plain `ElevenlabsException`, the same as a refused connection. Once the audio is being read, a timeout is a broken read, as above.

**Retries.** `openai-php/client` doesn't retry. The ElevenLabs SDK does: a call that gets a 408, a 429, a 5xx, a timeout or no connection is sent twice more, after about one second and then two, for text to speech and transcription alike. The timeout applies to each attempt. Leave that default and tell the user that failed calls are now retried. Where the app has its own retry loop around the call, pass `'maxRetries' => 0` so the attempts don't multiply.
