# Social Toolkit

Transcripts, downloads, analytics and full written video descriptions for YouTube, TikTok, Instagram, Reddit
and Facebook, all in one place. It runs on your own computer and opens in your web browser. No account and no
subscription. Everything is free except written video descriptions, which use an AI you pick (some are paid per use,
one runs free on your own computer).

| What you want | Where |
|---|---|
| Transcript of a YouTube, TikTok, Instagram, Facebook or X video | **Transcripts** tab |
| A Reddit post as text, with its top comments (or the transcript, if it's a video) | **Transcripts** tab |
| Transcript of a video or audio file on your computer | **Transcripts** tab |
| Every transcript and description you made before, searchable | **Earlier transcripts** and **Earlier descriptions**, under the results |
| Everything in a video written out with timestamps: each shot, the people, items, on-screen text, editing and what's said | **Describe video** tab |
| Download videos (or just the audio) from YouTube, TikTok, Instagram, Reddit, Facebook, X and 1,000+ other sites | **Download** tab |
| Numbers for one video or post: views, likes, comments, shares, saves | **Analytics** tab |
| Every post on a channel, profile or subreddit compared, with outliers highlighted | **Analytics** tab |
| Ask Claude for transcripts, downloads and channel numbers right in a chat | **Settings → Use Social Toolkit in Claude** |
| YouTube captions through your NexLev account when YouTube blocks the app | **Settings → NexLev** |

---

## 1. Start it

You need **Python 3.11 or newer**; 3.14 or 3.13 is recommended. The free AI transcriber, the on-screen text
reader and the sound labels in Describe video don't work with Python 3.15 or newer yet (nor with 3.14 on an older
Mac with an Intel processor). You can have 3.14 and 3.15 side by side: the Start file picks 3.14 by itself.
If the app was set up with a Python that's too new, install 3.14 (3.13 on an Intel Mac), close the black window
and start the app again with the Start file: it switches over to that Python by itself and installs the missing
parts (a few minutes).
The first start takes a few minutes because it installs what the app needs (about 700 MB on disk, half of it for the free AI transcriber, plus about 190 MB for the on-screen text reader). After that it starts in seconds.

### Windows

