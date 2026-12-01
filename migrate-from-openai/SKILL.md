---
name: migrate-from-openai
description: Move a project's OpenAI speech code to ElevenLabs, in any language. Use when the user wants to migrate, switch, port or replace OpenAI text to speech (`audio.speech`, `/v1/audio/speech`, `tts-1`, `tts-1-hd`, `gpt-4o-mini-tts`) or OpenAI transcription (`audio.transcriptions`, `/v1/audio/transcriptions`, `whisper-1`, `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`, `gpt-4o-transcribe-diarize`), or asks what to do about OpenAI retiring those models in 2027. Finds every OpenAI speech call, converts the ones with a clear ElevenLabs match to the ElevenLabs SDK for the project's language (the HTTP API where there is none), leaves chat, embeddings and images on OpenAI, and reports what it left alone. Not for OpenAI chat, embeddings or image calls, for upgrading the openai package, or for changing voices or models in code that already uses ElevenLabs. Not for a voice app on OpenAI's Realtime API (use realtime), and not for adding ElevenLabs to a project that has no OpenAI speech code (use onboarding).
license: MIT
compatibility: Uses the ElevenLabs SDK in Python, JavaScript/TypeScript, Go, Java and Kotlin, C#, PHP, Ruby and Rust, and the ElevenLabs HTTP API in any other language. Requires internet access to install the SDK. The converted code reads ELEVENLABS_API_KEY; the last step offers to set one up.
---

# Migrate from OpenAI speech to ElevenLabs

OpenAI is retiring its speech models: text to speech on January 6, 2027, Realtime voice on January 20, and transcription on February 26. This guide moves a project's OpenAI text to speech and transcription calls to ElevenLabs: to the ElevenLabs SDK where the project's language has one, and to the ElevenLabs HTTP API where it doesn't.

ElevenLabs has no OpenAI-compatible speech endpoint, so this is a port, not a URL change: a different SDK, different calls, and different code wherever the app reads the result. Follow the steps in order. Everything else in the project (chat, embeddings, images, moderation) stays on OpenAI.

## What moves

| OpenAI | What to do |
| --- | --- |
| Text to speech: `audio.speech.create`, `POST /v1/audio/speech` | Convert. See [Text to speech](references/text-to-speech.md). |
| Transcription of a file: `audio.transcriptions.create`, `POST /v1/audio/transcriptions` | Convert. See [Transcription](references/transcription.md). |
| Realtime voice: `@openai/agents-realtime`, `/v1/realtime`, `gpt-realtime*`, `gpt-4o-realtime*` | Move it with the `realtime` skill, which sits next to this one (`../realtime/SKILL.md`): follow that skill for it after Step 4, then carry on here from Step 5. It covers a browser app whose code is in this project. Leave and list anything else, including one side on its own, such as a route that only mints the credential for an app kept elsewhere: moving one side would break the other. |
| Live transcription (`/v1/realtime` transcription sessions, `stream=True` on a transcription) | Leave it and list it. |
| Audio translation (`audio.translations`), `gpt-audio*` in chat, custom voices | Leave it and list it. ElevenLabs has no direct match. |

## Rules

- **Never guess.** Every OpenAI setting has a written rule in the references: it becomes an ElevenLabs setting, it is dropped and the user is told, or the whole call stays on OpenAI and is listed. A setting the references don't mention is in the last group.
- **Keep the app's own shape.** The app's functions, routes and components keep their names, inputs and outputs. Change what happens inside them, so nothing that calls them has to change.
- **Only speech moves.** Don't touch other OpenAI calls, and don't remove the `openai` package or `OPENAI_API_KEY` while anything still uses them.
- **The key.** The converted code reads `ELEVENLABS_API_KEY` from the environment. Never ask for a key in chat, never accept one pasted there, never put one in code or in anything that runs in a browser or ships in a mobile app, and never open, print or `cat` an env file.
- **Don't run the app or make speech** to try the result. The last step offers a test, and it asks the user first.
- **No `onboard` command before the user says yes** in Step 7. Not `onboard check` either, not even to see whether a key is there.

## Step 1: List every OpenAI speech call

Before changing anything, find them all:

```bash
grep -rnE \
  -e "audio\.speech|audio\.transcriptions|audio\.translations|audio/speech|audio/transcriptions|audio/translations|tts-1|gpt-4o-mini-tts|whisper-1|gpt-4o(-mini)?-transcribe|gpt-audio|gpt-realtime|gpt-4o(-mini)?-realtime|v1/realtime|agents-realtime|experimental_(generateSpeech|transcribe)|OpenAIWhisper|OPENAI_API_KEY|OPENAI_BASE_URL" \
  -e "[Aa]udio\(\)|Audio\.(Speech|Transcriptions|Translations)|audio\.(transcribe|translate)|[Cc]reate_?([Ss]peech|[Tt]ranscription|[Tt]ranslation)|audio_(speech|transcription|translation)|AudioClient|GenerateSpeech|TranscribeAudio|TranslateAudio|SpeechModel|AudioModel|TTSModel|Whisper1|OPENAI_ACCESS_TOKEN|OPENAI_API_BASE|OPENAI_HOST" \
  --include='*.py' --include='*.ipynb' --include='*.ts' --include='*.tsx' --include='*.mts' --include='*.cts' --include='*.js' --include='*.jsx' --include='*.mjs' --include='*.cjs' --include='*.vue' --include='*.svelte' --include='*.astro' \
  --include='*.go' --include='*.rb' --include='*.rake' --include='*.ru' --include='*.erb' --include='*.java' --include='*.kt' --include='*.kts' --include='*.scala' --include='*.cs' --include='*.fs' --include='*.vb' --include='*.php' --include='*.rs' \
  --include='*.swift' --include='*.dart' --include='*.ex' --include='*.exs' --include='*.sh' --include='*.c' --include='*.cc' --include='*.cpp' --include='*.h' --include='*.lua' --include='*.pl' --include='*.r' --include='*.jl' --include='*.clj' \
  --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=venv --exclude-dir=vendor --exclude-dir=target --exclude-dir=obj --exclude-dir=dist --exclude-dir=build --exclude-dir=.next --exclude-dir=.git .
```

The first pattern is OpenAI's own names, and the second is how client libraries in other languages spell the calls. If the project's source files have an extension that isn't listed, add it. The model is often a variable or a setting, so also read how each OpenAI client in the project is created and used. For each speech call, write down:

- the file and line, and which API it is
- which client it is called on, and how that client is created
- every setting it passes, and where each value comes from
- how the app uses the result afterwards: saved to a file, returned from a route, streamed, parsed for timestamps
- its error handling, retries and timeouts

## Step 2: Decide what moves

Go through the list. A call moves only when all of these hold:

1. **It calls OpenAI itself.** A client created with another address (`base_url`, `baseURL`, `WithBaseURL`, `withBaseUri`, `uri_base`, `Endpoint`, `with_api_base`) or as an Azure client (`AzureOpenAI`, `AzureOpenAIClient`, `DefaultAzureConfig`) talks to something else. Leave it and list it, and say what it points at: another provider (Azure, Groq, a local server) isn't retiring these models, but a gateway that forwards to OpenAI is still affected, and that is the user's call. `OPENAI_BASE_URL` does the same from the environment. You can't read env files, so if nothing you can read sets it, say in the report that you assumed it isn't set.
2. **It calls OpenAI through an OpenAI client, or over HTTP itself.** An OpenAI client is a library whose whole job is OpenAI's API: the official SDK, or a community one such as `go-openai`, `openai-php/client`, `ruby-openai` or `async-openai`. Its speech calls pass the same settings under that library's names. A call made through a library that sits on top of several providers (Vercel AI SDK, LangChain, LlamaIndex, LiveKit, Pipecat, Spring AI, Semantic Kernel) moves by changing that library's provider, which this guide doesn't cover. Leave it and list it.
3. **The table above says to convert it**, and every setting it passes has a rule that isn't "leave the call".