1. Install Python 3.14 from [python.org/downloads](https://www.python.org/downloads/). If the big download button
   offers 3.15 or newer, scroll down to *Looking for a specific release?* and pick the newest 3.14 instead.
   On the first screen of the installer, tick **"Add python.exe to PATH"**.
2. Unzip the `social-toolkit` folder to a permanent place that OneDrive doesn't sync, for example
   `C:\social-toolkit` (the app installs about 700 MB of files inside this folder).
3. Double-click **`Start-Windows.bat`** inside the unzipped folder (not inside the zip).
   If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.

### Mac

1. Install Python 3.14 from [python.org/downloads](https://www.python.org/downloads/) (or `brew install python@3.14`).
   If the big download button offers 3.15 or newer, scroll down to *Looking for a specific release?* and pick
   the newest 3.14 instead. On an older Mac with an Intel processor, use 3.13 (`brew install python@3.13`).
2. Move the `social-toolkit` folder to your home folder (not Desktop or Documents if they sync to iCloud:
   the app installs about 700 MB of files inside this folder).
3. Right-click **`Start-Mac.command`** and choose **Open**, then **Open** again.
   (A plain double-click works from then on. If macOS still refuses, open
   **System Settings → Privacy & Security** and click **Open Anyway**.)

### Linux

```bash
./start.sh
```

A black window opens and shows progress, then your browser opens the app at an address like
`http://127.0.0.1:8765`. **Keep the black window open while you use the app**; close it to quit.

The button at the top right of the app says **Ready** when everything works. When something needs fixing, it
says what, followed by **How to fix**: click it and Settings opens at the fix. If you closed the black window, it
says **App stopped**: start the app again with the Start file, then reload the page.

---

## 2. Use it

You can paste many links at once (one per line) in the Transcripts and Download tabs.
Jobs run in the background, so you can switch tabs while they work.
In Transcripts, Describe video, Download and Analytics, **Ctrl+Enter** (**⌘+Enter** on a Mac) starts, just like the main button.

### Transcripts

- **YouTube** uses the video's captions, so it's instant. If a video has none, the audio is transcribed with AI.
- **TikTok, Instagram, Facebook, X** use the platform's captions when there are any, otherwise the audio is
  transcribed with AI (see *AI transcription* below).
- **Reddit** gives you the post's title, text and its top comments (choose how many). Video posts are transcribed.
  Reddit now only answers apps it recognises: if it refuses, open Reddit in Firefox (logging in helps most),
  then pick Firefox under *Use my browser login* in Settings.
- Each result shows the word count, length and speaking speed (words per minute), and about how long it takes
  to read aloud at a usual voice-over pace.
- **Copy**, or save as **.txt** or **.srt** (subtitles).
- **Times** sets what the text shows, and what **Copy**, **.txt** and **Copy all** give you: *None* (just the
  words), *Paragraphs* (each paragraph with the time it starts, like *[1:05]*) or *Every line* (each caption line
  with its time). A long transcript shows its start first: **Show all** shows the rest.
- **Hook**: the words said in the first 15, 30 or 60 seconds (pick one) are shaded, with how many words they
  are. **Copy hook** copies them. **Copy all hooks**, above the results, copies the hook of every finished
  transcript, each under its title and link, ready to compare.
- **Select some words** in a transcript to see, at the bottom of the window, how many words they are and how
  long they take to say.
- **Redo with AI**: YouTube's automatic captions often have almost no full stops. Those transcripts get a note
  with a button that transcribes the audio again with AI, which writes proper sentences.
- **Translate if it's in another language**: YouTube captions can be translated to the language you pick.
  AI transcripts can only be translated to English.
- **Always use AI** ignores the platform's captions (useful when auto-captions are poor).
- **Files from your computer**: click **Choose audio or video files** or drag them onto the box. They're
  transcribed with AI.
- **What next**: a finished transcript has **Describe** (adds the video to the Describe video tab), **Download**
  (starts at once) and **Channel numbers** (**Profile numbers** on TikTok and Instagram), which opens the
  channel in Analytics with every video and its outliers.
- **From Analytics**: transcripts you start there show how the video did, like *7.7× the median* on the card,
  and the .txt file has a line like *293,424 views · 7.7× the channel's median · Sep 7, 2026* near the top,
  under the title, the link and the video's details.
- Pasted a channel or profile link by mistake? Its card offers **Open in Analytics**.
- **Every transcript is kept.** Each finished transcript is saved in `Downloads/Social Toolkit/Transcripts` (in
  your own download folder, if you changed it in Settings) as two files named after the channel, the title and
  the video's id, for example `Curious Nature - Why bees build hexagons [dQw4w9WgXcQ].txt`: the **.txt** has the
  title, the link, the video's details and the transcript in paragraphs (without times, and without how the video
  did in Analytics), and the **.json** has everything the app needs to show it again, times included. Files from
  your computer are saved under their own name, and the same video again gets *(2)* after its name. The card says
  **Saved in Transcripts** and has **Show in folder**. If the copy can't be saved (a full disk, say), the card says
  so, and you can still copy the transcript or press .txt.
- **Earlier transcripts**, under the results, lists every saved transcript, newest first, also after the app was
  closed. Type in its search box to find a title, a channel or anything that was said: it lists the transcripts
  that have every word you type, in any order (*bees hexagons* finds *Why bees build hexagons*). **Open** shows the
  transcript again as a card, and **Show in folder** shows its file. Transcripts saved in a download folder you
  used before are listed too.

### Describe video

Paste up to 10 links, or choose (or drag in) video files from your computer, then press **Describe**.
Videos sent here from another tab (**Describe selected** in Analytics, **Describe** on a transcript or a
download) are added to the box, and nothing starts until you press **Describe**: check the AI and the detail
first, since a description can cost money. A finished description of a link also has
**Download** and **Channel numbers** (**Profile numbers** on TikTok and Instagram) buttons.
You get the whole video written out as a timeline of moments. Each moment has its start and end time and:

| | |
|---|---|
| **Shot** | close-up, wide, screen recording, stock footage, animation… and camera movement |
| **What happens** | the action, step by step |
| **People** | how each person looks: face, hair, clothes, expression, body language. The same person keeps the same label (Person A, Person B…) through the video. The AI never guesses who someone is from their face: a name is only used when it's shown on screen or said. |
| **Items** | objects, products, places, logos, graphics |
| **On-screen text** | every caption, title and sign, copied word for word |
| **Editing** | cuts, transitions, zooms, effects, caption style |
| **Sound** | music, sound effects, silences and sudden loud sounds during that moment |
| **Said** | the transcript lines spoken during that moment |

On top there is a summary: what the video is about, the hook (first seconds), the people, the settings,
the items and products, the sound, the visual style and the key moments (click one to jump to it in the
timeline). Below it: the **pacing** (cuts per minute, the longest shots), **B-roll and stock footage ideas**
with search words, a **Sounds** timeline and the **On-screen text** word for word. Each moment shows the frames
the AI looked at (click to see them full size), has its own **Copy** button, and the timeline can be searched.

Everything is also saved in `Downloads/Social Toolkit/Video descriptions/<video title>/`: `description.txt`,
`description.md`, `description.srt` (the descriptions as subtitles, handy in an editor), `shot list.csv`
(one row per moment, opens in Excel or Google Sheets), `A-V script.html` (a two-column script: what's seen
next to what's heard), `description.json` and a `frames` folder with every frame, named by its time. The
shot list and the A/V script also have download buttons on the result, and **Copy A/V table** copies the A/V
script as a table you can paste into Google Docs or Word. The **Transcript** part of a description has its word
count and copies what's said, with or without times. **Copy all** and **Download all (.txt)**, above the results,
copy or save every finished description at once.

**Earlier descriptions**, under the results, lists the descriptions saved there, newest first, with the AI that
wrote each one and what it cost. Search it by title, channel, what's said or the summary, with words in any
order. **Open** shows the description again, and **Show in folder** shows its files.

- **Detail**: *Standard* looks at a frame every 2 seconds plus every cut (up to 150 frames, so long videos are
  spread out). *High* is every second (up to 300), *Maximum* every half second (up to 600). More detail means
  more precise timestamps, a higher cost and a longer wait.
- **AI**: which AI writes the descriptions (set the default and the keys in Settings, see below).
  *No AI* gives you the frames on a timeline with the transcript, for free.
- **Write in**: the language of the descriptions (any language, e.g. *Spanish*). On-screen text and speech are
  kept in their original language.
- **On-screen text** is also read word for word by a text reader on this computer (OCR), which passes it to
  the AI with each frame, so prices, numbers, names and @handles come out exactly as written. With *No AI* it
  fills in the on-screen text itself. Every description also lists the text on a timeline ("On-screen text").
  It reads English and other languages written with the Latin alphabet best; for other scripts the AI reads
  the text by itself.
- **Sound**: a small sound recognizer on this computer listens to the whole video and marks music, sound
  effects, silences and sudden loud sounds with their times (the first time, it downloads about 48 MB). The AI
  gets that list with each part of the video. **Gemini** also hears the sound itself (you can turn that off in
  Settings); Claude, OpenAI and Ollama see frames and read the transcript and the sound list.

### Download

- **Best MP4** works on every phone, computer and editing app. **Maximum quality** can be 4K but may
  use formats some older editors can't open.
- **Audio only** saves an MP3 or M4A.
- Tick **Allow whole playlists / profiles** to download several videos from a playlist, channel or
  TikTok profile link.
- Files go to `Downloads/Social Toolkit` unless you change it in Settings.
- A finished video has **Get transcript** and **Describe** buttons.

### Analytics

Paste either:

- **A video or post link** to see its views, likes, comments, shares and saves (whatever the platform shows),
  with **Get transcript**, **Describe** and **Download** buttons.
- **A channel, profile or subreddit link** to compare its posts:
  followers, average and median views, average engagement, posts per week, and **outliers**
  (posts with at least twice the median views). The chart shows every post from oldest to newest;
  outliers are in blue, and the three biggest have a label over their bar: how many times the median they got
  (*7.7×*). Hover or use the arrow keys to read each bar, click to open the post.

Under the box the app says which site the link is from (*YouTube link*) and shows only that site's options:
the **YouTube tab** and **Deep scan** for YouTube (Deep scan opens each video, up to 100, for exact likes,
comments and dates; slower), **Top/Hot/New** and the time range for Reddit.

The **Outliers** tile comes first. **Select them** ticks the outliers in the table, ready for the buttons below.

The table under the chart can be sorted by any column; **vs. median** (how many times the median a post got)
comes right after the date. Tick posts (or click **Select outliers**), then, up to 50 at a time:

- **Transcribe 9 selected** starts their transcripts in the Transcripts tab, each with how the post did
  (*7.7× the median*). Handy for studying what made a video take off. For Reddit text posts the button is
  **Get 9 selected posts as text**.
- **Describe 9 selected** adds the videos to the Describe video tab (up to 10; posts that aren't videos are
  left out). Check the AI and the detail there, then press **Describe**.
- **Download 9 selected** starts the downloads in the Download tab.
- **Copy titles** copies the ticked posts (all of them when none is ticked), one a line: the title, its views,
  how many times the median it got, the date and the link. Paste it into a doc or a sheet.
- **CSV** opens in Excel or Google Sheets; **JSON** has every number the app collected.

**NexLev numbers** (YouTube channels, with NexLev connected in Settings, see *Connect NexLev* below): NexLev's
estimates for the channel, shown under the tiles and marked *NexLev estimate*: monthly revenue from YouTube ads,
RPM (earned per 1,000 views), its outlier score, whether it's monetized, uploads a month, average video length,
country, categories and how old the channel is. Each press of the button uses one NexLev channel lookup (Free
accounts get 2 a day); the app never asks by itself. The numbers stay with the analysis, also after a reload,
and go into its JSON file.

What each platform gives you:

| Platform | Channel / profile | Notes |
|---|---|---|
| YouTube | Subscribers, total views; views of each video (Videos, Shorts or Live tab) | Likes and comments need **Deep scan** (slower) or a free **YouTube API key** (fast and exact). Without either, upload dates are approximate. |
| TikTok | Followers, total likes, video count; views, likes, comments, shares and saves of each video | TikTok sometimes blocks the video list. Try again later, or use your browser login. |
| Instagram | Followers, post count; likes, comments and plays of each post | Without login, Instagram only shows the latest 12 posts. Log in (Settings) to scan more. |
| Reddit | Subreddit members and how many are online; upvotes, comments and upvote ratio per post; the best hours to post | Pick **Top/Hot/New** and the time range. Reddit user profiles work too. |
| Facebook | Single videos and reels only | Facebook pages and profiles can't be analyzed (Facebook hides them from tools like this). |

---

## 3. Settings

Changes are saved as you make them (there's no Save button), only on this computer, in the app's `data` folder.

**What's set up**, at the top, shows at a glance what works and what still needs you: transcripts, Describe
video, Instagram, Facebook and Reddit, exact YouTube channel numbers, NexLev and the Claude app. A problem comes
first, with its fix. Each line has a button that takes you to the right setting.

**Keys.** Each key box has a link to the page where you make the key. A key is saved as soon as you paste it,
and then checked: **Check key** asks the company whether the key works (this costs nothing) and says what to do
if it doesn't. **Remove key** deletes the saved key.

**Describe video** (the Describe tab). Pick the AI that writes the descriptions. Only the frames and the
transcript of the video you're describing are sent, and only to the AI you pick.

| AI | Cost | Setup |
|---|---|---|
| **Claude** (recommended) | Paid per use. With Claude Opus 5.5 at *Standard* detail, roughly $0.30 for a 1-minute Short and about $1 for a 10-minute video. *Sonnet* costs about half, *Haiku* much less. The exact cost is shown after each video. | Sign in once with Anthropic's `ant auth login` tool, or paste an API key from [platform.claude.com](https://platform.claude.com/settings/keys) (this needs a Console account with credit; it's separate from a claude.ai subscription). |
| **Gemini** | Free tier with a limit per minute (the app waits and carries on when asked to slow down), or paid. The only one that also hears the sound (*Let Gemini listen to the sound too* in Settings). | Free key from [aistudio.google.com](https://aistudio.google.com/apikey) (new keys start with `AQ.`, older ones with `AIza`; both work). |
| **OpenAI** | Paid per use. | The same OpenAI key as for transcription. |
| **Ollama** | Free and private: runs on your computer. Slow without a strong graphics card, and less detailed. | Install [Ollama](https://ollama.com), then run `ollama pull qwen3-vl` once. |
| **No AI** | Free. | Nothing to set up. |

With Claude, if a model declines part of a video for safety reasons, Anthropic automatically retries that part
on its default fallback model, and the description notes any part that still couldn't be described.

**AI transcription** is used when a video has no captions.

- **On this computer** (default): free and private. The first time, it downloads a model (about 500 MB for
  the recommended *Small* model). A 10-minute video takes roughly 1 to 5 minutes, depending on your computer.
  It needs Python 3.14 or older (3.13 on an Intel Mac): see *1. Start it*.
- **Groq**: very fast (a 10-minute video in a few seconds) with a generous free tier.
  Create a free key at [console.groq.com](https://console.groq.com/keys) and paste it in.
- **OpenAI**: paid per minute of audio. Needs a key from [platform.openai.com](https://platform.openai.com/api-keys).

**Use my browser login.** Instagram, Facebook, Reddit, some TikToks and age-restricted YouTube videos only work
when you're logged in. Pick the browser you're logged in with and the app borrows that login. YouTube gets it only
when YouTube asks for a login (an age-restricted or members-only video, or a robot check): logged-in downloads
can put your Google account at risk and often get fewer video qualities.

- On Windows, Chrome, Edge and Brave lock away their logins so no other app can read them, even when they're
  closed (a security feature added in 2024), so the app can't borrow them. To use your **Chrome** login, save it
  to a file instead, once for each site you need:
  1. Add [Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)
     to Chrome. Its name must end in LOCALLY.
  2. In Chrome, open the site you need (Instagram, Facebook, Reddit…) while you're logged in.
  3. Click the puzzle-piece icon at the top right of Chrome, then **Get cookies.txt LOCALLY**, then **Export**.
  4. In Settings → Use my browser login, press **Upload cookies.txt** and pick the file from your Downloads
     folder. You can pick several files at once.

  Each file adds its site to your saved logins, and a new file for a site you saved before replaces that site's
  login, so you can keep Instagram, Facebook and Reddit side by side. A file exported while you were logged out
  doesn't replace a login you saved: the card says so. The card lists the saved sites, and the ones a file wasn't
  logged in to. The file works like a password, so keep it to yourself (you can delete it from Downloads once
  it's uploaded). **Remove file** (**Remove all** when several sites are saved) asks first, then removes every
  saved login.

  Or use **Firefox**: [install it](https://www.mozilla.org/firefox/), log in there once to the sites you need,
  and pick Firefox in Settings (you can keep using Chrome for everything else). Saved logins are used for every
  site instead of Firefox, so press **Remove all** first if you saved some.
- On a Mac or Linux, pick Chrome (or your browser) in Settings. A **cookies.txt** file from
  *Get cookies.txt LOCALLY* works there too: each file adds its site, as above.
- Press **Check login** to see which sites the app finds you logged in to. Reddit works best with Firefox.
- Your login only goes to the site it belongs to. Using a spare account for heavy Instagram scanning is wise:
  scanning hundreds of profiles in a row can get an account temporarily limited.

**YouTube API key** (optional, free) makes YouTube channel analytics exact and fast, with likes, comments and
exact dates for hundreds of videos in seconds:

1. Open [Google Cloud Console](https://console.cloud.google.com/projectcreate) and make a project.
2. Turn on [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) (click
   **Enable**).
3. Open [Credentials](https://console.cloud.google.com/apis/credentials), click **Create credentials → API key**,
   then paste the key in Settings.

The free quota covers thousands of videos a day.

---

## 4. Use Social Toolkit in Claude

Ask Claude for transcripts, downloads and channel numbers right in a chat, while this app is open. Claude uses
Social Toolkit on your computer to do the work, so this works in the **Claude desktop app** and in **Claude Code**
on this computer, not on claude.ai in a web browser and not in Claude's phone app.

**Add it** (once):

1. Install the [Claude app](https://claude.ai/download) if you don't have it yet, and open it once.
2. In Social Toolkit, open **Settings → Use Social Toolkit in Claude** and press **Add to Claude app**.
3. Claude opens its install window: click **Install** and confirm, then start a new chat in Claude.
   If nothing opens, the card says where it saved the file `Social Toolkit.mcpb`: double-click it, or drag it
   onto Claude's window.
4. Press **Test** to check that Claude can start it. It says how many Social Toolkit tools Claude can use.

If Claude's install window never opens, open **Other ways** in the same card:

- **Add it to Claude's settings file instead** puts Social Toolkit in Claude's own settings file. A backup of the
  file is made first, and nothing else in it changes. Quit Claude completely first (on Windows, right-click
  Claude's icon near the clock and choose **Quit**: closing the window isn't enough; on a Mac, press Cmd+Q in
  Claude), because Claude can write over a change made while it's open. Then press **Add**, and open Claude again.
  **Remove** takes it out again, the same way.
- **Claude Code**: copy the line shown there and run it once in a terminal.

**Then ask Claude**, for example (the card lists these with a **Copy** button each):

- *Get the transcript of this video with Social Toolkit: [paste a YouTube link]*
- *Use Social Toolkit to show this channel's best videos and how far above its usual views they did: [paste a
  channel link]*
- *Get the transcripts of that channel's 3 best videos and tell me what their first 30 seconds have in common.*
- *Download this video's sound as an MP3 with Social Toolkit: [paste a link]*
- *Describe this video scene by scene with Social Toolkit, and tell me what it costs before you start: [paste a
  link]*
- *Find outlier videos in my niche with NexLev, then get their transcripts with Social Toolkit.* (when NexLev is
  added to your Claude)

Keep Social Toolkit open while you ask (the black window too): when it's closed, Claude says so and asks you to
start it. Long jobs keep working in the app while Claude checks on them. Downloads go to the same folder as
yours (`Downloads/Social Toolkit` unless you changed it), and the transcripts Claude gets are saved in its
`Transcripts` folder too, so they show under **Earlier transcripts**. Claude gets the transcripts, numbers and file
names it asked for, never your keys or your browser login.

**What Claude may spend.** Transcripts from captions, downloads and channel numbers are free. (With NexLev
connected, a YouTube video's captions may come through NexLev, which uses one lookup from your NexLev allowance:
see section 5. Claude is told so, and tells you before transcribing many YouTube videos at once.)

- **Let Claude use paid services** is off until you turn it on. Describing videos with Claude, Gemini or OpenAI,
  and transcribing with Groq or OpenAI, are billed to your own accounts. While it's off, Claude can still
  transcribe with the free AI transcriber on this computer and describe videos with *No AI* (or Ollama), and it
  says when something needs the switch. (If your AI transcription is set to Groq or OpenAI, a description Claude
  makes of a video without captions then leaves out what's said.) While it's on, Claude may transcribe with Groq
  or OpenAI without asking each time, but before describing a video with a paid AI it tells you the cost and asks
  you first.
- **Most videos Claude may describe a day** (10 at first, up to 100). The card shows how many are left today.
  Descriptions you start yourself in the Describe tab don't count.

## 5. Connect NexLev

If you have a [NexLev](https://nexlev.io) account (Free, Lite or Pro), Social Toolkit can get YouTube captions
through it when YouTube blocks this app. YouTube sometimes refuses caption requests from a busy network or after
many videos; without NexLev the app then downloads the sound and transcribes it with AI, which is slower.

1. Open **Settings → NexLev** and press **Connect NexLev**.
2. A NexLev tab opens: sign in there and choose **Allow**. (If your browser doesn't open the tab, the card shows
   a link: **Open NexLev's sign-in page**.)
3. The card says **Connected as** your NexLev account. You can close the NexLev tab.

**Use NexLev for YouTube captions**:

- **Only when YouTube blocks this app** (recommended): YouTube first; NexLev only when YouTube refuses.
- **Always, before YouTube**: NexLev first; if NexLev can't help, the app carries on as before.
- **Never**: NexLev stays connected but isn't used for captions.

A transcript that came through NexLev says *YouTube captions (through NexLev)* on its card, with a note that it
used one NexLev lookup.

**The allowance.** Each video counts as one lookup from your NexLev allowance, the same one Claude uses when
you use NexLev in Claude. Free NexLev accounts get 5 caption lookups a day (Lite 150, Pro 300), and NexLev also
limits all its tools together per week. When the allowance is used up, the app carries on without NexLev, as it
did before you connected it.

**NexLev numbers in Analytics.** With NexLev connected, the analysis of a YouTube channel has a **NexLev numbers**
button: NexLev's estimates of the channel's revenue, RPM and more (see *Analytics* above). Each press uses one
NexLev channel lookup (Free accounts get 2 a day, besides the caption lookups).

**If NexLev stops accepting the sign-in** (for example after you change your NexLev password), the card says so
and shows **Connect NexLev again**: press it and sign in on NexLev's page once more.

**Disconnect**: **Settings → NexLev → Disconnect**. Social Toolkit forgets the sign-in; NexLev in Claude isn't
affected. To connect again, press **Connect NexLev**.

---

## 6. What it can't do

- **Private numbers.** Watch time, retention, impressions, click-through rate, revenue and audience
  demographics are only visible to the account owner inside YouTube Studio, TikTok Studio or Instagram
  Insights. No outside tool can get these for someone else's account. This app shows everything that's public.
  (NexLev numbers are NexLev's estimates, not the channel's real earnings.)
- **Private accounts and deleted posts.**
- **Facebook pages and profiles** (single Facebook videos and reels work).
- **Exact numbers on old posts can lag**: platforms round big numbers (e.g. "1.2M") and update counts with a delay.
- **Sound is described roughly**: the sound recognizer names common sounds (music, applause, a whoosh, a dog…)
  but not which song is playing, and only Gemini actually hears the audio. Something that appears and
  disappears between two frames can be missed (use *High* or *Maximum* detail for fast edits).
- **Recognizing people**: descriptions say what people look like, but never who they are from their face.

Please download only what you have the right to use, and respect each platform's terms. The app is for
personal research, transcripts and backups.

---

## 7. If something goes wrong

Most errors show a plain explanation and a suggestion right under them. When something isn't set up right, the
button at the top right says what and **How to fix**. Common problems:

| Problem | Fix |
|---|---|
| "Sign in to confirm you're not a bot" (YouTube) | Settings → Use my browser login → pick your browser. |
| Instagram says login required, or only 12 posts | Settings → Use my browser login (or upload cookies.txt). |
| Reddit "only lets apps read posts for visitors it recognises" | Open Reddit in Firefox and log in (or just open a post), then Settings → Use my browser login → Firefox. If you use a cookies.txt file, log in to Reddit, export the file again and upload it in Settings. The app asks Reddit one thing at a time; heavy use of a logged-in account carries a small risk. |
| "Could not copy Chrome cookie database" or "Failed to decrypt with DPAPI" (Windows) | Chrome, Edge and Brave logins can't be read on Windows, even with the browser closed. Save your Chrome login to a file and upload it: Settings → Use my browser login shows the steps (see *3. Settings*). Or log in with Firefox and pick it in Settings. |
| "Operation not permitted" with Safari (Mac) | System Settings → Privacy & Security → Full Disk Access → turn on Terminal, then start the app again. Or pick Firefox or Chrome in Settings. |
| "This content isn't available, try again later" (YouTube) | YouTube is limiting your connection for up to an hour after many videos. Wait, then do fewer at once. |
| A site that used to work suddenly fails | Close the black window and start the app again: it checks for fixes to the download engine once a day. |
| AI transcription is slow | Choose a smaller model (Settings → Model → *Base*), or use a free Groq key. |
| AI transcription won't install or start (the header says *AI transcriber missing*) | Click it: Settings shows the cause and the fix. The quickest fix is a free Groq key (Settings → AI transcription → Groq). On Python 3.15 or newer the free transcriber can't install yet: install Python 3.14 (3.13 on an Intel Mac) from python.org, then close the black window and start the app again with the Start file. It switches over to that Python by itself. On Windows, if you added Social Toolkit to Claude, quit Claude first: it keeps the app's files in use, and then the switch has to wait. |
| A key doesn't work | Press **Check key** next to it in Settings: it says what's wrong and links to the page where you can copy the key again. Copy the whole key. |
| "No Claude API key is saved" | Settings → Describe video → paste a key, or pick another AI. |
| "Your Anthropic account is out of credit" | Add credit at platform.claude.com (Billing), or use Gemini's free tier. |
| Gemini says you've hit your limit | Wait a minute, or use *Standard* detail (fewer frames, fewer requests). |
| Ollama isn't found | Start the Ollama app, and check the address in Settings (normally `http://127.0.0.1:11434`). |
| A transcript says it "wasn't saved in your Transcripts folder" | The note says why. Free some space on the disk, or choose another download folder in Settings. The transcript itself is fine: press **.txt** to keep a copy. |
| A description has parts marked "Not described" | The AI declined or garbled that part; the notes on the card say which. Try again, or try another AI. |
| The app won't start after updating Python | If you added Social Toolkit to Claude, quit Claude first (on Windows, right-click Claude's icon near the clock and choose **Quit**): it keeps files in that folder in use. Then delete the `.venv` folder inside `social-toolkit` and start again. |
| The black window says "Unzip the whole folder first" | Right-click the zip file, choose **Extract All**, then open `Start-Windows.bat` inside the extracted folder. |
| The browser didn't open | Open the address shown in the black window, e.g. `http://127.0.0.1:8765`. |
| The header says *App stopped* | The black window was closed, or the computer went to sleep. Start the app again with the Start file, then reload the page. |
| Claude says Social Toolkit isn't open | Start the app with the Start file and keep the black window open, then ask Claude again. |
| **Add to Claude app** saved a file, but Claude didn't open | Open the Claude app once, then press **Add to Claude app** again. Or double-click `Social Toolkit.mcpb` (the card says where it is), or use **Other ways → Add it to Claude's settings file instead**. |
| Claude doesn't show Social Toolkit after adding it to its settings file | Quit Claude completely: on Windows, right-click Claude's icon near the clock and choose **Quit**; on a Mac, press Cmd+Q in Claude. Then press **Add** again (Claude may have written over the change while it was open), and open Claude. |
| The Claude card or the NexLev card says to open the app again with the Start file | The part that connects to Claude (and NexLev) installs when the app starts. Close the black window and start the app again with the Start file. If the black window then says the app will try again tomorrow, that part failed to install on the last few starts: start the app again the next day, with the internet connected. |
| "The part of Social Toolkit that connects to NexLev is installed but didn't start" | Close the black window and start the app again with the Start file (on Windows, if you added Social Toolkit to Claude, quit Claude first: right-click Claude's icon near the clock and choose **Quit**). This often happens only on the first start after that part was installed. At the next start the app checks the part again; if the black window then says it doesn't start, start the app once more, and if that doesn't help, send a picture of the black window to whoever helps you. |
| You moved the `social-toolkit` folder, and Claude can't start Social Toolkit any more | Press **Add to Claude app** again (and **Add** again under *Other ways*, if you used that), so Claude finds the new folder. For Claude Code, run `claude mcp remove social-toolkit -s user` in a terminal, then the line under *Other ways → Claude Code* again. |
| Claude says it needs "Let Claude use paid services" | Turn it on in **Settings → Use Social Toolkit in Claude**, or switch Settings to free transcription on this computer (or *No AI* for descriptions). |
| "The connection wasn't allowed on NexLev's page" | Press **Connect NexLev** again and choose **Allow** on NexLev's page. |
| "NexLev ended your sign-in" | **Settings → NexLev → Connect NexLev** to sign in again. |

Still stuck? Settings → *About this computer's setup* → **Copy details for support** copies the app's
versions and the last lines of its log (no keys or passwords), ready to paste into a message to whoever
is helping you.

To start completely fresh, delete the `data` folder (this removes your settings, keys, saved login file and the
NexLev connection).

---

## For the technically curious

- Built with Python ([yt-dlp](https://github.com/yt-dlp/yt-dlp), youtube-transcript-api, faster-whisper,
  FastAPI, the official `anthropic` SDK) and a plain HTML/JavaScript page. The server only listens on `127.0.0.1`, so nothing on your network
  or the internet can reach it.
- Run it yourself: `python run.py` (options: `--no-browser`, `--skip-install`, `--stable-engine`). Started from a
  Python installed for the whole computer (conda's base environment counts) rather than a virtual or conda
  environment made for a project, it hands over to the Start file, which makes the app's own `.venv` (unless
  you pass `--skip-install`; on a Mac or Linux only in a terminal, and not from IDLE). Only one copy runs from
  a folder at a time: starting it again opens the copy that's already running.
- The switch to another Python: the Start files run `run.py` with `SOCIAL_TOOLKIT_CAN_REBUILD=1`. When the
  app's `.venv` runs a Python too new for onnxruntime (which the free AI transcriber, the text reader and the
  sound labels need, so they aren't installed), and the Start file would now find one that works (the same
  search: `py -3.13`, `-3.12`, `-3.14`, `-3.11` on Windows, `python3.13`, `python3.12`, `python3.14`,
  `python3.11` elsewhere; there only one that can also make the environment, as `import venv, ensurepip`
  shows: on Debian and Ubuntu that takes the `python3.X-venv` package), `run.py` ends with exit code 75. The Start
  file then renames the `.venv` to `.venv-old` (or another free name, when an old copy from before couldn't be
  deleted) and makes the `.venv` again. The old copy is deleted once the new one is made, or put back if making
  it fails. If the rename fails (a program still uses a file in it), nothing is deleted. Either way the app then
  starts as before and the next start tries again. `data/python-switch.json` notes the switch and the `.venv` it
  came from, so it happens only once for the same too-new Python. `--skip-install` skips it.
- **Check key** asks for something free: Gemini's model, the model lists of OpenAI and Groq, Claude's model
  (a sign-in with `ant auth login` counts too), and YouTube's list of languages (1 unit of the daily quota).
- The download engine (yt-dlp) is updated from its nightly builds, as yt-dlp recommends, about once a day and
  at the next start after a site's page couldn't be read. To stay on its stable releases, start with
  `--stable-engine` or create an empty file `data/stable-engine`: the next start then swaps a nightly build
  for the newest stable release.
- When something fails, the technical details go to `data/logs/app.log` (keys and passwords left out, and
  your home folder written as `~`, since its name is often yours).
- Saved transcripts: `<download folder>/Transcripts/<Channel> - <Title> [<video id>].txt` and `.json` (the whole
  result: the text, the timed lines and the paragraphs with their times). Names are made safe for Windows, Mac and
  Linux, and kept short enough that the whole path stays under 240 characters as Windows counts them (an emoji or
  a fancy letter counts as two). The copy is made in the job itself, for every transcript job, including the ones
  Claude starts; once it's being saved, Cancel is too late and the transcript is kept. The Earlier lists
  (`GET /api/history`) find each word typed where a word starts, in any order, and read only
  those `.json` files and the descriptions' `description.json` files, in the current and earlier download
  folders, never through a link out of them; what they need from each file is kept in memory until the file
  changes, and a broken or unknown file is skipped.
- Describe video: ffmpeg picks frames in one pass (a fixed interval plus measured scene cuts, within the
  detail's frame limit), they're sent to the AI in batches of up to 20 with the matching transcript lines, the
  measured sounds, the on-screen text read by [RapidOCR](https://github.com/RapidAI/RapidOCR), a running
  summary and the list of people seen so far, and the AI answers in a fixed JSON format. A final request
  writes the overall summary. Sounds are tagged with the CED-mini AudioSet model (via onnxruntime) and the
  loudness of the audio.
- Social Toolkit in Claude: `toolkit_mcp.py` is a small MCP server (stdio) that Claude starts with the app's own
  Python (`.venv`) and absolute paths. It talks only to the open app at `127.0.0.1`, through the routes the page
  uses, never reads `data/settings.json`, cookies or support details, and passes every text through the app's key
  cleaning first. Its tools: status, transcripts (one, or several as jobs), check jobs, read a result in pages,
  cancel, download, a channel's numbers, plan a description (free) and describe. The `mcp` package it needs is an
  optional part that `run.py` installs (not in `requirements.txt`: on Windows it pulls in packages built for each
  Python version, which may not exist yet for a brand-new Python). **Add to Claude app** writes a desktop
  extension, `data/claude/Social Toolkit.mcpb`, and opens it. The settings-file way edits only
  `mcpServers["social-toolkit"]` in `claude_desktop_config.json` (on Windows in
  `%LOCALAPPDATA%\Claude-Data\Claude_pzs8sxrjxfjjc` for newer versions of the Claude app, as reported on Claude
  Code's issue tracker, else `%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude` once the
  app has its own copy there, otherwise `%APPDATA%\Claude`; on a Mac in `~/Library/Application Support/Claude`),
  keeping the last 5 backups next to it. Claude Code:
  `claude mcp add --scope user social-toolkit -- "<python>" "<toolkit_mcp.py>"`. Descriptions Claude starts are
  counted per day in `data/claude_usage.json`.
- NexLev: the app signs in to NexLev's MCP server the way Claude does (OAuth 2.1 with its own registration and
  PKCE, a return address on `127.0.0.1`), keeps the sign-in in `data/nexlev.json` (readable only by your user
  account), renews it before it runs out, and calls only NexLev's caption tool (`get_video_transcript`). The page
  only learns whether NexLev is connected and as which account; support details never include that file.
- Run the tests: `pip install -r requirements-dev.txt`, then `pytest`.
- Your settings are in `data/settings.json`, your saved logins (if you upload cookies.txt files) in
  `data/cookies.txt` (each upload replaces only the rows of its own sites),
  the NexLev sign-in (if you connect it) in `data/nexlev.json`, the file for Claude in `data/claude`, and AI models
  in `data/models`. Don't share the `data` folder: it contains your keys and logins.