If nothing moves, change nothing: report why ([Step 6](#step-6-report)) and stop there, without the offer in Step 7.

## Step 3: Install the ElevenLabs SDK

Go by the language of the file each call is in:

| Language | ElevenLabs SDK | Install, and how the calls are written |
| --- | --- | --- |
| Python | `elevenlabs` | `.venv/bin/pip install elevenlabs`, `uv add elevenlabs`, `poetry add elevenlabs`. The references in Step 4 |
| JavaScript, TypeScript | `@elevenlabs/elevenlabs-js` | `npm install`, `pnpm add`, `yarn add`, `bun add`. The references in Step 4 |
| Go | `github.com/elevenlabs/elevenlabs-go` | [Go](references/go.md). Transcription goes over HTTP with the function on that page: this SDK can't upload audio yet |
| Java, Kotlin | `io.elevenlabs:elevenlabs-java` | [Java](references/java.md) |
| C#, .NET | `ElevenLabs.Net` | [C# and .NET](references/dotnet.md) |
| PHP | `elevenlabs/elevenlabs-php` | [PHP](references/php.md) |
| Ruby | `elevenlabs-ruby-sdk` | [Ruby](references/ruby.md) |
| Rust | `elevenlabs-rust-sdk` | [Rust](references/rust.md) |
| Any other | None | No ElevenLabs package. [HTTP](references/http.md): the calls go straight to the ElevenLabs API |

For Go, Java, C#, PHP, Ruby and Rust, read the page's Install section before you install: it has the exact command, what else the SDK needs, and the versions it runs on. In those six languages, if the lowest version of the language the project declares it runs on is older than the SDK needs (its page says which version that is), don't upgrade it: treat the project as one with no SDK, use [HTTP](references/http.md) for it, and say so in the report. A toolchain on this machine that is too old is not the project's version: then add the SDK to the project's dependencies and give the user the install command, as below.

Use the package named here and no other. Packages with similar names, such as the `elevenlabs` npm package, are outdated or aren't ElevenLabs'.

Install it now, into the environment the project runs in: its virtual environment (such as `.venv`) or its package manager's, the one its lockfile belongs to. Add it wherever the project lists `openai`. Step 5's type check can only see the new calls once it is installed. This is the project's own dependency, so it goes in the project, not in a temp folder. Only when there is no environment to install into, add it to the project's dependencies and give the user the exact install command in the report.

Create the client in the file that makes the speech calls. In a language with a page of its own, create it the way that page shows.

In Python, create one client and reuse it. Pass the key as shown: `ElevenLabs()` on its own reads `ELEVENLABS_API_KEY` when the SDK is imported, so an app that loads its env file after its imports would send no key. The Python client doesn't check for the key until a call is made.

```python
import os

from elevenlabs import ElevenLabs  # AsyncElevenLabs where the app used AsyncOpenAI

elevenlabs = ElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))
```

In JavaScript/TypeScript, create the client inside each function that makes a speech call, never at the top of a file. `new ElevenLabsClient()` throws when `ELEVENLABS_API_KEY` isn't set, so at the top of a file it would stop that file, and every file that imports it, from loading, chat and embeddings included. Creating it is cheap: it opens no connection.

```typescript
import { ElevenLabsClient } from "@elevenlabs/elevenlabs-js";

async function speak(text: string) {
  const elevenlabs = new ElevenLabsClient(); // reads ELEVENLABS_API_KEY
  // the speech call, as the references show
}
```

Where the project lists the variables it needs (`.env.example`, a README, a config schema, deployment files), add `ELEVENLABS_API_KEY` the way `OPENAI_API_KEY` is listed, with no value.

Leave a call made from browser or mobile app code and list it: the key can't ship to a user's device, and moving the call to a server is a change for the user to make.

## Step 4: Convert each call

Read the reference for each API before writing its code, and write the code the way it shows:

- [Text to speech](references/text-to-speech.md): the settings, voices, formats, streaming, and how the audio comes back.
- [Transcription](references/transcription.md): the settings, timestamps, speaker labels, subtitles, and how the transcript comes back.

Both hold the rules for every language, and the code for Python and JavaScript/TypeScript: async clients, direct HTTP calls, errors, retries and timeouts. In any other language, read the page Step 3 names for it as well, and write the calls the way that page shows. Those SDKs are new, so write only what the page shows: where it says the SDK can't make a call yet, do what it says for that call. Where a function took the OpenAI client as an argument only to make the speech call, that argument has no use left: give the function the ElevenLabs client in its place, or drop the argument if the new call needs no client, and say which in the report. Use only SDK names that a page shows or that you have read in the installed SDK: don't make a class or method name up from the API's field names. Change the tests and mocks that cover a converted call too, so they describe the new call.

## Step 5: Check your work

1. Run the project's type check or build, and its linter if it has one (`tsc --noEmit`, `mypy`, `pyright`, `ruff`, `go build ./...`, `mvn compile`, `dotnet build`, `cargo check`). The check has to see the SDK: if Step 3's install didn't land in the environment it runs in, do that now. Fix what your change caused. Where the language has no type check (PHP, Ruby), run its syntax check on each file you changed (`php -l`, `ruby -c`) and read each new call against the language's page once more.
2. Run the project's unit tests if they run without calling OpenAI or ElevenLabs. Don't start the app.
3. If the type check flags an ElevenLabs call, read that call in the installed SDK (`node_modules/@elevenlabs/elevenlabs-js`, the `elevenlabs` package in the environment, or wherever the language keeps its packages) and follow it: the installed version wins over this guide.
4. Run the search from Step 1 again. Every OpenAI speech call still there must be on your list of calls that stay. No output means none are left; `grep` exits with 1 then, which is not a failure.

## Step 6: Report

Tell the user, briefly and with file and line:

- **Moved:** each call, and what it uses now (model, output format).
- **Dropped:** each setting that has no ElevenLabs match and what changes because of it, such as tone `instructions`.
- **Changed:** how often a failed call is retried, and its timeout, wherever either now differs from the old client. The reference for the language says what differs.
- **Still on OpenAI:** each call that stays, why, and the date OpenAI retires it.
- **For you to do:**
  - Pick voices. Every converted call uses one placeholder voice, George. There is no like-for-like match for OpenAI's voices, so choose your own at https://elevenlabs.io/app/voice-library and replace the placeholder ID.
  - Set `ELEVENLABS_API_KEY` wherever the app runs: your machine, CI and production.
  - Anything else that came up, such as a subtitle format to check or a package to install.

## Step 7: Offer to set up the key

Only when at least one call moved: end that same message with this question, word for word, and end your turn:

> Want me to set up an ElevenLabs API key for this project and check it works? If it doesn't have one yet, I'll open a page in your browser for you to approve.

**If they say no,** you're done. Run nothing.

**If they say yes,** run the key command from the folder of the app that uses the key. If you got this guide from `migrate openai`, the key command is the `run` in its reply, exactly as printed there. Only if you didn't, it is:

```bash
npx -y @elevenlabs/cli@latest onboard init
```

With no key in the project, the command opens the ElevenLabs approval page in the user's browser and waits up to five minutes. Tell the user before you run it, keep it running until it finishes, and don't end your turn while it waits. It prints one line of JSON, with a `next` and an `instruction`. That reply is onboarding's, written for a project that has nothing built yet, so read it with this in mind:

- **When `next` is `integrate`, the key is in place.** Tell the user the reply's `say`. Then stop following its `instruction`, and never ask its `details.question`: it tells you to build what the user asked for and to ask what that is, but the migration is what the user asked for, and it is done. Don't ask what to build, don't download the skills again, and write no new feature. Do these two things and nothing else:
  1. Make sure the app loads the key, as the reply's `details.load_key` describes: find what loads the env file the key is in when the app starts. If the app got `OPENAI_API_KEY` from that same file, it already does. If not, load it the way the reply says, without replacing a variable that is already set. If that changed any code or added a package, run Step 5's checks again and fix what they find before going on.
  2. Run the reply's `run`, and follow what that prints. It offers a test request; make it only if the user says yes.
- **For any other `next`,** do what the reply's `instruction` says.
